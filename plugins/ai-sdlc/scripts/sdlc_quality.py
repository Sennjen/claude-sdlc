"""Read approved Markdown artifacts without executing their contents."""
from pathlib import Path
import hashlib
import json
import re


def document(project, slug, name):
    if not slug:
        return ""
    try:
        return (Path(project.fdir(slug)) / (name + ".md")).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def field(text, name):
    header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", text, re.S | re.M)
    if not header:
        return ""
    match = re.search(r"^" + re.escape(name) + r":[ \t]*([^#\n]+)", header[1], re.M)
    return match[1].strip().strip("'\"").lower() if match else ""


ANSI = re.compile(r"\x1b\[[\d;]*m")


def clean_lines(output):
    """Non-empty lines without ANSI colors, timings and line numbers."""
    output = re.sub(r"\b\d+(?:\.\d+)?\s*(?:ms|seconds?|s)\b|:\d+(?::\d+)?\b|line \d+",
                    "#", ANSI.sub("", output))
    return [" ".join(line.split()) for line in output.splitlines() if line.strip()]


def failure_key(failure):
    """Keep distinct test names and errors. Ignore timestamps, ANSI colors and line drift."""
    lines = clean_lines(failure.get("output", ""))
    errors = [line for line in lines if re.search(
        r"(?i)^(?:FAIL(?:ED)?\b|ERROR\b|[\w.]+(?:Error|Exception):|assert(?:ion)?\b)", line)]
    return [failure.get("index"), failure.get("code"), errors[:4] or lines[-4:]]


def line_digests(failure):
    """Short hashes of a failing command's output lines. The output itself is never stored."""
    return sorted({hashlib.sha256(line.encode("utf-8")).hexdigest()[:16]
                   for line in clean_lines(failure.get("output", ""))})


def failure_record(failure):
    """What a baseline keeps of a failing command: hashes only."""
    key = json.dumps(failure_key(failure), sort_keys=True, ensure_ascii=False)
    return {"key": hashlib.sha256(key.encode("utf-8")).hexdigest(), "lines": line_digests(failure)}


def new_failure(failure, expected, known):
    """Whether `expected` is a failure of this command that its baseline run did not show.

    `known` is the command's baseline failure_record, or None when it passed then.
    A timeout or a command that could not start proves nothing."""
    output = ANSI.sub("", failure.get("output", ""))
    if failure.get("code") in (None, 126, 127) or not expected.strip() or expected not in output:
        return False
    if not known:
        return True
    hits = [line for line in output.splitlines() if expected in line]
    if not hits:  # The fragment spans lines. Compare the whole failure instead.
        return known.get("key") != failure_record(failure)["key"]
    seen = set(known.get("lines") or [])
    return any(not set(line_digests({"output": line})) <= seen for line in hits)


def is_fix(project, slug):
    return field(document(project, slug, "intent"), "type") in ("bugfix", "incident")


def section(text, title):
    match = re.search(r"^##[ \t]+" + re.escape(title) + r"[ \t]*$(.*?)(?=^##[ \t]|\Z)",
                      text, re.M | re.S | re.I)
    return re.sub(r"<!--.*?-->", "", match[1], flags=re.S) if match else ""


def steps(plan):
    return re.findall(r"^(\d+)\.\s+\[[ xX]\][ \t]+(.+)$", section(plan, "Work sequence"), re.M)


def step_mode(text):
    """The result an approved step records: its pre-fix kind, or a passing run."""
    kind = re.search(r"verify:\s*`?(reproduce|lock-tests)\b", text, re.I)
    return {"reproduce": "reproduced", "lock-tests": "locked"}[kind[1].lower()] if kind else "verified"


def progress(project, slug, strict=False, passing_only=False):
    """Only count entries from the current revision. Old logs are display-only."""
    plan = document(project, slug, "plan")
    planned = dict(steps(plan))
    numbers = set(planned)
    log = document(project, slug, "progress")
    approval = project.approvals(slug).get("plan", {}) if slug else {}
    version = approval.get("sha256")
    blocks = re.split(r"^<!-- sdlc-plan: ([0-9a-f]{64}) -->$", log, flags=re.M)
    if len(blocks) > 1:
        log = "\n".join(body for sha, body in zip(blocks[1::2], blocks[2::2]) if sha == version)
    elif strict or approval.get("prior_progress"):
        log = ""
    if slug and project.stage_state(slug, "plan") != "approved":
        log = ""
    if strict or passing_only:
        # Each entry must carry the result its step declares: a reproduction is not a pass.
        entries = re.findall(r"^\s*-\s*\[[xX]\]\s*Step\s+(\d+): (verified|reproduced|locked)[ \t]*$",
                             log, re.M | re.I)
        done = {n for n, mode in entries if n in planned and mode.lower() == step_mode(planned[n])
                and (not passing_only or mode.lower() == "verified")}
    else:
        done = set(re.findall(r"^\s*-\s*\[[xX]\]\s*Step\s+(\d+)\b", log, re.M | re.I))
    return {"done": len(numbers & done), "total": len(numbers)}


def steps_to_record(project, slug, counted):
    """Approved steps the log marks done beyond the `counted` ones: recorded for an earlier
    approval of the plan, or written by hand. The work may exist, but the count omits it."""
    if not slug or project.current_stage(slug)[0] != "build":
        return None
    numbers = {n for n, _ in steps(document(project, slug, "plan"))}
    logged = set(re.findall(r"^\s*-\s*\[[xX]\]\s*Step\s+(\d+)\b", document(project, slug, "progress"),
                            re.M | re.I))
    count = len(numbers & logged) - counted
    if count <= 0:
        return None
    return {"count": count, "reapproved": bool(project.approvals(slug)["plan"].get("prior_progress"))}


def coverage(project, slug, plan):
    """Require a test file for each approved AC. Test semantics belong to the reviewers."""
    skipped = project.approvals(slug).get("spec", {}).get("skipped")
    spec = "" if skipped else document(project, slug, "spec")
    ids = set(re.findall(r"\bAC\d+\b", section(spec, "Acceptance criteria")))
    mapped = set()
    for row in section(plan, "Validation").splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        keys = set(re.findall(r"\bAC\d+\b", cells[0]))
        if skipped:
            ids.update(keys)
        for token in re.split(r"[\s,]+", cells[1]):
            name, _, selector = token.strip("()[]\x60").partition("::")
            name = name.split("#")[0]
            if (name and project.rel(name) == name and project.classify(name) == "test"
                    and (Path(project.root) / name).is_file()):
                if selector:
                    body = (Path(project.root) / name).read_text(encoding="utf-8", errors="replace")
                    if not re.search(r"\b" + re.escape(selector.split("::")[-1]) + r"\b", body):
                        continue
                mapped.update(keys)
    return sorted(ids), sorted(ids - mapped)


def metrics(project, version=None):
    """Local observations only. Missing human outcomes and costs are unknown."""
    first, ci, outcomes, costs, risks = {}, {}, {}, {}, {}
    failures, escaped, recovering = set(), set(), set()
    rework = 0
    log = Path(project.state) / "audit.log"
    if log.is_file():
        with log.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or (version and row.get("version") != version):
                    continue
                slug, event = row.get("feature"), row.get("event")
                if not slug:
                    continue
                if event in ("verify-pass", "verify-fail"):
                    first.setdefault(slug, event == "verify-pass")
                    risks[slug] = row.get("risk", "unknown")
                    if event == "verify-fail":
                        recovering.add(slug)
                    elif slug in recovering:
                        rework += 1
                        recovering.remove(slug)
                elif event == "outcome":
                    if row.get("outcome") in ("ci-pass", "ci-fail"):
                        ci.setdefault(slug, row["outcome"] == "ci-pass")
                        continue
                    outcomes[slug] = row["outcome"]
                    if row["outcome"] == "false-ready":
                        failures.add(slug)
                    if row["outcome"] == "escaped":
                        escaped.add(slug)
                    if row.get("cost_usd") is not None:
                        costs[slug] = row["cost_usd"]
    successes = {k for k, v in outcomes.items() if v == "success"}
    known = successes.intersection(costs)
    return {
        "version": version or "all",
        "verified_features": len(first),
        "first_pass_rate": sum(first.values()) / len(first) if first else None,
        "ci_reported_features": len(ci),
        "ci_first_pass_rate": sum(ci.values()) / len(ci) if ci else None,
        "rework_cycles": rework,
        "reported_features": len(outcomes),
        "escaped_defects": len(escaped) if outcomes else None,
        "false_ready_rate": len(failures) / len(outcomes) if outcomes else None,
        "successful_features_with_cost": len(known),
        "cost_per_success_usd": round(sum(costs[k] for k in known) / len(known), 4) if known else None,
        "by_risk": {risk: list(risks.values()).count(risk) for risk in sorted(set(risks.values()))},
    }
