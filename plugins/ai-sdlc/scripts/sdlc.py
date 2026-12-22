#!/usr/bin/env python3
"""AI-native SDLC gatekeeper shared by Claude Code and the Codex adapter.

Hooks (stdin = hook JSON):   sdlc.py hook <prompt|pre-edit|pre-bash|pre-publish|post-edit|post-tool|subagent-start|subagent-stop|stop>
Project CLI:                 sdlc.py cli <status|state|chat|panel|doctor|new|features|template-diff>
Quality checks:              sdlc.py cli <baseline|reproduce|lock-tests|step|branch|verify|readiness|metrics>

The plugin is inert in any repository that has no sdlc.config.json.
Stage approvals are recorded only from real user prompts (UserPromptSubmit),
so the agent cannot approve its own intent, spec or plan.
"""
from contextlib import contextmanager
import datetime
import getpass
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sdlc_quality as quality

CONFIG_NAME = "sdlc.config.json"
STATE_DIR = ".sdlc"
STAGES = ("intent", "spec", "plan")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
SKIPPABLE = ("spec",)
# The artifacts sdlc-design-reviewer reads before the user approves them.
DESIGN_STAGES = ("spec", "plan")
STAGE_LABEL = {"intent": "1 Plan (intent.md)", "spec": "2 Design (spec.md)",
               "plan": "3 Build: planning (plan.md)", "build": "3-5 Build / Verify / Review"}
STAGE_SKILL = {"intent": "ai-sdlc:intent", "spec": "ai-sdlc:spec", "plan": "ai-sdlc:plan",
               "build": "ai-sdlc:build, then ai-sdlc:verify and ai-sdlc:review"}
MAX_STOP_RETRIES = 2
DIAGNOSIS = ("Pause automatic fixes. Use ai-sdlc:verify for an independent diagnosis. "
             "Report the failed hypotheses and verify a focused correction.")
# Where the fast-track ends: behaviour decides, not the size of the diff.
TRIVIAL_RULE = ("Any change that adds or changes behaviour (a new option, flag, endpoint, rule or "
                "screen, or a bug fix) is a feature, however small: start it with the ai-sdlc:intent "
                "skill (`sdlc new <slug>`) without asking first. Only a change with no new behaviour "
                "(a typo, copy text, a comment, a config value) may skip that: then ask the user to "
                "type `sdlc trivial`.")
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The plugin's bin/ is not on PATH in every session (plugin eval runs, some hosts).
CLI_HINT = ("`sdlc` is a shell command; if the shell cannot find it, run %s."
            % shlex.quote(os.path.join(PLUGIN_ROOT, "bin", "sdlc")))

DEFAULTS = {
    "artifacts_dir": "docs/sdlc",
    "verify": [],
    "high_risk_verify": [],
    # Empty until the project opts in: the init template suggests patterns to adapt. A default
    # here would close paths in every existing project on upgrade.
    "high_risk_paths": [],
    "verify_timeout_sec": 600,
    "ungated_paths": ["docs/**", "**/*.md", "**/*.mdx", ".gitignore"],
    # Files that steer the agent. Not all of .claude/: worktrees live in .claude/worktrees/.
    "protected_paths": [CONFIG_NAME, "**/.claude/settings*.json", "**/.claude/hooks/**",
                        "**/.claude/agents/**", "**/.claude/skills/**", "**/.claude/commands/**",
                        "**/.claude/rules/**", "**/.claude/output-styles/**", ".mcp.json",
                        "**/CLAUDE.md", "**/CLAUDE.local.md", "REVIEW.md",
                        "**/AGENTS.md", "**/AGENTS.override.md", "**/.codex/config.toml",
                        "**/.codex/hooks.json", "**/.codex/hooks/**", "**/.codex/agents/**", "**/.codex/skills/**",
                        "**/.codex/rules/**", "**/.agents/skills/**", "**/.agents/plugins/**"],
    "test_paths": ["**/test/**", "**/tests/**", "**/__tests__/**", "**/*.test.*",
                   "**/*.spec.*", "**/*_test.*", "**/test_*.py", "**/*Test.*", "**/*Tests.*"],
    "gated_commands": [r"\bgit(?:\s+-[Cc]\s+\S+|\s+--?[\w.-]+(?:=\S+)?)*\s+push\b", r"\bgh\s+pr\s+merge\b", r"\bnpm\s+publish\b",
                       r"\bterraform\s+apply\b", r"\bkubectl\s+(apply|delete|rollout)\b",
                       r"\bhelm\s+(install|upgrade)\b", r"\bvercel\b.*--prod\b",
                       r"\bfirebase\s+deploy\b", r"\beas\s+(submit|update)\b",
                       r"\bfastlane\b"],
    # "ask" or "deny". Any other value asks: the gate never approves a command.
    "gated_command_decision": "ask",
    # A `git push` that only updates other branches (no force, delete or tags) needs no approval.
    "protected_branches": ["main", "master", "release/*"],
    # What pre-edit and pre-bash do when the hook itself fails: "deny" (fail closed) or "allow".
    "on_hook_error": "deny",
    # "advisory": the spec and plan skills have sdlc-design-reviewer read the document before
    # the user approves it. A high-risk plan always requires a ready design verdict.
    "design_review": "advisory",
    # Keep the original Codex option name for projects that opted out of automatic UI.
    "codex_auto_panel": True,
}

# --------------------------------------------------------------------------- utils


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def who():
    try:
        name = subprocess.run(["git", "config", "user.name"], capture_output=True,
                              text=True, timeout=5).stdout.strip()
        if name:
            return name
    except Exception:
        pass
    return getpass.getuser()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # A temp file per process: hooks run in parallel.
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def digest_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class ConfigError(ValueError):
    """The project opted in but its policy cannot be applied."""


def load_config(root):
    path = os.path.join(root, CONFIG_NAME)
    try:
        with open(path, encoding="utf-8") as source:
            overrides = json.load(source)
        if not isinstance(overrides, dict):
            raise ValueError("expected a JSON object")
        cfg = dict(DEFAULTS, **overrides)
        for key, default in DEFAULTS.items():
            value = cfg[key]
            if type(value) is not type(default):
                raise ValueError("%s must be a %s" % (key, type(default).__name__))
            if isinstance(value, list) and any(
                    not isinstance(item, str) or not item.strip() or "\0" in item for item in value):
                raise ValueError("%s must contain non-empty strings" % key)
        if cfg["verify_timeout_sec"] <= 0:
            raise ValueError("verify_timeout_sec must be positive")
        for key, choices in (("design_review", ("advisory", "off")), ("on_hook_error", ("deny", "allow"))):
            if cfg[key] not in choices:
                raise ValueError("%s must be one of %s" % (key, ", ".join(choices)))
        for pattern in cfg["gated_commands"]:
            re.compile(pattern)
        art = cfg["artifacts_dir"].replace("\\", "/").rstrip("/")
        while art.startswith("./"):
            art = art[2:]
        cfg["artifacts_dir"] = art
        if (not art.strip() or os.path.isabs(art) or re.match(r"^[A-Za-z]:", art) or "\0" in art
                or set(art.replace("\\", "/").split("/")) & {"", ".", "..", STATE_DIR, ".git"}):
            raise ValueError("artifacts_dir must be a relative directory inside the project")
        return cfg
    except (OSError, ValueError, re.error, OverflowError) as exc:
        raise ConfigError("Cannot load %s: %s" % (path, exc)) from exc


def config_failure(name, exc, data=None):
    note = "SDLC: %s. Verification is unavailable. Correct the project configuration outside the agent." % exc
    if name in ("pre-tool", "pre-edit", "pre-bash", "pre-publish"):
        if data and data.get("tool_name") == "Bash":
            command = (data.get("tool_input") or {}).get("command", "")
            # Permit inspection and the bundled diagnostic, even with a broken config.
            doctor = shlex.quote(os.path.join(PLUGIN_ROOT, "bin", "sdlc")) + " doctor"
            if reads_only(command) or command in (doctor, doctor + " --desktop"):
                pre_context(note)
        pre_decision("deny", note)
    emit({"systemMessage": note})


def glob_to_regex(pattern):
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(rel, patterns):
    return any(glob_to_regex(p).match(rel) for p in patterns)


def find_root(start):
    cur = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.lexists(os.path.join(cur, CONFIG_NAME)):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


# ------------------------------------------------------------------------- project


class Project(object):
    def __init__(self, root):
        self.root = root
        cfg = load_config(root)
        self.cfg = cfg
        self.art_rel = cfg["artifacts_dir"].strip("/")
        self.art = os.path.join(root, self.art_rel)
        self.state = os.path.join(root, STATE_DIR)

    @contextmanager
    def transaction(self, name="state"):
        """Serialize short read/compare/write operations across hook processes."""
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, name + ".lock"), "a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield  # Closing the descriptor releases the lock, including on SystemExit.

    # -- paths
    def rel(self, path, cwd=None):
        """Repo-relative POSIX path, or None when the path is outside the repo."""
        if not os.path.isabs(path):
            path = os.path.join(cwd or self.root, path)
        path = os.path.realpath(os.path.expanduser(path))
        root = os.path.realpath(self.root)
        rel = os.path.relpath(path, root)
        if rel == ".." or rel.startswith(".." + os.sep):
            return None
        return rel.replace(os.sep, "/")

    def classify(self, rel):
        """state | approvals | artifact | protected | test | docs | code"""
        if rel == STATE_DIR or rel.startswith(STATE_DIR + "/"):
            return "state"
        if rel.startswith(self.art_rel + "/"):
            return "approvals" if rel.endswith("/approvals.json") else "artifact"
        if matches(rel, self.cfg["protected_paths"]):
            return "protected"
        if matches(rel, self.cfg["test_paths"]):
            return "test"
        if matches(rel, self.cfg["ungated_paths"]):
            return "docs"
        return "code"

    # -- features
    def fdir(self, slug):
        return os.path.join(self.art, slug)

    def features(self):
        if not os.path.isdir(self.art):
            return []
        return sorted(d for d in os.listdir(self.art)
                      if SLUG.fullmatch(d) and os.path.isfile(os.path.join(self.art, d, "intent.md")))

    def approvals(self, slug):
        return read_json(os.path.join(self.fdir(slug), "approvals.json"), {})

    def save_approvals(self, slug, data):
        write_json(os.path.join(self.fdir(slug), "approvals.json"), data)

    def is_done(self, slug):
        return "done" in self.approvals(slug)

    def active(self, sid=None):
        if sid:
            sess = self.session(sid)
            if "active" in sess:
                slug = sess["active"]
                return slug if slug and SLUG.fullmatch(slug) and not self.is_done(slug) else None
            # Never guess between two tasks for a chat with no selection.
            opened = [f for f in self.features() if not self.is_done(f)]
            if opened:
                return opened[0] if len(opened) == 1 else None
        try:
            with open(os.path.join(self.state, "active"), encoding="utf-8") as f:
                slug = f.read().strip()
            if SLUG.fullmatch(slug) and not self.is_done(slug):
                return slug
        except OSError:
            pass
        open_features = [f for f in self.features() if not self.is_done(f)]
        return open_features[0] if len(open_features) == 1 else None

    def set_active(self, slug, sid=None):
        if sid:
            sess = self.session(sid)
            if sess.get("active") != slug:
                sess.pop("shown", None)
                sess.pop("off_plan", None)
            sess["active"] = slug
            self.save_session(sid, sess)
            return
        os.makedirs(self.state, exist_ok=True)
        path = os.path.join(self.state, "active")
        if slug:
            with open(path, "w", encoding="utf-8") as f:
                f.write(slug + "\n")
        elif os.path.exists(path):
            os.remove(path)

    def stage_state(self, slug, stage, approvals=None):
        """missing | draft | approved | stale | skipped"""
        a = (approvals if approvals is not None else self.approvals(slug)).get(stage)
        path = os.path.join(self.fdir(slug), stage + ".md")
        if a and a.get("skipped"):
            return "skipped"
        if not os.path.isfile(path):
            return "missing"
        if not a:
            return "draft"
        return "approved" if a.get("sha256") == sha256_file(path) else "stale"

    def current_stage(self, slug):
        approvals = self.approvals(slug)
        for stage in STAGES:
            st = self.stage_state(slug, stage, approvals)
            if st not in ("approved", "skipped"):
                return stage, st
        return "build", None

    # -- session / local state
    def session_path(self, sid):
        if sid and not re.fullmatch(r"[a-zA-Z0-9_.-]+", sid):
            raise ValueError("Invalid SDLC session ID")
        return os.path.join(self.state, "sessions", (sid or "default") + ".json")

    def session(self, sid):
        return read_json(self.session_path(sid), {})

    def save_session(self, sid, data):
        write_json(self.session_path(sid), data)

    def mark_dirty(self, sid):
        with self.transaction():
            sess = self.session(sid)
            if not sess.get("dirty"):
                sess["dirty"] = True
                self.save_session(sid, sess)

    def tests_locked(self):
        return os.path.exists(os.path.join(self.state, "tests-locked"))

    # Local, per feature: each reviewer's last verdict and the PR, for the SDLC bar. One file per
    # key, so parallel hooks never rewrite each other's data. Only hooks write them (the agent
    # cannot write .sdlc/). Publication checks current verdicts.
    def feature_value(self, slug, key):
        value = read_json(os.path.join(self.state, "features", slug, key + ".json"), None)
        if value is None:  # the earlier layout, one file per feature
            value = read_json(os.path.join(self.state, "features", slug + ".json"), {}).get(key)
        return value

    def set_feature_value(self, slug, key, value):
        write_json(os.path.join(self.state, "features", slug, key + ".json"), value)

    def design_on(self):
        return self.cfg.get("design_review") != "off"

    def design_review(self, slug, stage):
        """Return the last verdict and whether its document, dependencies and policy still match."""
        review = self.feature_value(slug, "design")
        if not review or review.get("stage") != stage:
            return None
        path = os.path.join(self.fdir(slug), stage + ".md")
        current = (os.path.isfile(path) and review.get("sha256") == sha256_file(path)
                   and review.get("inputs") == review_inputs(self, slug, stage))
        return {"verdict": review.get("verdict"), "at": review.get("at"), "current": current}

    def audit(self, event, **kw):
        os.makedirs(self.state, exist_ok=True)
        # A shell command or check output can contain credentials. Keep only the rule and outcome.
        kw.pop("command", None)
        kw.pop("report", None)
        manifest = os.path.join(PLUGIN_ROOT, ".claude-plugin", "plugin.json")
        entry = {"at": now(), "event": event, "version": read_json(manifest, {}).get("version")}
        entry.update(kw)
        with open(os.path.join(self.state, "audit.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # -- status text
    def status(self, sid=None, verbose=False, codex=False, preview=None):
        lines = []
        slug = self.active(sid)
        sess = self.session(sid) if sid else {}
        if preview:
            lines.append("[SDLC] Feature `%s`. %s" % (slug, preview))
            if not sess.get("fasttrack"):
                lines.append("Code gate CLOSED in this checkout.")
        elif not slug:
            lines.append("[SDLC] No active feature.")
            if not sess.get("fasttrack"):
                if len([f for f in self.features() if not self.is_done(f)]) > 1:
                    lines.append("Multiple open features. Ask the user to select one with `sdlc feature <slug>`.")
                elif codex:
                    lines.append("Code gate CLOSED. For a change use ai-sdlc:intent. For a typo ask for "
                                 "`sdlc trivial`. Answer questions without starting a feature.")
                else:
                    lines.append(TRIVIAL_RULE + " Code edits are blocked until a plan is approved. " + CLI_HINT)
        else:
            approvals = self.approvals(slug)
            states = ", ".join("%s=%s" % (s, self.stage_state(slug, s, approvals)) for s in STAGES)
            stage, st = self.current_stage(slug)
            warning = off_branch_warning(self, slug)
            line = "[SDLC] Feature `%s` (%s) -> stage %s." % (slug, states, STAGE_LABEL[stage])
            if stage == "build":
                reason = code_gate(self, sid)
                line += (" Code gate CLOSED. " + reason if reason else
                         " Code gate OPEN. Follow plan.md; use %s." % STAGE_SKILL[stage])
                again = quality.steps_to_record(self, slug, plan_progress(self, slug)["done"])
                if again and not warning:  # On another branch nothing should be recorded.
                    line += (" Logged steps that do not count for the approved plan: %d%s. Run sdlc "
                             "baseline, then sdlc step N for each one whose work is in the code." %
                             (again["count"], " (it was approved again)" if again["reapproved"] else ""))
            else:
                action = "write %s.md" % stage if st == "missing" else (
                    "finish %s.md, then ask the user to type `sdlc approve %s`" % (stage, stage))
                if st == "stale":
                    action = "%s.md changed after approval; ask the user to re-approve with " \
                             "`sdlc approve %s`" % (stage, stage)
                if not sess.get("fasttrack"):
                    line += " Code gate CLOSED. Next: %s (skill %s)." % (action, STAGE_SKILL[stage])
                if stage in DESIGN_STAGES and st in ("draft", "stale") and (
                        self.design_on() or (stage == "plan" and risk_level(self, slug) == "high")):
                    review = self.design_review(slug, stage)
                    if review and review["current"]:
                        line += " Design review of this version: %s." % (
                            "ready" if review["verdict"] == "ready" else "CHANGES REQUIRED")
                    elif stage == "plan" and risk_level(self, slug) == "low":
                        line += " Design review is optional for this low-risk plan."
                    else:
                        line += (" No design review of this version yet: run it before asking for "
                                 "approval (step *Design review* of the skill).")
            lines.append(line)
            if warning:
                lines.append("[SDLC] " + warning)
        if sess.get("fasttrack"):
            lines.append("[SDLC] Fast-track (trivial change) is active for this session: code gate "
                         "open, verification still required.")
        if self.tests_locked():
            lines.append("[SDLC] Test files are LOCKED: fix the code, not the tests.")
        if diagnosis_needed(sess, slug):
            lines.append("[SDLC] " + DIAGNOSIS)
        if sid and not codex and re.fullmatch(r"[a-zA-Z0-9_.-]+", sid):
            lines.append("[SDLC CLI] %s <command> --session %s" %
                         (shlex.quote(os.path.join(PLUGIN_ROOT, "bin", "sdlc")), sid))
        if verbose and not preview:
            others = [f for f in self.features() if f != slug]
            if others:
                lines.append("[SDLC] Other features: " + ", ".join(
                    "%s%s" % (f, " (done)" if self.is_done(f) else "") for f in others))
            if checks_for(self, slug):
                lines.append("[SDLC] Verify commands: " + " && ".join(checks_for(self, slug)))
        return "\n".join(lines)

    def last_verify(self, sid):
        """Prefer the session result. Only read an audit entry for older installations."""
        check = self.session(sid).get("verification")
        if check:
            return {"ok": check["ok"], "at": check["at"], "report": None}
        try:
            with open(os.path.join(self.state, "audit.log"), "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 65536))
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("event") in ("verify-pass", "verify-fail") and entry.get("session") == sid:
                return {"ok": entry["event"] == "verify-pass", "at": entry.get("at"),
                        "report": None}
        return None

    def state_dict(self, sid=None, snapshot=None, include_readiness=True):
        """Machine-readable status for UIs (hooks/ui.tsx). Read-only."""
        slug = self.active(sid)
        snapshot = snapshot or Snapshot(self)
        out = {"enabled": True, "root": self.root, "active": slug, "stage": None,
               "stage_state": None, "stage_label": None, "next_skill": None, "code_gate": "closed",
               "artifact": None, "stages": {}, "features": [], "tests_locked": self.tests_locked(),
               "fasttrack": self.session(sid).get("fasttrack") if sid else None,
               "verify": {"commands": checks_for(self, slug), "last": self.last_verify(sid) if sid else None},
               "design_review": "advisory" if self.design_on() else "off", "design": None,
               "review": None, "security": None, "test_design": None, "test_review": None,
               "risk": risk_level(self, slug), "test_review_required": False, "pr": None,
               "off_branch": off_branch(self, slug)}
        out["verify"]["current"] = verification_current(self, self.session(sid) if sid else {}, snapshot, slug)
        if slug:
            approvals = self.approvals(slug)
            for s in STAGES:
                a = approvals.get(s) or {}
                path = os.path.join(self.fdir(slug), s + ".md")
                out["stages"][s] = {"state": self.stage_state(slug, s, approvals),
                                    "path": self.rel(path),
                                    "sha256": sha256_file(path) if os.path.isfile(path) else None,
                                    "approved_sha256": a.get("sha256"), "by": a.get("by"),
                                    "at": a.get("at"), "reason": a.get("reason")}
            stage, st = self.current_stage(slug)
            out.update({"stage": stage, "stage_state": st, "stage_label": STAGE_LABEL[stage],
                        "next_skill": STAGE_SKILL[stage], "done": "done" in approvals})
            if stage in STAGES:
                out["artifact"] = out["stages"][stage]["path"]
            target = design_target(self, slug)
            if stage in DESIGN_STAGES or target:
                out["design"] = self.design_review(slug, target or stage)
                if (target or stage) == "plan" and out["risk"] == "high":
                    out["design_review"] = "required"
            out["test_review_required"] = test_review_required(self, slug)
            for kind in ("test_design", *[name for name, _ in REVIEWERS]):
                review = self.feature_value(slug, kind)
                if not review:
                    continue
                # Only a review of the current code, requirements and policy can be reused.
                current = False
                if stage == "build":
                    base = review.get("base")
                    current = review.get("inputs") == review_inputs(self, slug) and (
                        kind == "test_design" or bool(base and review.get("change")
                                                       and review["change"] == snapshot.change(base)))
                out[kind] = {"verdict": review.get("verdict"), "at": review.get("at"), "current": current}
            out["pr"] = self.feature_value(slug, "pr")
        for f in self.features():
            stage, st = self.current_stage(f)
            out["features"].append({"slug": f, "stage": stage, "stage_state": st,
                                    "done": self.is_done(f)})
        if code_gate(self, sid) is None:
            out["code_gate"] = "open"
        out["progress"] = plan_progress(self, slug)
        out["to_record"] = quality.steps_to_record(self, slug, out["progress"]["done"])
        out["verify"]["diagnosis_required"] = diagnosis_needed(self.session(sid), slug)
        if include_readiness and out["stage"] == "build":
            out["readiness"] = readiness(self, sid, state=out, snapshot=snapshot)
        return out


# ------------------------------------------------------------------- hook helpers


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def pre_decision(decision, reason):
    """Deny or ask. A hook never approves a call: Claude Code's own permission flow decides it."""
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                 "permissionDecision": "deny" if decision == "deny" else "ask",
                                 "permissionDecisionReason": reason}})


def pre_context(context):
    """Add context for Claude without touching the normal permission flow."""
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": context}})


def load_hook(name):
    try:
        data = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)
    start = data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR")
    root = find_root(start) or find_root(os.environ.get("CLAUDE_PROJECT_DIR"))
    if not root:
        sys.exit(0)  # SDLC not enabled in this repository
    try:
        return data, Project(root)
    except ConfigError as exc:
        config_failure(name, exc, data)


def risk_level(p, slug):
    if not slug:
        return None
    plan = quality.document(p, slug, "plan")
    declared = quality.field(plan, "risk") or "normal"
    if (quality.field(plan, "approval_level") == "elevated"
            or any(matches(name, p.cfg["high_risk_paths"]) for name in planned_files(p, slug) or [])):
        return "high"
    return declared if declared in ("low", "normal", "high") else "high"


def checks_for(p, slug):
    return p.cfg["verify"] + (p.cfg["high_risk_verify"] if risk_level(p, slug) == "high" else [])


# Plans approved from 0.17.2 on carry this number. An earlier plan keeps the earlier rules until
# the user approves it again, so an upgrade never closes work that is already in progress.
QUALITY_CONTRACT = 2


def current_contract(p, slug):
    return bool(slug) and p.approvals(slug).get("plan", {}).get("contract", 1) >= QUALITY_CONTRACT


def design_target(p, slug):
    """The design artifact a review is recorded for: the one that waits for the user's approval.
    A plan approved under the earlier checks waits for the approval that adopts the current ones,
    and a high-risk plan cannot get that approval without a review of its current text."""
    stage, st = p.current_stage(slug)
    if stage in DESIGN_STAGES:
        return stage if st in ("draft", "stale") else None
    return "plan" if stage == "build" and not current_contract(p, slug) else None


def evidence_required(p, slug):
    """Command evidence needs commands to run. The commands are the feature's own: a high-risk
    feature also runs `high_risk_verify`, even when `verify` is empty."""
    return current_contract(p, slug) and bool(checks_for(p, slug))


def plan_progress(p, slug):
    """The step count every interface and readiness share. With command evidence an entry
    counts only when it carries the result its step declares."""
    return quality.progress(p, slug, strict=evidence_required(p, slug))


def needs_reproduction(p, slug):
    return evidence_required(p, slug) and quality.is_fix(p, slug)


def evidence_key(p, slug, stage="plan"):
    """The approved requirements up to `stage`. Policy files and configuration are left out:
    a merged CLAUDE.md must not void a reproduction that cannot be repeated after the fix."""
    approvals = p.approvals(slug)
    rows = []
    for name in STAGES:
        approval = approvals.get(name, {})
        rows.append((name, approval.get("sha256"), approval.get("skipped"), approval.get("reason")))
        if name == stage:
            break
    return digest_json([slug, rows])


def test_review_required(p, slug):
    if not current_contract(p, slug):
        return False
    plan = quality.document(p, slug, "plan")
    return risk_level(p, slug) == "high" or quality.field(plan, "test_review") == "required"


def code_gate(p, sid):
    """Return None when code edits are allowed, otherwise the reason they are not."""
    slug = p.active(sid)
    if slug and p.current_stage(slug)[0] == "build" and test_review_required(p, slug):
        review = p.feature_value(slug, "test_design") or {}
        if review.get("verdict") != "ready" or review.get("inputs") != review_inputs(p, slug):
            return "Run the independent test design review in ai-sdlc:build before implementation."
    if slug and needs_reproduction(p, slug) and p.current_stage(slug)[0] == "build":
        if not regression_current(p, slug, locked=True):
            return ("Before fixing production code run sdlc baseline, add a regression test, "
                    "run sdlc reproduce --expect 'specific failure', then sdlc lock-tests. "
                    "Use the supplied --session ID for every command.")
        return None
    if p.session(sid).get("fasttrack") and not quality.is_fix(p, slug):
        return None
    if not slug:
        return "No active SDLC feature. " + TRIVIAL_RULE
    stage, st = p.current_stage(slug)
    if stage == "build":
        return None
    return ("Feature `%s` is at stage %s (%s.md is %s). Code edits open only after the user "
            "approves intent, spec and plan (`sdlc approve <stage>`). Continue with skill %s."
            % (slug, STAGE_LABEL[stage], stage, st, STAGE_SKILL[stage]))


def check_target(p, rel, sid, via_bash=False):
    """Return (decision, reason) for writing to a repo-relative path."""
    kind = p.classify(rel)
    if kind == "state":
        return "deny", ".sdlc/ is managed by the SDLC hooks. Use the `sdlc` CLI or ask the user."
    if kind == "approvals":
        return "deny", ("approvals.json is written only when the user types `sdlc approve <stage>` "
                        "in chat. Ask the user to approve.")
    if kind == "artifact":
        parts = rel[len(p.art_rel) + 1:].split("/")
        if len(parts) == 2 and parts[1] in ("spec.md", "plan.md"):
            slug, name = parts
            approvals = p.approvals(slug)
            if p.stage_state(slug, "intent", approvals) != "approved":
                return "deny", ("intent.md of `%s` is not approved. Ask the user to review it and "
                                "type `sdlc approve intent` before writing %s." % (slug, name))
            if name == "plan.md" and p.stage_state(slug, "spec", approvals) not in ("approved", "skipped"):
                return "deny", ("spec.md of `%s` is not approved. Ask the user to type `sdlc approve "
                                "spec` (or `sdlc skip spec <reason>` for small changes)." % slug)
        return "allow", None
    if kind == "protected":
        return "ask", "%s controls the SDLC or agent behaviour; the user must confirm this edit." % rel
    if kind == "test" and p.tests_locked():
        return "deny", ("Test files are locked (bugfix flow: the failing test is the contract). Fix "
                        "the code, not the test. Only the user can type `sdlc unlock tests`.")
    if kind in ("docs", "test"):
        return "allow", None
    if matches(rel, p.cfg["high_risk_paths"]):
        slug = p.active(sid)
        building = bool(slug) and p.current_stage(slug)[0] == "build"
        # A plan approved before the risk levels existed keeps the access it was approved with.
        if not building or (current_contract(p, slug) and risk_level(p, slug) != "high"):
            return "deny", "High-risk path. Include it in an approved high-risk plan before editing."
    reason = code_gate(p, sid)
    if reason:
        if via_bash:
            reason = "Shell write to %s blocked. %s" % (rel, reason)
        return "deny", reason
    return "allow", None


# ------------------------------------------------------------------ shell parsing

REDIRECT = re.compile(r"(?:^|[^<>&0-9])[0-9]*>{1,2}\|?\s*(?!&)([^\s;&|<>()]+)")
SAFE_SINKS = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty")
TMP_VARS = ("$TMPDIR", "${TMPDIR")
TMP_PREFIXES = ("/tmp/", "/private/tmp/", "/var/folders/") + TMP_VARS
INPLACE = re.compile(r"^(sed|gsed|perl|ruby)$")


def split_segments(cmd):
    return [s for s in re.split(r"&&|\|\||[;|\n]", cmd) if s.strip()]


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(.*?)^\s*\2\s*$", re.S | re.M)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")


QUOTE_MARK = re.compile(r"\x01(\d+)\x01")
SHELL_VAR = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
SEPARATOR = re.compile(r"(&&|\|\||[;|\n])")
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
ASSIGNED = re.compile(r"(?<![\w$])([A-Za-z_]\w*)\+?=|\$\{([A-Za-z_]\w*):?[=+]")
# Past any of these a variable may hold another value (or an assignment may not have run):
# compound commands, subshells, substitutions, and builtins that set variables or $PWD.
COMPOUND = re.compile(r"[()`]|(?:^|\s)(?:[{}]|if|then|else|elif|fi|for|while|until|do|done|case|esac|select"
                      r"|function|eval|source|\.|declare|typeset|local|readonly|read|unset|mapfile"
                      r"|readarray|getopts|let|printf|cd|pushd|popd|wait|coproc|exec)(?=\s|$)")


def hide_quotes(text):
    """Quoted strings -> \\x01N\\x01 markers, so `;`, `|` and `>` inside them stay text.
    A raw \\x01 in the command is replaced first, so no marker can be forged."""
    quoted = []

    def keep(m):
        quoted.append(m.group(0))
        return "\x01%d\x01" % (len(quoted) - 1)
    return QUOTED.sub(keep, text.replace("\x01", "�")), quoted


def shell_word(token, quoted, env):
    """A word of hidden text as the shell reads it: known variables expanded (never inside
    single quotes) and quotes removed. Unknown variables stay as written."""
    def expand(text):
        return SHELL_VAR.sub(lambda m: env.get(m.group(1) or m.group(2), m.group(0)), text)

    def unquote(m):
        q = quoted[int(m.group(1))]
        return q[1:-1] if q[0] == "'" else expand(q[1:-1])
    return QUOTE_MARK.sub(unquote, expand(token))


def literal_value(value, quoted):
    """The text of an assigned value that expands nothing, or None."""
    double = [quoted[int(n)] for n in QUOTE_MARK.findall(value) if quoted[int(n)][0] == '"']
    if re.search(r"[$`]", value) or any(re.search(r"[$`]", q) for q in double):
        return None
    text = shell_word(value, quoted, {})
    return text if text and not re.search(r"[\s*?\[]", text) else None


def split_words(seg):
    try:
        return shlex.split(seg)
    except ValueError:
        return seg.split()


SUFFIX = re.compile(r"^[.~_][^/\s]*$")
# What the shell expands in a word before a program sees it: a word with any of these is not
# the path its text spells.
EXPANDS = re.compile(r"[$`*?\[{~]")
# GNU sed long options a script or value hangs on, with the shortest prefix getopt_long
# takes for each (`--f` is ambiguous with --follow-symlinks).
SED_LONG = {"in-place": 1, "expression": 1, "file": 2, "line-length": 1}
# perl/ruby letters whose value is the rest of the cluster (`-Ilib`, `-Mstrict`, `-rjson`),
# and letters followed by optional digits after which the cluster goes on (`-0777`, `-l`).
VALUE_LETTERS = {"perl": "IMmxdDF", "ruby": "IrCEFKx"}
DIGIT_LETTERS = {"perl": "0lC", "ruby": "0TW"}


def sed_long(name):
    return next((opt for opt, least in SED_LONG.items() if len(name) >= least and opt.startswith(name)), None)


def inplace_targets(prog, args, literal, exists):
    """Files an in-place edit writes, as words of hidden text: `sed`/`gsed` with -i, -I or
    --in-place, `perl`/`ruby` with -i. None when nothing is edited in place; ["?"] when no
    file is left. `literal(word)` is the word without quotes and with nothing expanded;
    `exists(word)` says whether it names an existing path (unknown words count as existing).

    BSD sed takes a backup suffix as a word of its own (`sed -i '' ...`), GNU sed never does.
    Where that word could be either, the BSD reading is taken, and the word the GNU reading
    would edit is added back when it names an existing file: in-place edits never create one.
    perl, ruby and BSD sed read no option after the first operand (every later word is a
    file); GNU sed reads options anywhere: for sed both readings' files count."""
    is_sed = prog in ("sed", "gsed")
    script_letters = "ef" if is_sed else ("eE" if prog == "perl" else "e")
    inplace = script_given = script_before = False
    suffix_word = first = None
    positional, i = [], 0
    while i < len(args):
        word, lit = args[i], literal(args[i])
        i += 1
        if lit == "--":
            positional += args[i:]
            break
        if lit.startswith("--"):
            name, eq, _ = lit[2:].partition("=")
            opt = sed_long(name) if is_sed and name else None
            if opt == "in-place":
                inplace = True
            elif opt in ("expression", "file", "line-length"):
                script_given = script_given or opt != "line-length"
                i += 0 if eq else 1
            continue
        if not lit.startswith("-") or lit == "-":
            if first is None:
                first, script_before = i - 1, script_given
            positional.append(word)
            if not is_sed:
                positional += args[i:]  # perl and ruby read no option past the first operand
                break
            continue
        letters, j = lit[1:], 0
        while j < len(letters):
            c, rest = letters[j], letters[j + 1:]
            if c == "i" or (is_sed and c == "I"):
                inplace = True
                # BSD sed: a suffix of its own may follow a bare -i/-I ('' for no backup).
                if not rest and prog == "sed" and i < len(args):
                    nxt = literal(args[i])
                    if nxt == "" or SUFFIX.match(nxt):
                        suffix_word, i = args[i], i + 1
                break  # the rest of the cluster, if any, is the suffix
            if c in script_letters:
                script_given = True
                i += 0 if rest else 1  # the script is attached, or the next word
                break
            if is_sed and c == "l":
                # GNU -l N takes digits; BSD -l is a flag of its own.
                if not rest and i < len(args) and literal(args[i]).isdigit():
                    i += 1
                break
            if not is_sed and c in VALUE_LETTERS.get(prog, ""):
                break
            j += 1
            if not is_sed and c in DIGIT_LETTERS.get(prog, ""):
                while j < len(letters) and letters[j].isdigit():
                    j += 1
    if not inplace:
        return None
    files = positional if script_given else positional[1:]
    if is_sed and first is not None:
        # The BSD reading: past the first operand every word is a file (`--` there is not one
        # anyone edits), the operand itself too when a script was given before it.
        rest = [w for w in args[first + 1:] if literal(w) != "--"]
        bsd = ([args[first]] if script_before else []) + rest
        files = files + [w for w in bsd if w not in files]
    if suffix_word is not None:
        # The GNU reading edits the suffix word (a script was given) or the first positional.
        other = suffix_word if script_given else (positional[0] if positional else None)
        if other is not None and exists(other):
            files = [other] + files
    return files or ["?"]


def segment_targets(seg, tokens, quoted, cwd=None, can_stat=False):
    """Write targets of one command segment, as words of hidden text. Only with `can_stat`
    (one simple command, so the hook's cwd is the command's) and a word the shell does not
    expand does the hook look a word up on disk; otherwise every word counts as existing."""
    targets = [m.group(1) for m in REDIRECT.finditer(seg)]

    def literal(w):
        return shell_word(w, quoted, {})

    # The program follows prefix assignments and the keywords of a list (`do sed ...`).
    while tokens and (re.match(r"^\w+=", tokens[0]) or literal(tokens[0]) in KEYWORDS):
        tokens = tokens[1:]
    if not tokens:
        return targets

    def exists(w):
        text = literal(w)
        return (not can_stat or bool(EXPANDS.search(text))
                or os.path.exists(os.path.join(cwd or os.getcwd(), text)))

    # A quoted program name is still that program; `(sed` and `{sed` open a group before it.
    prog = os.path.basename(literal(tokens[0]).lstrip("({"))
    args = tokens[1:]
    if prog == "tee":
        targets += [a for a in args if not a.startswith("-")]
    elif INPLACE.match(prog):
        targets += inplace_targets(prog, args, literal, exists) or []
    elif prog in ("cp", "mv", "install", "rsync", "ln") and args:
        positional = [a for a in args if not a.startswith("-")]
        if len(positional) >= 2:
            targets.append(positional[-1])
    elif prog in ("patch",) or (prog == "git" and args[:1] == ["apply"]):
        targets.append("?")
    elif prog in ("touch", "truncate"):
        targets += [a for a in args if not a.startswith("-")]
    elif prog == "dd":
        targets += [a[3:] for a in args if a.startswith("of=")]
    return targets


def bash_write_targets(cmd, cwd=None):
    """Best-effort list of paths a shell command writes to ("?" means unknown).

    A variable in a target is expanded only from a literal value that the command assigns
    once, at top level, before the target, with no compound syntax or variable-setting
    builtin before either. Any other variable stays as written: the strict reading."""
    hidden, quoted = hide_quotes(HEREDOC.sub(lambda m: "<<" + m.group(3), cmd))
    counts = {}
    for m in ASSIGNED.finditer(hidden):
        name = m.group(1) or m.group(2)
        counts[name] = counts.get(name, 0) + 1
    parts = SEPARATOR.split(hidden)
    # Words are looked up on disk only in one simple command: anything more (a list, a loop,
    # a subshell, cd in any spelling) can run the command elsewhere than the hook's cwd.
    can_stat = len(parts) == 1 and not COMPOUND.search(hidden)
    env, straight, targets = {}, True, []
    for i in range(0, len(parts), 2):
        seg = parts[i]
        before = parts[i - 1] if i else ";"
        after = parts[i + 1] if i + 1 < len(parts) else ";"
        if COMPOUND.search(seg):
            env, straight = {}, False
        tokens = split_words(seg)
        found = segment_targets(seg, tokens, quoted, cwd, can_stat)
        targets += [shell_word(t, quoted, env) for t in found]
        words = tokens[1:] if tokens[:1] == ["export"] else tokens
        if (straight and words and before in (";", "\n") and after != "|"
                and all(ASSIGNMENT.match(w) for w in words)):
            for w in words:
                name, value = w.split("=", 1)
                text = literal_value(value, quoted)
                if text is not None and counts.get(name) == 1:
                    env[name] = text
    clean = []
    for t in targets:
        t = t.strip("'\"")
        if t and t != "?":
            t = os.path.normpath(t)
        # A literal temp path can still be inside the repo (a checkout under /tmp), so the
        # caller's repo check decides. Only $TMPDIR, which the hook cannot expand, is skipped.
        if not t or t in SAFE_SINKS or t.startswith(TMP_VARS):
            continue
        clean.append(t)
    return clean


SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "eval", "ssh", "su", "watch")
RUNNER = re.compile(r"^(?:(?:ba|z|da|k)?sh|fish|python[\d.]*|node|deno|bun|tsx|ts-node|ruby|perl|php"
                    r"|sudo|env|nohup|exec|command|xargs|time|if|then|else|elif|do|while|until|!)$")
SUBSTITUTION = re.compile(r"\$\(|`")
PATHLIKE = re.compile(r"/|\.\w+$")
MARK = re.compile(r"\x00(\d+)\x00")


def program(token):
    return os.path.basename(token.lstrip("$({`"))


def run_positions(tokens):
    """Indexes of the tokens that name what runs: the program and the word after a runner
    (bash, python3, node, tsx, sudo, xargs, `do`...), e.g. `deploy.sh` in `bash deploy.sh`."""
    out, expect = set(), True
    for i, t in enumerate(tokens):
        if t.startswith("-") or re.match(r"^\w+=", t):
            continue
        if expect:
            out.add(i)
        expect = bool(RUNNER.match(program(t)))
    return out


def inside_name(token, start, end):
    """True when token[start:end] is only part of a file or directory name in a path."""
    if not PATHLIKE.search(token) or "/" in token[start:end]:
        return False
    return token.find("/", end) != -1 or (start, end) != (token.rfind("/", 0, start) + 1, len(token))


def invokes(pattern, tokens):
    """True when pattern matches the command itself, not just a word in a file name argument."""
    spans, pos = [], 0
    for t in tokens:
        spans.append((pos, pos + len(t)))
        pos += len(t) + 1
    runs = run_positions(tokens)
    for m in re.finditer(pattern, " ".join(tokens)):
        s, e = m.span()
        i = next((i for i, (a, b) in enumerate(spans) if a <= s and e <= b), None)
        if i is None or i in runs or not inside_name(tokens[i], s - spans[i][0], e - spans[i][0]):
            return True
    return False


def gated_pattern(cmd, patterns):
    """First gated pattern the command runs, or None. Heredoc bodies and quoted text with
    spaces count only when the command runs a shell (`bash -c`, `ssh host '...'`, `| sh`,
    `sh <<EOF`) or the shell expands `$(...)` in them."""
    literals = []

    def hide(text, expands):
        literals.append((text, expands))
        return "\x00%d\x00" % (len(literals) - 1)

    def quoted(m):
        s = m.group(0)
        return hide(s[1:-1], s[0] == '"') if re.search(r"\s", s) else s

    def scan(text, depth):
        if depth > 4:  # pathological nesting: fall back to a plain search
            return next((p for p in patterns if re.search(p, text)), None)
        text = HEREDOC.sub(lambda m: "<<" + hide(m.group(4), not m.group(1)) + m.group(3), text)
        segments = split_segments(QUOTED.sub(quoted, text))
        shell = any(program(t) in SHELLS for seg in segments for t in seg.split())
        for seg in segments:
            tokens = [MARK.sub("''", t) for t in seg.split()]
            found = next((p for p in patterns if invokes(p, tokens)), None)
            for n in MARK.findall(seg):
                body, expands = literals[int(n)]
                if not found and (shell or expands and SUBSTITUTION.search(body)):
                    found = scan(body, depth + 1)
            if found:
                return found
        return None

    return scan(cmd, 0) if patterns else None


# `git push` options that only change how a branch update is sent. Anything else (force,
# delete, tags, mirror, all, prune, an abbreviated long option) is read as more than that.
PUSH_SAFE_LONG = frozenset(("--set-upstream", "--dry-run", "--quiet", "--verbose", "--progress",
                            "--no-progress", "--verify", "--no-verify", "--porcelain", "--atomic",
                            "--no-atomic", "--ipv4", "--ipv6", "--thin", "--no-thin", "--signed",
                            "--no-signed", "--recurse-submodules", "--no-recurse-submodules",
                            "--push-option", "--repo"))
PUSH_LONG_VALUE = ("--push-option", "--repo")
PUSH_SAFE_SHORT = "unqv46o"
# git commands that may run before a push in the same command without moving HEAD or making tags.
SAFE_BEFORE_PUSH = ("add", "commit", "status", "diff", "log", "show", "fetch", "push")
GIT_PUSH = re.compile(r"\bgit(?:\s+-[Cc]\s+\S+|\s+--?[\w.-]+(?:=\S+)?)*\s+push\b")


def push_branches(cmd, cwd):
    """The branches the command's `git push` calls update, or None when one of them may do
    more than update a branch (force, delete, tags, mirror) or the hook cannot tell where it
    pushes. Strict: a push hidden in quotes, a heredoc or a substitution, a variable, an
    option it does not know, or an unknown current branch all read as None."""
    if HEREDOC.search(cmd) or SUBSTITUTION.search(cmd):
        return None
    hidden, quoted = hide_quotes(cmd)
    if re.search(r"\bGIT_\w*=", hidden):
        return None  # another repository, work tree or configuration
    parts = SEPARATOR.split(hidden)
    knows_cwd = not COMPOUND.search(hidden)
    branches, seen = [], 0
    # Whether an earlier part of the command may have moved HEAD or made a tag, so the
    # repository as the hook sees it now is not the one the push will see.
    moved = [False]

    def git_out(*args):
        rc, out = git(cwd, *args)
        return out.decode().strip() if rc == 0 else ""

    def current():
        """Where a push of the current branch goes (its push ref, else its own name)."""
        if not knows_cwd or moved[0] or git_out("config", "--get", "push.default") == "matching":
            return None
        if git_out("config", "--get-regexp", r"^remote\..*\.push$"):
            return None  # configured push refspecs can send the branch anywhere
        head = git_out("symbolic-ref", "-q", "--short", "HEAD")
        if not head:
            return None
        remote = git_out("for-each-ref", "--format=%(push:remoteref)", "refs/heads/" + head)
        return remote[len("refs/heads/"):] if remote.startswith("refs/heads/") else head

    def is_tag(name):
        return not knows_cwd or moved[0] or bool(git_out("show-ref", "--tags", "--", "refs/tags/" + name))

    for seg in parts[0::2]:
        words = [shell_word(t, quoted, {}) for t in split_words(seg)]
        runs = run_positions(words)
        safe_segment = False
        for i, word in enumerate(words):
            if i not in runs or program(word) != "git":
                continue
            if any(ASSIGNMENT.match(w) for w in words[:i]):
                return None  # `VAR=x git push`: an environment the hook does not share
            j = i + 1
            while j < len(words) and words[j].startswith("-"):
                # Another repository, or configuration that can change where a push goes.
                if words[j].split("=", 1)[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
                    return None
                j += 1
            sub = words[j] if j < len(words) else ""
            safe_segment = sub in SAFE_BEFORE_PUSH
            if sub != "push":
                break
            seen += 1
            args, positional, k = words[j + 1:], [], 0
            while k < len(args):
                a = args[k]
                if EXPANDS.search(a):
                    return None
                if a == "--":
                    positional += args[k + 1:]
                    break
                if a.startswith("--"):
                    name, _, value = a.partition("=")
                    if name not in PUSH_SAFE_LONG or name == "--recurse-submodules" and value != "check":
                        return None  # on-demand and only push the submodules' branches too
                    k += 2 if name in PUSH_LONG_VALUE and "=" not in a else 1
                    continue
                if a.startswith("-") and len(a) > 1:
                    letters = a[1:]
                    value_at = letters.find("o")
                    checked = letters if value_at < 0 else letters[:value_at]
                    if any(c not in PUSH_SAFE_SHORT for c in checked):
                        return None
                    k += 2 if value_at == len(letters) - 1 else 1
                    continue
                positional.append(a)
                k += 1
            refspecs = positional[1:]
            if not refspecs:
                refspecs = ["HEAD"]
            for ref in refspecs:
                if EXPANDS.search(ref) or ref.startswith(("+", "^")):
                    return None
                src, _, dst = ref.partition(":")
                if not src:
                    return None  # `:branch` deletes it
                is_head = src.upper() == "HEAD" or src == "@"
                dst = dst or src
                if dst.upper() == "HEAD" or dst == "@":
                    dst = current()
                if not dst or not is_head and is_tag(src):
                    return None
                if dst.startswith("refs/heads/"):
                    dst = dst[len("refs/heads/"):]
                if dst.startswith("refs/") or is_tag(dst):
                    return None
                branches.append(dst)
            break
        if not safe_segment and words:
            moved[0] = True
    # Every `git push` the shell would run must be one the hook read.
    return branches if seen and seen == len(GIT_PUSH.findall(cmd)) else None


STATE_REF = re.compile(r"approvals\.json|(^|[\s/'\"=])\.sdlc(/|\b)|(?:sdlc|codex)\.py")
READERS = frozenset(("cat", "head", "tail", "ls", "wc", "grep", "egrep", "fgrep", "jq", "diff", "cmp",
                     "stat", "shasum", "sha256sum", "md5", "md5sum", "cksum", "cut", "tr", "nl", "echo",
                     "printf", "read", "pwd", "cd", "basename", "dirname", "realpath", "readlink", "test",
                     "[", "true", "false", "sdlc"))
# `add` and `commit` record files as they are: that is how approvals.json gets committed.
GIT_READERS = frozenset(("status", "log", "show", "diff", "rev-parse", "ls-files", "ls-tree", "ls-remote",
                         "cat-file", "blame", "grep", "describe", "shortlog", "add", "commit"))
FIND_ACTIONS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
KEYWORDS = frozenset(("if", "then", "else", "elif", "fi", "while", "until", "do", "done", "!", "{", "}",
                      "time"))
OPERATORS = "();<>|&\n"
EXPANSION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


def git_reads(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-c" or args[i].startswith("--config-env"):
            return False
        i += 2 if args[i] == "-C" else 1
    return (i < len(args) and args[i] in GIT_READERS and not any(
        a.startswith(("--output", "-O", "--open-files-in-pager", "--upload-pack", "--exec")) for a in args))


def sed_reads(args):
    """sed without in-place editing, script files or the w/W/e commands that write or run."""
    scripts, expect = [], False
    for a in args:
        if expect:
            scripts.append(a)
            expect = False
        elif a.startswith("--"):
            if a.startswith(("--in-place", "--file")):
                return False
            if a.startswith("--expression"):
                scripts += a.split("=", 1)[1:]
                expect = "=" not in a
        elif a.startswith("-") and len(a) > 1:
            flags = a[1:]
            expect = flags.endswith("e")
            if set(flags.rstrip("e")) - set("nErsuz") or flags.count("e") > 1:
                return False
        elif not scripts:
            scripts.append(a)
    return bool(scripts) and not any(re.search(r"[wWe]", s) for s in scripts)


def segment_reads(words):
    while words and (words[0] in KEYWORDS or re.match(r"^\w+=", words[0])):
        words = words[1:]
    if not words or words[0] == "for":  # a loop header runs nothing but its expansions
        return True
    name, args = os.path.basename(words[0]), words[1:]
    if name == "git":
        return git_reads(args)
    if name == "sed":
        return sed_reads(args)
    if name == "find":
        return not any(a in FIND_ACTIONS for a in args)
    return name in READERS


def expansions_read(word):
    while True:
        m = EXPANSION.search(word)
        if not m:
            return "$(" not in word and "`" not in word
        if not reads_only(m.group(1) if m.group(1) is not None else m.group(2)):
            return False
        word = word[:m.start()] + word[m.end():]


def reads_only(cmd):
    """True when every program in cmd only reads (READERS, git log/show/add/commit..., find
    without actions, sed without -i/w/e), $(...) included, and redirects go only to /dev/* or tmp.
    Quoted heredoc bodies are data; an unquoted one expands, so its lines count as commands."""
    text = HEREDOC.sub(lambda m: "<<" + m.group(3) if m.group(1) else m.group(0), cmd)
    lex = shlex.shlex(text, posix=True, punctuation_chars=OPERATORS)
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    try:
        tokens = list(lex)
    except ValueError:
        return False
    segments, words, redirect = [], [], None
    for tok in tokens:
        if tok and all(c in OPERATORS for c in tok):
            is_redirect = tok == ">|" or not any(c in "();|\n" for c in tok) and any(c in "<>" for c in tok)
            redirect = tok if is_redirect else None
            if is_redirect and words and words[-1].isdigit():
                words.pop()  # the fd number of `2>/dev/null`, not an argument
            elif not is_redirect:
                segments.append(words)
                words = []
            continue
        if not expansions_read(tok):
            return False
        if redirect is None:
            words.append(tok)
        elif ">" in redirect and not (tok.isdigit() or tok in SAFE_SINKS
                                      or os.path.normpath(tok).startswith(TMP_PREFIXES)):
            return False
        redirect = None
    segments.append(words)
    return all(segment_reads(w) for w in segments)


# -------------------------------------------------------------------- user commands

USER_CMD = re.compile(r"^\s*sdlc\s+([a-z-]+)(?:\s+(.*))?$", re.I)
USER_ONLY = ("approve", "skip", "require", "outcome", "trivial", "unlock", "feature", "done", "ui")
NESTED_USER_CMD = re.compile(r"\bsdlc\s+(?:%s)\b" % "|".join(USER_ONLY), re.I)
# The desktop app prepends notes (e.g. linked sessions) to the user's prompt as these blocks.
APP_NOTES = re.compile(r"^(?:\s*<system-reminder>.*?</system-reminder>)+", re.S)
AGENT_CLI = [r"\bclaude(?:-code)?\b", r"\bcodex\b"]


def user_line(prompt):
    """Only a standalone message is a command, including after desktop reminders."""
    lines = APP_NOTES.sub("", prompt or "", count=1).strip().splitlines()
    return lines[0] if len(lines) == 1 else ""


def invalidate_after(approvals, stage):
    later = [s for s in STAGES[STAGES.index(stage) + 1:] if s in approvals]
    for key in later:
        del approvals[key]
    return later


def handle_user_command(p, sid, line, codex=False):
    m = USER_CMD.fullmatch(line)
    if not m:
        return None
    verb, rest = m.group(1).lower(), (m.group(2) or "").strip()
    args = rest.split()
    if ((verb in ("done", "status") and args) or
            (verb == "unlock" and rest.lower() != "tests") or
            (verb == "feature" and len(args) != 1) or
            (verb == "skip" and len(args) < 2) or
            (verb == "trivial" and len(args) > 1 and args[0].lower() in ("off", "end", "stop"))):
        return "[SDLC] Invalid command arguments. No action was performed. Show the command usage."
    user = who()

    if verb == "approve":
        stage = args[0].lower() if args else ""
        slug = p.active(sid)
        bound = len(args) == 5 and args[1] == "--feature" and args[3] == "--sha256"
        if len(args) > 1 and not bound:
            return "[SDLC] Approval failed: invalid approval arguments. Refresh the card or type `sdlc approve <stage>`."
        if stage not in STAGES:
            return "[SDLC] Usage: `sdlc approve intent|spec|plan`. Tell the user."
        if not slug:
            return "[SDLC] Approval failed: no active feature. Tell the user."
        if bound and args[2] != slug:
            return "[SDLC] Approval failed: the active feature changed. Refresh the card; nothing was approved."
        path = os.path.join(p.fdir(slug), stage + ".md")
        if not os.path.isfile(path):
            return "[SDLC] Approval failed: %s does not exist. Tell the user." % p.rel(path)
        approvals = p.approvals(slug)
        for prev in STAGES[:STAGES.index(stage)]:
            if p.stage_state(slug, prev, approvals) not in ("approved", "skipped"):
                return ("[SDLC] Approval failed: %s must be approved first "
                        "(it is %s). Tell the user." % (prev, p.stage_state(slug, prev, approvals)))
        digest = sha256_file(path)
        shown = p.session(sid).get("shown")
        old = approvals.get(stage)
        same = bool(old) and old.get("sha256") == digest and (not bound or args[4] == digest)
        # The user already approved this text. Approving it again only adopts the current checks.
        adopt = same and stage == "plan" and old.get("contract", 1) < QUALITY_CONTRACT
        if same and not adopt:
            return "[SDLC] This version of %s.md is already approved." % stage
        if not adopt and codex and not bound and (not shown or shown["stage"] != stage):
            return ("[SDLC] Approval failed: this session has not shown the pending %s.md. "
                    "Show the current document and ask the user to confirm it." % stage)
        if not adopt and ((bound and args[4] != digest) or
                          (not bound and shown and shown["stage"] == stage and
                           (shown["feature"] != slug or shown["sha256"] != digest))):
            return "[SDLC] Approval failed: the document changed. Refresh the card; nothing was approved."
        if stage == "plan" and risk_level(p, slug) == "high":
            if p.stage_state(slug, "spec", approvals) != "approved":
                return "[SDLC] High risk requires a spec. Use sdlc require spec to reopen it."
            design = p.design_review(slug, "plan") or {}
            if not design.get("current") or design.get("verdict") != "ready":
                return ("[SDLC] High risk requires a current ready plan design review." +
                        (" Run the plan design review on the approved plan, then approve it again."
                         if adopt else ""))
        invalidated = invalidate_after(approvals, stage)
        approvals[stage] = {"sha256": digest, "by": user, "at": now()}
        if stage == "plan":
            approvals[stage]["contract"] = QUALITY_CONTRACT
            if os.path.isfile(os.path.join(p.fdir(slug), "progress.md")):
                approvals[stage]["prior_progress"] = True
        p.save_approvals(slug, approvals)
        p.audit("approve", feature=slug, stage=stage, by=user, sha256=digest)
        msg = "[SDLC] The user (%s) APPROVED %s.md of `%s` (sha256 %s)." % (user, stage, slug, digest[:12])
        if adopt:
            msg += (" The plan now follows the current quality checks: run sdlc baseline and record "
                    "each step with sdlc step.")
        if invalidated:
            msg += " Approvals of %s were reset because an upstream artifact changed." % ", ".join(invalidated)
        nxt, _ = p.current_stage(slug)
        msg += " Next: %s (skill %s). Remind the user to commit the artifacts." % (STAGE_LABEL[nxt], STAGE_SKILL[nxt])
        return msg

    if verb == "outcome":
        if (len(args) not in (2, 3) or args[0] not in p.features()
                or args[1] not in ("success", "false-ready", "escaped", "ci-pass", "ci-fail")
                or (args[1].startswith("ci-") and len(args) != 2)
                or (len(args) == 3 and not re.fullmatch(r"\d{1,9}(?:\.\d{1,6})?", args[2]))):
            return "[SDLC] Usage: sdlc outcome <feature> success|false-ready|escaped [total-cost-usd] or ci-pass|ci-fail"
        p.audit("outcome", feature=args[0], outcome=args[1],
                cost_usd=float(args[2]) if len(args) == 3 else None)
        return "[SDLC] Recorded local outcome for " + args[0] + "."

    if verb == "require":
        slug = p.active(sid)
        if not slug or rest != "spec" or p.stage_state(slug, "spec") != "skipped":
            return "[SDLC] Only a skipped spec can be reopened with sdlc require spec."
        approvals = p.approvals(slug)
        invalidate_after(approvals, "intent")
        p.save_approvals(slug, approvals)
        p.audit("require-spec", feature=slug, by=user)
        return "[SDLC] Spec reopened. Write the spec and re-approve the spec and plan."

    if verb == "skip":
        stage = args[0].lower() if args else ""
        reason = " ".join(args[1:])
        slug = p.active(sid)
        if stage not in SKIPPABLE:
            return "[SDLC] Only `sdlc skip spec <reason>` is allowed. Tell the user."
        if not slug or p.stage_state(slug, "intent") != "approved":
            return "[SDLC] Skip failed: the intent must be approved first. Tell the user."
        approvals = p.approvals(slug)
        if approvals.get(stage, {}).get("skipped"):
            return "[SDLC] The spec was already skipped. No approvals changed."
        if p.current_stage(slug)[0] != stage:
            return "[SDLC] Skip failed: only a pending spec can be skipped."
        invalidate_after(approvals, stage)
        approvals[stage] = {"skipped": True, "reason": reason, "by": user, "at": now()}
        p.save_approvals(slug, approvals)
        p.audit("skip", feature=slug, stage=stage, by=user, reason=reason)
        return "[SDLC] The user skipped %s for `%s` (%s). Next: write plan.md (skill ai-sdlc:plan)." % (stage, slug, reason)

    if verb == "trivial":
        sess = p.session(sid)
        if args and args[0].lower() in ("off", "end", "stop"):
            sess.pop("fasttrack", None)
            p.save_session(sid, sess)
            p.audit("fasttrack-off", session=sid, by=user)
            return "[SDLC] Fast-track ended by the user. Code gate follows the active feature again."
        sess["fasttrack"] = {"by": user, "at": now(), "reason": rest or "not given"}
        p.save_session(sid, sess)
        p.audit("fasttrack", session=sid, by=user, reason=rest)
        return ("[SDLC] The user enabled fast-track for this session (trivial change: %s). Code edits "
                "are allowed without intent/spec/plan. Keep the change minimal, still run verification "
                "(skill ai-sdlc:verify). If it grows beyond trivial, stop and propose `sdlc new <slug>`."
                % (rest or "no reason given"))

    if verb == "unlock":
        path = os.path.join(p.state, "tests-locked")
        if os.path.exists(path):
            os.remove(path)
        p.audit("unlock-tests", by=user)
        return "[SDLC] The user unlocked test files."

    if verb == "feature":
        slug = args[0] if args else ""
        if not SLUG.fullmatch(slug):
            return "[SDLC] Usage: `sdlc feature <slug>` (lowercase, digits, dashes). Tell the user."
        if p.is_done(slug):
            return "[SDLC] This feature is already closed. Select an open feature."
        p.set_active(slug, sid)
        p.audit("activate", feature=slug, by=user)
        exists = os.path.isfile(os.path.join(p.fdir(slug), "intent.md"))
        return "[SDLC] Active feature set to `%s` by the user.%s" % (
            slug, "" if exists or codex else " It has no intent.md yet: run `sdlc new %s` (skill ai-sdlc:intent)." % slug)

    if verb == "done":
        slug = p.active(sid)
        if not slug:
            return "[SDLC] Nothing to close: no active feature."
        if codex and not os.path.isfile(os.path.join(p.fdir(slug), "intent.md")):
            return "[SDLC] Nothing to close. The selected feature is absent from this checkout."
        approvals = p.approvals(slug)
        approvals["done"] = {"by": user, "at": now()}
        p.save_approvals(slug, approvals)
        p.set_active(None, sid)
        p.audit("done", feature=slug, by=user)
        return "[SDLC] The user closed feature `%s`. Remind them to commit approvals.json." % slug

    if verb == "status":
        return "[SDLC] The user asked for the SDLC status. Show it to them:"

    return ("[SDLC] Unknown command `sdlc %s`. User commands: approve <intent|spec|plan>, skip spec "
            "<reason>, require spec, trivial [reason|off], unlock tests, feature <slug>, done, "
            "outcome <feature> <success|false-ready|escaped|ci-pass|ci-fail>, status." % verb)


# --------------------------------------------------------------------- fingerprint


def git(root, *args, timeout=30):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout


def base_ref(p):
    """Where the feature branch left the default branch (merge-base), or HEAD when there is
    no default branch to compare with. Commits on the branch do not move it."""
    rc, out = git(p.root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    refs = [out.decode().strip()] if rc == 0 and out.strip() else []
    for ref in refs + ["origin/main", "origin/master", "main", "master"]:
        rc, out = git(p.root, "merge-base", "HEAD", ref)
        if rc == 0 and out.strip():
            return out.decode().strip()
    return "HEAD"


def base_commit(p):
    """base_ref as a fixed commit id. Without a default branch it is HEAD, which every commit
    moves, so a fingerprint that must survive commits keeps the commit it was taken against."""
    base = base_ref(p)
    if base == "HEAD":
        rc, out = git(p.root, "rev-parse", "--verify", "-q", "HEAD")
        if rc == 0 and out.strip():
            return out.decode().strip()
        return "EMPTY"
    return base


def current_branch(p):
    """The checked-out branch, or None on a detached HEAD and outside Git."""
    rc, out = git(p.root, "symbolic-ref", "--short", "-q", "HEAD")
    return os.fsdecode(out).strip() if rc == 0 else None


def has_branch(p, name):
    return git(p.root, "show-ref", "--verify", "--quiet", "refs/heads/" + name)[0] == 0


def remember_branch(p, slug, moved=False):
    """Tie the feature to the branch its first step is recorded on. The branch stays until it
    is gone, or until `sdlc branch` says the work moved: a step recorded elsewhere by mistake
    must not make the wrong branch the right one. A shared branch belongs to no feature.
    Returns the new branch, or None when nothing changed."""
    here = current_branch(p)
    rc, default = git(p.root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if (not here or matches(here, p.cfg["protected_branches"])
            or (rc == 0 and os.fsdecode(default).strip() == "origin/" + here)):
        return None
    known = (p.feature_value(slug, "branch") or {}).get("name")
    if here == known or (known and not moved and has_branch(p, known)):
        return None
    p.set_feature_value(slug, "branch", {"name": here, "at": now()})
    p.audit("branch", feature=slug, name=here, previous=known)
    return here


def off_branch(p, slug):
    """The feature's branch and the checked-out one, when this checkout lacks the feature's
    commits. A check run here then describes other code. A branch stacked on the feature's
    branch, or one it was merged into, contains them. A branch that is gone says nothing."""
    known = ((p.feature_value(slug, "branch") if slug else None) or {}).get("name")
    here = current_branch(p) if known else None
    if not here or here == known or not has_branch(p, known):
        return None
    rc, _ = git(p.root, "merge-base", "--is-ancestor", "refs/heads/" + known, "HEAD")
    return {"feature": known, "current": here} if rc == 1 else None


def off_branch_warning(p, slug):
    found = off_branch(p, slug)
    return found and (
        "WARNING: wrong branch. Feature `%s` is built on branch `%s`, but this checkout is on `%s` "
        "without those commits. Checks and sdlc step here describe other code, not the feature. Tell the user, and "
        "do not fix or record anything for the feature here. If its work moved to this branch, run "
        "sdlc branch." % (slug, found["feature"], found["current"]))


class Snapshot:
    """Share Git queries only within one read. Never reuse this across edits or checks."""
    def __init__(self, project):
        self.project = project
        self._base = None
        self._changes = {}
        self._files = {}

    def base(self):
        if self._base is None:
            self._base = base_commit(self.project)
        return self._base

    def change(self, base):
        if base not in self._changes:
            self._changes[base] = hash_files(self.project, self.files(base))
        return self._changes[base]

    def files(self, base):
        if base not in self._files:
            self._files[base] = changed_files(self.project, base)
        return self._files[base]


def changed_files(p, base):
    """Project paths including deletions, both sides of renames and untracked files."""
    rc, top = git(p.root, "rev-parse", "--show-toplevel")
    if rc != 0:
        return None
    names = set()
    tracked = (("ls-files", "--full-name", "-z", "--", ".") if base == "EMPTY" else
               ("diff", "--no-relative", "--no-renames", "--name-only", "-z", base, "--", "."))
    for args in (tracked, ("ls-files", "--full-name", "-o", "--exclude-standard", "-z", "--", ".")):
        rc, out = git(p.root, *args)
        if rc:
            raise RuntimeError("Cannot determine changes against %s. Check Git history." % base)
        names.update(os.fsdecode(n) for n in out.split(b"\0") if n)
    top = os.fsdecode(top.rstrip(b"\n"))
    return sorted(rel for rel in (p.rel(os.path.join(top, name)) for name in names)
                  if rel is not None and p.classify(rel) in ("protected", "test", "code"))


def fingerprint(p, base="HEAD", kinds=None):
    return hash_files(p, changed_files(p, base), kinds)


def hash_files(p, names, kinds=None):
    if names is None:
        return None
    h = hashlib.sha256()
    count = 0
    for rel in names:
        if kinds and p.classify(rel) not in kinds:
            continue
        count += 1
        h.update(os.fsencode(rel) + b"\0")
        full = os.path.join(p.root, rel)
        if os.path.isfile(full):
            h.update(b"x" if os.stat(full).st_mode & 0o111 else b"-")
            h.update(sha256_file(full).encode())
        else:
            h.update(b"<deleted>")
    return h.hexdigest() if count else "clean"


def run_verify(p, show_output=False, failure=None, slug=None, failures=None):
    """Run configured verify commands. Returns (ok, report).

    Checks stop at the first failing command. Given a `failures` list, every command runs and
    each failing one is appended, so an earlier red check cannot hide a later one."""
    commands = checks_for(p, slug)
    reports = []
    for index, cmd in enumerate(commands):
        found = None
        try:
            r = subprocess.run(cmd, shell=True, cwd=p.root, capture_output=True, text=True, errors="replace",
                               timeout=p.cfg["verify_timeout_sec"])
        except subprocess.TimeoutExpired:
            found = {"index": index, "code": None, "output": ""}
            reports.append("`%s` timed out after %ss." % (cmd, p.cfg["verify_timeout_sec"]))
        else:
            tail = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-60:])[-6000:]
            if r.returncode != 0:
                found = {"index": index, "code": r.returncode, "output": tail}
                reports.append("`%s` exited with %d:\n%s" % (cmd, r.returncode, tail))
            elif show_output:
                print("$ " + cmd)
                if tail:
                    print(tail)
        if found:
            if failure is not None and not failure:
                failure.update(found)
            if failures is None:
                return False, reports[0]
            failures.append(found)
    if reports:
        return False, "\n".join(reports)
    return True, "passed: " + " && ".join(commands)


def evidence_snapshot(p, slug, base, stage="plan"):
    files = changed_files(p, base)
    return {"feature": slug, "inputs": evidence_key(p, slug, stage), "base": base,
            "source": hash_files(p, files, ("code", "protected")),
            "tests": hash_files(p, files, ("test",))}


def regression_current(p, slug, locked=False):
    """The reproduction belongs to the approved intent and to these tests. A plan approved again
    keeps it: the original behavior cannot be reproduced once the fix exists."""
    proof = p.feature_value(slug, "regression")
    if not proof or proof["inputs"] != evidence_key(p, slug, "intent"):
        return False
    lock = read_json(os.path.join(p.state, "tests-locked"), None)
    if locked and lock != proof:
        return False
    return proof["tests"] == fingerprint(p, proof["base"], ("test",))


def reproduction_open(p, slug):
    """The reproduced failure is not fixed yet: tests and production code match the red run."""
    if not needs_reproduction(p, slug):
        return False
    red = p.feature_value(slug, "red")
    return bool(red) and all(red.get(key) == value for key, value in
                             evidence_snapshot(p, slug, red["base"], "intent").items())


def warn_off_branch(p, slug):
    warning = off_branch_warning(p, slug)
    if warning:
        print(warning)


def collect_evidence(p, sid, expected=None):
    """Capture pre-change inputs or a new, expected failing assertion. Never cache it as a pass."""
    slug = p.active(sid)
    if not slug or p.current_stage(slug)[0] != "build":
        raise ValueError("An approved plan is required.")
    warn_off_branch(p, slug)
    if not checks_for(p, slug):
        if expected is not None:
            raise ValueError("No verify commands are configured. A reproduction needs a command to run.")
        print("No verify commands are configured. There is no command evidence to collect.")
        return 0
    baseline = p.feature_value(slug, "baseline")
    if baseline and baseline["inputs"] != evidence_key(p, slug):
        baseline = None
    if expected is not None and (not baseline or not quality.is_fix(p, slug)):
        raise ValueError("Run baseline for the approved bugfix or incident first.")
    base = baseline["base"] if baseline else base_commit(p)
    # A baseline belongs to the approved plan. A reproduction belongs to the approved intent.
    stage = "plan" if expected is None else "intent"
    before = evidence_snapshot(p, slug, base, stage)
    if before["tests"] is None:
        raise ValueError("Evidence requires a Git working tree.")
    if expected is None and baseline:
        print("Baseline already recorded for this plan.")
        return 0 if baseline["ok"] else 1
    if baseline and before["source"] != baseline["source"]:
        raise ValueError("Production code changed since baseline. Reproduce against the original behavior.")
    if expected is not None and before["tests"] == baseline["tests"]:
        raise ValueError("Add or update a regression test after baseline.")
    failures = []
    ok, report = run_verify(p, show_output=True, slug=slug, failures=failures)
    print(report)
    with p.transaction():
        if (p.active(sid) != slug or before != evidence_snapshot(p, slug, base, stage)
                or load_config(p.root) != p.cfg):
            raise ValueError("Inputs changed during evidence collection. Retry.")
        if expected is None:
            known = {str(found["index"]): quality.failure_record(found) for found in failures}
            p.set_feature_value(slug, "baseline", dict(before, at=now(), ok=ok, failures=known))
            p.audit("baseline", feature=slug, ok=ok)
            print("Baseline recorded." if ok else "Baseline recorded with pre-existing failures.")
            return 0 if ok else 1
        known = baseline.get("failures") or {}
        new = [found for found in failures
               if quality.new_failure(found, expected, known.get(str(found["index"])))]
        if not new:
            raise ValueError("Expected assertion not observed as a new failure of a configured check.")
        p.set_feature_value(slug, "red", dict(before, command=new[0]["index"], at=now()))
        p.audit("reproduced", feature=slug, check=new[0]["index"])
        print("Observed the expected failure. Inspect it, then run sdlc lock-tests.")
        return 0


def lock_tests(p, sid):
    with p.transaction():
        slug = p.active(sid)
        path = os.path.join(p.state, "tests-locked")
        proven = needs_reproduction(p, slug)
        if p.tests_locked() and proven:
            if not regression_current(p, slug, locked=True):
                raise ValueError("A different test lock is active. Ask the user to unlock tests.")
            write_json(path, p.feature_value(slug, "regression"))
            print("Test files already locked.")
            return 0
        existing = read_json(path, {})
        if isinstance(existing, dict) and existing.get("inputs"):
            raise ValueError("A regression lock is active. Ask the user to unlock tests.")
        if proven:
            red = p.feature_value(slug, "red")
            if not red or p.current_stage(slug)[0] != "build":
                raise ValueError("Missing or stale reproduction. Run sdlc reproduce before locking.")
            current = evidence_snapshot(p, slug, red["base"], "intent")
            prior = p.feature_value(slug, "regression")
            # A user may unlock to inspect tests and then relock the same contract after a fix.
            if prior and prior.get("at") == red["at"] and regression_current(p, slug):
                current["source"] = red["source"]
            if any(red[k] != v for k, v in current.items()):
                raise ValueError("Tests or inputs changed. Reproduce the failure again before locking.")
            proof = dict(red, locked_at=now())
            p.set_feature_value(slug, "regression", proof)
        else:
            proof = {"feature": slug, "locked_at": now()}
        write_json(path, proof)
        p.audit("lock-tests", feature=slug)
    print("Test files locked. Only the user can unlock them with sdlc unlock tests.")
    return 0


# ------------------------------------------------------------------------- hooks


def remember_pending(p, sid):
    """Pin the pending version seen by this chat. Caller holds the state lock."""
    if not sid:
        return
    slug = p.active(sid)
    sess = p.session(sid)
    before = dict(sess)
    if slug:
        sess["active"] = slug
        stage, state = p.current_stage(slug)
        if state in ("draft", "stale"):
            sess["shown"] = {"feature": slug, "stage": stage,
                             "sha256": sha256_file(os.path.join(p.fdir(slug), stage + ".md"))}
        else:
            sess.pop("shown", None)
    if sess != before:
        p.save_session(sid, sess)


def prompt_result(p, sid, line, codex_ui=None):
    """Resolve and apply a guarded action under the same lock as typed commands."""
    with p.transaction():
        sess = p.session(sid)
        if "baseline_base" not in sess:
            base = base_commit(p)
            sess.update(baseline_base=base, baseline_fp=fingerprint(p, base))
            p.save_session(sid, sess)
        line, message = codex_ui.resolve_action(p, sid, line) if codex_ui else (line, None)
        status = bool(re.fullmatch(r"sdlc\s+status", line, re.I))
        response = handle_user_command(p, sid, line, codex=bool(codex_ui)) if line and not status else None
        remember_pending(p, sid)
        parts = [part for part in (response, message) if part]
        preview = codex_ui.preview_context(p, sid) if codex_ui else None
        parts.append(p.status(sid, verbose=bool(parts) or status, codex=bool(codex_ui), preview=preview))
        return status, "\n".join(parts)


def hook_prompt(data, p):
    status, context = prompt_result(p, data.get("session_id"), user_line(data.get("prompt")))
    if status:
        emit({"decision": "block", "reason": context})
    emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}})


def hook_pre_edit(data, p):
    ti = data.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path")
    if not path:
        sys.exit(0)
    rel = p.rel(path, data.get("cwd"))
    if rel is None:
        sys.exit(0)
    sid = data.get("session_id")
    decision, reason = check_target(p, rel, sid)
    if decision == "allow":
        m = re.match(r"^%s/([a-z0-9][a-z0-9-]*)/intent\.md$" % re.escape(p.art_rel), rel)
        if m:
            active = p.active(sid)
            if not active:
                with p.transaction():
                    p.set_active(m.group(1), sid)
                pre_context("[SDLC] `%s` is now the active feature." % m.group(1))
            elif active != m.group(1):
                pre_context("[SDLC] Active feature is still `%s`. To switch, the user types "
                            "`sdlc feature %s`." % (active, m.group(1)))
        note = off_plan_note(p, rel, sid)
        if note:
            pre_context(note)
        sys.exit(0)
    p.audit("gate-" + decision, tool=data.get("tool_name"), path=rel, reason=reason)
    pre_decision(decision, reason)


PLAN_FILES = re.compile(r"^##\s+Files affected[ \t]*$(.*?)(?=^##\s|\Z)", re.M | re.S)
PATH_WORD = re.compile(r"^[\w.\-/*?]+$")
LIST_ITEM = re.compile(r"^(?:[-*+]|\d+\.)\s+")


def planned_files(p, slug):
    """Paths, directories and globs under *Files affected* in plan.md, or None when it names none."""
    try:
        with open(os.path.join(p.fdir(slug), "plan.md"), encoding="utf-8") as f:
            section = PLAN_FILES.search(f.read())
    except OSError:
        return None
    entries = []
    for line in (section.group(1) if section else "").splitlines():
        line = line.strip()
        if line.startswith("|"):
            cell = line.strip("|").split("|")[0].strip()  # the table's first column
        elif LIST_ITEM.match(line):
            cell = LIST_ITEM.sub("", line)
        else:
            continue
        for word in re.findall(r"`([^`]+)`", cell) or re.split(r"[\s,]+", cell):
            word = word.strip("()[]:;'\"")
            word = word[2:] if word.startswith("./") else word
            if PATH_WORD.match(word) and ("/" in word or "." in word):
                entries.append(word)
    return entries or None


def in_plan(rel, entries):
    for entry in entries:
        if "*" in entry or "?" in entry:
            if glob_to_regex(entry).match(rel):
                return True
        elif rel == entry.rstrip("/") or rel.startswith(entry.rstrip("/") + "/"):
            return True
    return False


def off_plan_note(p, rel, sid):
    """A note, once per file and session, when the build edits a code or test file that the
    approved plan does not list. It informs; it does not block."""
    if p.classify(rel) not in ("code", "test"):
        return None
    sess = p.session(sid)
    slug = p.active(sid)
    if sess.get("fasttrack") or not slug or p.current_stage(slug)[0] != "build":
        return None
    entries = planned_files(p, slug)
    if not entries or in_plan(rel, entries) or rel in sess.get("off_plan", []):
        return None
    with p.transaction():
        sess = p.session(sid)
        if rel in sess.get("off_plan", []):
            return None
        sess["off_plan"] = sess.get("off_plan", []) + [rel]
        p.save_session(sid, sess)
    p.audit("off-plan", feature=slug, path=rel)
    return ("[SDLC] %s is not in *Files affected* of the approved plan.md of `%s`. The edit goes "
            "ahead, but the diff and the plan now differ. If the file belongs to the change, add it "
            "to plan.md and ask the user to re-approve (`sdlc approve plan`); otherwise undo the edit."
            % (rel, slug))


def hook_pre_bash(data, p):
    cmd = (data.get("tool_input") or {}).get("command") or ""
    sid = data.get("session_id")
    if gated_pattern(cmd, [PR_CREATE.pattern]):
        pre_publish(data, p)
    if STATE_REF.search(cmd) and not reads_only(cmd):
        p.audit("gate-deny", tool="Bash", reason="sdlc state")
        pre_decision("deny", "SDLC state (.sdlc/, approvals.json) is managed by hooks: shell commands "
                             "may only read it (cat, grep, jq, sed -n, git log/show) and must not run "
                             "the hook scripts. Use the `sdlc` CLI or ask the user.")
    if NESTED_USER_CMD.search(cmd) and gated_pattern(cmd, AGENT_CLI):
        p.audit("gate-deny", tool="Bash", reason="nested user command")
        pre_decision("deny", "User-only `sdlc` commands count only when the user types them in this "
                             "chat; sending one through another agent session is blocked. Ask the user.")
    cwd = data.get("cwd") or p.root
    pattern = gated_pattern(cmd, p.cfg["gated_commands"])
    if pattern and re.search(pattern, "git push"):
        # A push that only updates unprotected branches ships nothing: the PR and branch
        # protection guard what reaches the protected ones. The other patterns still apply.
        branches = push_branches(cmd, cwd)
        if branches and not any(matches(b, p.cfg["protected_branches"]) for b in branches):
            pattern = gated_pattern(cmd, [g for g in p.cfg["gated_commands"] if not re.search(g, "git push")])
    if pattern:
        decision = "deny" if p.cfg["gated_command_decision"] == "deny" else "ask"
        p.audit("gate-" + decision, tool="Bash", reason=pattern)
        pre_decision(decision, "SDLC deploy gate: `%s` needs explicit user approval. Make sure "
                               "verification passed and the PR review (skill ai-sdlc:review) is done." % cmd[:120])
    scratch = data.get("scratchpad_dir")
    for target in bash_write_targets(cmd, cwd):
        if target == "?":
            reason = code_gate(p, sid)
            if reason:
                pre_decision("deny", "A shell write whose target the hook cannot read (a patch, an "
                                     "in-place edit with no file) is blocked. " + reason)
            continue
        if scratch and os.path.abspath(os.path.join(cwd, target)).startswith(os.path.abspath(scratch)):
            continue
        rel = p.rel(target, cwd)
        if rel is None:
            continue
        decision, reason = check_target(p, rel, sid, via_bash=True)
        if decision == "allow":
            continue
        if decision == "ask":
            pre_decision("ask", reason)
        p.audit("gate-deny", tool="Bash", path=rel, reason=reason)
        pre_decision("deny", reason + " Prefer the Edit/Write tools for file changes.")
    sys.exit(0)


def hook_post_edit(data, p):
    ti = data.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path")
    rel = p.rel(path, data.get("cwd")) if path else None
    if rel and p.classify(rel) in ("code", "test", "protected"):
        p.mark_dirty(data.get("session_id"))


# Each independent reviewer keeps its own verdict under this key of the feature state.
REVIEWERS = (("review", re.compile(r"(?:^|:)sdlc-reviewer$")),
             ("test_review", re.compile(r"(?:^|:)sdlc-test-reviewer$")),
             ("security", re.compile(r"(?:^|:)sdlc-security-reviewer$")))
VERDICT = re.compile(r"READY FOR HUMAN REVIEW|CHANGES REQUIRED")
# Only the exact line above is recorded. Any other spelling still shows that the report states
# a verdict, possibly the negative one, so it must not leave an earlier approval in place.
VERDICT_SAID = re.compile(r"ready\s+for\s+human\s+review|changes\s+required", re.I)
# A line that is only a verdict, in any case, Markdown or punctuation, with or without a short
# label. Before the final verdict such a line can say the opposite, so the report is unclear.
VERDICT_LINE = re.compile(r"[\W_]*(?:[a-z][a-z ]{0,30}:)?[\W_]*(?:%s)[\W_]*" % VERDICT_SAID.pattern, re.I)
VERDICT_RULE = ("SDLC did not record this review. Repeat the report and end it with exactly one verdict "
                "line and nothing after it: `READY FOR HUMAN REVIEW` or `CHANGES REQUIRED`, without "
                "formatting, a label or punctuation. No other line may consist of a verdict, in any "
                "formatting.")
STALE_REVIEW = ("SDLC did not record this review: the code or the documents changed while the reviewer "
                "ran. Run the review again.")
# A start snapshot outlives its report, so the same report delivered again is judged the same way.
REVIEWER_KEEP = 7 * 24 * 3600
# The design reviewer's verdict belongs to the spec or plan it read, not to the code.
DESIGN_REVIEWER = re.compile(r"(?:^|:)sdlc-design-reviewer$")
# The line that names the artifact a design report read, whatever Markdown surrounds it.
ARTIFACT_LINE = re.compile(r"[\s>*_`#-]*Artifact[\s*_`]*:[\s*_`]*(.*)", re.I)
DESIGN_PATH = re.compile(r"(?:^|/)(intent|spec|plan)\.md$")
PR_CREATE = re.compile(r"\b(?:gh\s+pr|glab\s+mr)\s+create\b")
# A tool that opens a pull or merge request. Tools that review, comment on or discuss one are not.
PR_TOOL = re.compile(r"^mcp__.*(?:create|save|open)_?(?:pull|merge)_?request"
                     r"(?!_?(?:review|comment|note|discussion|thread|reaction))", re.I)
# `save_*` tools create or update. An update names the existing request.
PR_SAVE = re.compile(r"save_?(?:pull|merge)_?request", re.I)
PR_EXISTING = ("iid", "merge_request_iid", "mr_iid", "pull_number", "pullNumber", "number")
PR_URL = re.compile(r"https?://[^\s\"'<>()\[\]\\]+/(?:pull|merge_requests)/\d+")


def review_inputs(p, slug, stage="build"):
    """Include the requirements and policy the independent reader evaluated."""
    approvals = p.approvals(slug)
    files = [os.path.join(p.root, name) for name in
             ("REVIEW.md", "AGENTS.md", "AGENTS.override.md", "CLAUDE.md", CONFIG_NAME)]
    inputs = []
    for name in STAGES:
        approval = approvals.get(name, {})
        inputs.append((name, approval.get("sha256"), approval.get("skipped"), approval.get("reason")))
        if not approval.get("skipped"):
            files.append(os.path.join(p.fdir(slug), name + ".md"))
        if name == stage:
            break
    return digest_json([slug, stage, inputs, [sha256_file(f) if os.path.isfile(f) else None for f in files]])


def reviewer_path(p, sid, agent_id):
    return os.path.join(p.state, "reviewers", digest_json([sid, agent_id]) + ".json")


def save_reviewer(p, sid, agent_id, saved):
    """Keep a reviewer's start snapshot, and drop the ones no report can still refer to."""
    path = reviewer_path(p, sid, agent_id)
    folder = os.path.dirname(path)
    limit = datetime.datetime.now().timestamp() - REVIEWER_KEEP
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        old = os.path.join(folder, name)
        try:
            if os.path.getmtime(old) < limit:
                os.remove(old)
        except OSError:
            pass
    write_json(path, saved)


def reviewer_snapshot(p, slug, base):
    """What a reviewer can read when it starts: the change in build, or the design artifact
    that waits for approval. None when the feature has nothing to review."""
    stage, state = p.current_stage(slug)
    if stage != "build" and (stage not in DESIGN_STAGES or state not in ("stale", "draft")):
        return None
    saved = {"slug": slug, "stage": stage, "inputs": review_inputs(p, slug, stage)}
    if stage == "build":
        saved.update(base=base, change=fingerprint(p, base))
        target = design_target(p, slug)
        if target:
            # An approved plan that waits to adopt the current checks can still get its review.
            saved["design"] = {"slug": slug, "stage": target, "inputs": review_inputs(p, slug, target),
                               "sha256": sha256_file(os.path.join(p.fdir(slug), target + ".md"))}
    else:
        saved["sha256"] = sha256_file(os.path.join(p.fdir(slug), stage + ".md"))
    return saved


def reviewer_view(p, slug, saved, design):
    """The part of a start snapshot a report is recorded with, or None when the state has
    changed since the reviewer started. A report on an earlier state neither approves this
    one nor voids a newer verdict, whatever it says."""
    stage = design_target(p, slug) if design else p.current_stage(slug)[0]
    view = saved.get("design", saved) if design else {k: v for k, v in saved.items() if k != "design"}
    if (not stage or (not design and stage != "build") or view.get("slug") != slug
            or view.get("stage") != stage or view.get("inputs") != review_inputs(p, slug, stage)
            or (not design and view.get("change") != fingerprint(p, view.get("base")))):
        return None
    return view


def other_artifact(lines, stage, path=None):
    """Whether a design report is about another artifact than the one that waits for approval:
    each `Artifact:` line names a design artifact and none names this one. The Markdown and
    spaces around a path do not count. A line that cannot be read keeps the report on this
    artifact, so a negative report in a wrong format still voids the earlier verdict."""
    named = [name.strip(" \t`*\"'<>") for name in
             (m.group(1) for m in map(ARTIFACT_LINE.fullmatch, lines) if m)]
    named = [(name[2:] if name.startswith("./") else name) for name in named]
    known = [DESIGN_PATH.search(name) for name in named]
    this = [name == path if path else bool(m) and m.group(1) == stage for name, m in zip(named, known)]
    return bool(named) and all(known) and not any(this)


def reject_review(p, slug, agent, lines, reason):
    """A report that cannot be recorded may be the newer `CHANGES REQUIRED`. Void the verdict
    it would have replaced, so an earlier `READY` never outlives a review that ran after it."""
    if DESIGN_REVIEWER.search(agent):
        kinds = [] if other_artifact(lines, design_target(p, slug)) else ["design"]
    else:
        kinds = [kind for kind, pattern in REVIEWERS if pattern.search(agent)]
        if kinds == ["test_review"]:
            phase = {"SDLC TEST DESIGN: " + slug: ["test_design"], "SDLC TEST REVIEW: " + slug: ["test_review"]}
            kinds = phase.get(lines[0], ["test_design", "test_review"])
    for kind in kinds:
        if p.feature_value(slug, kind):
            p.set_feature_value(slug, kind, {})
    p.audit("review-rejected", feature=slug, kind=agent, reason=reason)


def keep_verdict(p, slug, key, record, **event):
    """Record a verdict once. In auto mode the handback and the stop deliver the same report."""
    earlier = dict(p.feature_value(slug, key) or {})
    earlier.pop("at", None)
    if earlier != record:
        p.set_feature_value(slug, key, dict(record, at=now()))
        p.audit("review", feature=slug, **event)


def record_review(p, data, text, saved=None):
    """Keep a reviewer's verdict with the change it read, for the SDLC bar.

    Returns what the reviewer must correct when its report states a verdict in a form that
    cannot be recorded, otherwise None."""
    slug = p.active(data.get("session_id"))
    agent = data.get("agent_type") or ""
    lines = (text or "").rstrip("\r\n").splitlines()
    if not slug or not lines or (saved and saved["slug"] != slug):
        return None
    kind = next((kind for kind, pattern in REVIEWERS if pattern.search(agent)), None)
    design = DESIGN_REVIEWER.search(agent)
    if not VERDICT.fullmatch(lines[-1]) or any(VERDICT_LINE.fullmatch(line) for line in lines[:-1]):
        if (kind or design) and VERDICT_SAID.search(text):
            reject_review(p, slug, agent, lines, "verdict format")
            return VERDICT_RULE
        return None
    verdict = "changes" if lines[-1] == "CHANGES REQUIRED" else "ready"
    if design:
        record_design_review(p, slug, verdict, text, data.get("session_id"), saved)
        return None
    if not kind:
        return None
    if kind == "test_review":
        if p.current_stage(slug)[0] != "build":
            return None
        if lines[0] == "SDLC TEST DESIGN: " + slug:
            kind = "test_design"
        elif lines[0] != "SDLC TEST REVIEW: " + slug:
            reject_review(p, slug, agent, lines, "marker")
            return ("SDLC did not record this review. Start the report with `SDLC TEST DESIGN: %s` or "
                    "`SDLC TEST REVIEW: %s` alone on its first line, then repeat the report." % (slug, slug))
    if saved is None:
        base = base_commit(p)
        saved = {"base": base, "inputs": review_inputs(p, slug), "change": fingerprint(p, base)}
    keep_verdict(p, slug, kind, dict(saved, verdict=verdict), kind=kind, verdict=verdict,
                 session=data.get("session_id"))


def record_design_review(p, slug, verdict, text, sid, saved=None):
    """Keep a design verdict with the hash of the artifact it read. Only the artifact that waits
    for approval counts, and not when the reviewer's `Artifact:` lines name only another one."""
    stage = design_target(p, slug)
    if not stage or other_artifact(text.splitlines(), stage):
        return
    if saved is None:
        saved = {"stage": stage, "sha256": sha256_file(os.path.join(p.fdir(slug), stage + ".md")),
                 "inputs": review_inputs(p, slug, stage)}
    keep_verdict(p, slug, "design", dict(saved, verdict=verdict), kind="design", stage=stage, verdict=verdict,
                 session=sid)


def record_pr(p, data):
    """Keep the URL of a PR (or MR) the agent opened for the active feature."""
    slug = p.active(data.get("session_id"))
    tool = data.get("tool_name") or ""
    command = (data.get("tool_input") or {}).get("command") or ""
    opened = opens_request(tool, data.get("tool_input")) or (tool == "Bash" and PR_CREATE.search(command))
    if not slug or not opened:
        return
    m = PR_URL.search(json.dumps(data.get("tool_response"), ensure_ascii=False))
    if not m:
        return
    p.set_feature_value(slug, "pr", {"url": m.group(0), "at": now()})
    p.audit("pr", feature=slug, url=m.group(0))


def plan_mode_context(p, sid):
    """What a plan accepted in plan mode means for the SDLC stage, or None."""
    if p.session(sid).get("fasttrack"):
        return None
    slug = p.active(sid)
    if not slug:
        return "[SDLC] Accepting a plan in plan mode does not open the code gate. " + TRIVIAL_RULE
    stage, _ = p.current_stage(slug)
    if stage == "plan":
        return ("[SDLC] The user accepted this plan in plan mode. That is not the SDLC plan approval: "
                "the code gate stays closed. Write the plan to %s in the sections of the plan "
                "template (skill ai-sdlc:plan), then ask the user to review it and type `sdlc approve "
                "plan`. Do not edit code before that." % p.rel(os.path.join(p.fdir(slug), "plan.md")))
    if stage == "build":
        return ("[SDLC] plan.md of `%s` is already approved. If the plan you presented changes its "
                "files, steps or approach, update plan.md and ask the user to re-approve it before "
                "you edit code." % slug)
    return ("[SDLC] Feature `%s` is at stage %s: the code gate stays closed until intent, spec and "
            "plan are approved. Continue with skill %s." % (slug, STAGE_LABEL[stage], STAGE_SKILL[stage]))


def hook_post_tool(data, p):
    tool = data.get("tool_name") or ""
    if tool == "SubagentHandback":  # auto mode: the subagent's report arrives here
        stale, problem = reviewer_report(p, data, (data.get("tool_input") or {}).get("message"))
        if stale:
            emit({"systemMessage": STALE_REVIEW})
        elif problem:
            # The reviewer still runs: it can hand the corrected report back.
            emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": problem}})
    elif tool == "ExitPlanMode":
        context = plan_mode_context(p, data.get("session_id"))
        if context:
            emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}})
    else:
        record_pr(p, data)


def hook_subagent_start(data, p):
    """Keep what a reviewer can read when it starts. Its report counts for that state only."""
    sid, agent_id, agent = data.get("session_id"), data.get("agent_id"), data.get("agent_type") or ""
    if sid and agent_id and (DESIGN_REVIEWER.search(agent) or any(r.search(agent) for _, r in REVIEWERS)):
        slug = p.active(sid)
        # With nothing to review the mark alone stays, so a late report is not taken for current.
        saved = (slug and reviewer_snapshot(p, slug, base_commit(p))) or {"slug": slug, "stage": None}
        save_reviewer(p, sid, agent_id, saved)
    sys.exit(0)


def reviewer_report(p, data, text):
    """Take a reviewer's report from the event that delivers it: `SubagentStop`, or the
    `SubagentHandback` call of auto mode. Both judge it against the state its reviewer started
    from. Returns (stale, problem): the report is on an earlier state, or it states a verdict
    in a form the reviewer must correct."""
    sid, agent = data.get("session_id"), data.get("agent_type") or ""
    if not VERDICT_SAID.search(text or ""):
        return False, None  # a closing note after the handback, or no report at all
    # Without a recorded start (an earlier client, or a hook not yet trusted) the report is
    # taken as a review of the state at its end, as before the start hook existed.
    saved = read_json(reviewer_path(p, sid, data["agent_id"]), None) if sid and data.get("agent_id") else None
    view = None
    if saved:
        slug = p.active(sid)
        view = reviewer_view(p, slug, saved, bool(DESIGN_REVIEWER.search(agent))) if slug else None
        if not view:
            # The snapshot stays. The same report delivered again is still on the earlier state.
            p.audit("review-stale", feature=slug, session=sid, kind=agent)
            return True, None
    return False, record_review(p, data, text, view)


def hook_subagent_stop(data, p):
    stale, problem = reviewer_report(p, data, data.get("last_assistant_message"))
    if stale:
        emit({"systemMessage": STALE_REVIEW})
    # Publication depends on the verdict. Let the reviewer correct its report once.
    elif problem and not data.get("stop_hook_active"):
        emit({"decision": "block", "reason": problem})
    sys.exit(0)


def record_step(p, sid, number, mode):
    """Run configured checks only. Plan text is never a shell command."""
    slug = p.active(sid)
    if not slug or p.current_stage(slug)[0] != "build":
        raise ValueError("An approved plan is required.")
    inputs = evidence_key(p, slug)
    steps = dict(quality.steps(quality.document(p, slug, "plan")))
    if number not in steps or mode not in ("verified", "reproduced", "locked"):
        raise ValueError("Expected sdlc step N [--reproduced|--locked] for an approved step.")
    warn_off_branch(p, slug)
    if not checks_for(p, slug):
        if mode != "verified":
            raise ValueError("No verify commands are configured. A reproduction needs a command to run.")
        mode = "unverified"  # Nothing can run. The log must not claim a pass.
    else:
        if (p.feature_value(slug, "baseline") or {}).get("inputs") != inputs:
            raise ValueError("Record a baseline for this approved plan before recording steps.")
        # A plan marks its pre-fix steps. Only such a step takes the flag, and it takes no other.
        planned = quality.step_mode(steps[number])
        if mode != planned:
            raise ValueError(
                "Step %s is not a reproduction or lock step in the approved plan. Use --reproduced "
                "only for `verify: reproduce` and --locked only for `verify: lock-tests`." % number
                if planned == "verified" else
                "The approved plan marks step %s as a pre-fix step. Record it with --%s." % (number, planned))
    if mode == "verified":
        ok, report = verify(p, sid)
        print(report)
        if not ok:
            return 1
    with p.transaction():
        if (slug != p.active(sid) or inputs != evidence_key(p, slug)
                or (mode == "verified" and not verification_current(p, p.session(sid), Snapshot(p), slug))):
            raise ValueError("Step inputs changed. Verify again.")
        if mode in ("reproduced", "locked"):
            # Valid before the fix, against the red run, and after it while the proven tests
            # are unchanged. A plan approved again can therefore record these steps again.
            proven = regression_current(p, slug, locked=mode == "locked")
            if not needs_reproduction(p, slug) or not (
                    proven or (mode == "reproduced" and reproduction_open(p, slug))):
                raise ValueError("Missing or stale reproduction or test lock.")
        plan = p.approvals(slug)["plan"]["sha256"]
        log = os.path.join(p.fdir(slug), "progress.md")
        if p.rel(log) != "%s/%s/progress.md" % (p.art_rel, slug):
            raise ValueError("Unexpected progress path.")
        records = p.feature_value(slug, "steps") or {}
        if records.get("inputs") != inputs:
            records = {"inputs": inputs, "results": {}}
        records["results"][number] = {"at": now(), "mode": mode}
        with open(log, "a", encoding="utf-8") as file:
            file.write("\n<!-- sdlc-plan: %s -->\n- [x] Step %s: %s\n" % (plan, number, mode))
        p.set_feature_value(slug, "steps", records)
        p.audit("step", feature=slug, step=number, result=mode)
        branch = remember_branch(p, slug)
    print("Step %s recorded (%s)." % (number, mode))
    if branch:
        print("`%s` now belongs to branch `%s`." % (slug, branch))
    return 0


def readiness(p, sid, state=None, ci_slug=None, ci_base=None, snapshot=None):
    """The one decision about publication, for the hooks, the CLI, the interfaces and CI.

    `status` says how it was reached. `blocked`: a required condition is unmet. `ready`: every
    check passed. `unverified`: passed, with no commands configured to supply evidence.
    `legacy`: passed under the rules of the plan's earlier approval. `not_applicable`: this
    session has no planned feature to check. `ready` is false only for `blocked`.
    CI checks the committed contract. Publication also requires local evidence."""
    slug = ci_slug or p.active(sid)
    result = {"ready": False, "status": "blocked", "feature": slug, "checks": {}, "issues": [], "notes": []}

    def check(key, passed, reason):
        result["checks"][key] = bool(passed)
        if not passed:
            result["issues"].append(reason)

    if not ci_slug:
        opened = [name for name in p.features() if not p.is_done(name)]
        skip = None
        if p.session(sid).get("fasttrack") and (not slug or p.current_stage(slug)[0] != "build"):
            skip = "Fast-track is on and no planned feature is in build."
        elif not slug and not opened:
            skip = "No feature is open, so there is no plan to check."
        if skip:
            result.update(ready=True, status="not_applicable")
            result["notes"].append(skip)
            return result
        if not slug:
            # Open features and none selected: the change may belong to any of them.
            check("feature", False, "No active feature in this session (%s open). Ask the user to type "
                  "`sdlc feature <slug>`, or `sdlc trivial` for a change outside them." % ", ".join(opened))
            return result
    check("approvals", slug and p.current_stage(slug)[0] == "build", "Missing or stale approvals")
    if not result["checks"]["approvals"]:
        return result
    contract = current_contract(p, slug)
    evidence = evidence_required(p, slug)
    if not contract:
        result["notes"].append("The plan was approved before 0.17.2, so the earlier publication checks "
                               "apply. Type `sdlc approve plan` to adopt the current checks.")
    elif not evidence:
        result["notes"].append("No verify commands are configured, so command evidence is not checked.")
    plan = quality.document(p, slug, "plan")
    inputs = evidence_key(p, slug)
    numbers = [n for n, _ in quality.steps(plan)]
    progress = plan_progress(p, slug)
    result["progress"] = progress
    baseline = p.feature_value(slug, "baseline") or {}
    snapshot = snapshot or Snapshot(p)
    risk = risk_level(p, slug)
    result["risk"] = risk
    if evidence:
        records = p.feature_value(slug, "steps") or {}
        steps = records.get("results", {}) if records.get("inputs") == inputs else {}
        missing = [] if ci_slug else ["step " + n for n in numbers if n not in steps]
        check("steps", not missing and progress["done"] == len(numbers),
              "Incomplete steps: " + (", ".join(missing) or "check progress.md"))
        passed = quality.progress(p, slug, strict=True, passing_only=True)["done"]
        check("passing_step", passed and (ci_slug or any(s.get("mode") == "verified" for s in steps.values())),
              "At least one implementation step must pass the configured checks")
    elif contract or ci_slug:
        # Recording a step needs no commands, so a finished plan is required without them too.
        # CI has no earlier rules to fall back on and requires it under any contract.
        check("steps", numbers and progress["done"] == len(numbers), "Incomplete steps: check progress.md")
    if contract:
        criteria, gaps = quality.coverage(p, slug, plan)
        check("coverage", criteria and not gaps, "Missing test mapping: " + (", ".join(gaps) or "no AC IDs"))
        result.update(criteria=len(criteria), missing_criteria=gaps)
    if contract or ci_slug:
        check("plan", numbers and len(set(numbers)) == len(numbers), "Expected distinct numbered plan steps")
        entries = planned_files(p, slug)
        files = snapshot.files(ci_base or baseline.get("base") or snapshot.base())
        outside = [path for path in files or [] if not in_plan(path, entries or [])]
        check("scope", files is not None and entries and not outside,
              "Outside plan: " + ", ".join(outside) if outside else "Missing Files affected or Git history")
        result["outside_plan"] = outside
        if contract and (risk == "high" or any(matches(path, p.cfg["high_risk_paths"]) for path in files or [])):
            check("risk", risk == "high" and p.stage_state(slug, "spec") == "approved",
                  "High-risk changes need a spec and a high-risk plan")
            for name in ("Integration", "Rollback"):
                check(name.lower(), re.search(r"^" + name + r":[ \t]+\S.+", re.sub(r"<!--.*?-->", "", plan, flags=re.S), re.M),
                      "Describe the " + name.lower() + " check in the plan")
    if not ci_slug:
        state = state or p.state_dict(sid, snapshot, include_readiness=False)
        check("active", not state["fasttrack"], "End fast-track before publishing a planned change")
        if evidence:
            check("baseline", baseline.get("inputs") == inputs, "Run baseline for the approved plan")
        if checks_for(p, slug):
            check("verification", state["verify"]["current"], "Run verification for this revision")
        if needs_reproduction(p, slug):
            check("regression", regression_current(p, slug), "Missing or stale regression evidence")
        required_reviews = ["review", "security"]
        if state["test_review_required"]:
            required_reviews.extend(["test_design", "test_review"])
        for kind in required_reviews:
            review = state[kind] or {}
            check(kind, review.get("current") and review.get("verdict") == "ready",
                  "Missing current ready " + kind + " verdict")
        rc, branch = git(p.root, "symbolic-ref", "--short", "-q", "HEAD")
        check("branch", not rc and not matches(os.fsdecode(branch).strip(), p.cfg["protected_branches"]),
              "Use a feature branch")
        rc, status = git(p.root, "status", "--porcelain", "--untracked-files=normal")
        check("clean", not rc and not status, "Commit intended changes and artifacts before publication")
        required = ["intent", "plan"] + ([] if p.stage_state(slug, "spec") == "skipped" else ["spec"])
        # `sdlc step` writes progress.md. A plan under the earlier checks may not have the file.
        names = [s + ".md" for s in required] + (["progress.md"] if contract else []) + ["approvals.json"]
        paths = ["%s/%s/%s" % (p.art_rel, slug, name) for name in names]
        check("artifacts", not git(p.root, "ls-files", "--error-unmatch", "--", *paths)[0],
              "Untracked SDLC artifacts")
    result["ready"] = not result["issues"]
    if result["ready"]:
        result["status"] = "legacy" if not contract else "ready" if evidence else "unverified"
    return result


def opens_request(tool, tool_input):
    """Whether a forge MCP call opens a new pull or merge request."""
    if not PR_TOOL.search(tool or ""):
        return False
    args = tool_input if isinstance(tool_input, dict) else {}
    return not (PR_SAVE.search(tool) and any(args.get(key) for key in PR_EXISTING))


def pre_publish(data, p):
    """Ask readiness before a pull or merge request is opened. It alone decides."""
    tool = data.get("tool_name") or ""
    if tool.startswith("mcp__") and not opens_request(tool, data.get("tool_input")):
        return
    report = readiness(p, data.get("session_id"))
    if not report["ready"]:
        p.audit("gate-deny", tool=data.get("tool_name"), feature=report["feature"], reason="readiness")
        pre_decision("deny", "SDLC not ready for publication. " + ". ".join(report["issues"]))


def verify_policy(cfg):
    return digest_json([cfg["verify"], cfg["high_risk_verify"], cfg["verify_timeout_sec"]])


def verification_current(p, sess, snapshot, slug=None):
    if not checks_for(p, slug):
        return False
    check = sess.get("verification")
    return bool(check and check["ok"] and check["policy"] == verify_policy(p.cfg)
                and check.get("feature") == slug
                and check.get("inputs") == (review_inputs(p, slug) if slug else None)
                and check["change"] is not None and snapshot.change(check["base"]) == check["change"])


def diagnosis_needed(sess, slug):
    record = sess.get("verification") or {}
    return (record.get("feature") == slug and not record.get("ok")
            and record.get("attempts", 0) >= MAX_STOP_RETRIES)


def verify(p, sid, automatic=False, force=False):
    """Share check results between the CLI and Stop. Never hold the state lock over a build."""
    if not checks_for(p, p.active(sid)):
        return (None, "") if automatic else (False, "No verification commands configured.")
    with p.transaction("verify-" + digest_json(sid)):
        snap = Snapshot(p)
        sess = p.session(sid)
        check = sess.get("verification")
        base = sess.get("baseline_base") or (check and check["base"]) or snap.base()
        change = snap.change(base)
        policy = verify_policy(p.cfg)
        slug = p.active(sid)
        inputs = review_inputs(p, slug) if slug else None
        if not force and verification_current(p, sess, snap, slug):
            return (None, "") if automatic else (True, "Already verified this version. Use --force to rerun.")
        if not force and reproduction_open(p, slug):
            # The red run is the expected state before the fix. It is neither a failed attempt
            # nor a reason to hold the turn: the agent may be waiting for the user.
            note = ("The reproduced failure is still open: production code is unchanged since "
                    "sdlc reproduce. Fix the code, then verify.")
            return (None, "SDLC: " + note) if automatic else (False, note + " Use --force to rerun the checks.")
        previous_failure = (check and not check["ok"]) or "last_fail_fp" in sess
        if automatic and change is None and check and check["ok"] and not sess.get("dirty"):
            return None, ""
        if automatic and not previous_failure and not check:
            unchanged = (change == sess.get("baseline_fp", "clean") if change is not None
                         else not sess.get("dirty"))
            if unchanged and not (sess.get("dirty") and "baseline_base" not in sess):
                return None, ""
        same = check and check["policy"] == policy and check.get("feature") == slug and check.get("inputs") == inputs
        if automatic and same and diagnosis_needed(sess, slug) and check["change"] == change:
            return None, ("SDLC: verification is still failing after %d attempts. "
                          "Do not treat this task as done. " % MAX_STOP_RETRIES + DIAGNOSIS)
        failure = {}
        ok, report = run_verify(p, show_output=not automatic, failure=failure, slug=slug)
        if (fingerprint(p, base) != change or verify_policy(load_config(p.root)) != policy
                or slug != p.active(sid) or (slug and inputs != review_inputs(p, slug))):
            ok, report = False, "Inputs changed while checks ran. Verify the updated files again."
            failure = {"code": "changed"}
        signature = None if ok else digest_json(quality.failure_key(failure))
        attempts = check["attempts"] if same and check.get("failure") == signature else 0
        record = {"base": base, "change": change, "policy": policy, "ok": ok, "at": now(),
                  "feature": slug, "inputs": inputs, "failure": signature, "attempts": 0 if ok else attempts + 1}
        with p.transaction():
            sess = p.session(sid)
            sess["verification"] = record
            if ok:
                sess["dirty"] = False
            for key in ("last_pass_fp", "last_fail_fp", "fail_count", "last_pass_base", "last_pass_change"):
                sess.pop(key, None)
            p.save_session(sid, sess)
            p.audit("verify-pass" if ok else "verify-fail", session=sid, feature=slug, risk=risk_level(p, slug),
                    attempts=record["attempts"])
        if not ok and record["attempts"] >= MAX_STOP_RETRIES:
            if automatic and attempts >= MAX_STOP_RETRIES:
                return None, "SDLC: verification is still failing. " + DIAGNOSIS
            report += "\n" + DIAGNOSIS
        return ok, report


def hook_stop(data, p):
    sid = data.get("session_id")
    with p.transaction():
        remember_pending(p, sid)
    ok, report = verify(p, sid, automatic=True)
    if report:
        report = "\n".join(filter(None, (report, off_branch_warning(p, p.active(sid)))))
    if ok is None:
        if report:
            emit({"systemMessage": report})
        sys.exit(0)
    if ok:
        emit({"systemMessage": "SDLC verify " + report})
    if diagnosis_needed(p.session(sid), p.active(sid)):
        emit({"decision": "block", "reason": "SDLC verification failed again. " + report})
    emit({"decision": "block",
          "reason": "SDLC Definition of Done not met. Verification failed: %s\n\nFix the cause "
                    "(not the tests), re-run the checks yourself, then finish." % report})


# --------------------------------------------------------------------------- CLI

TEMPLATE_INTENT = os.path.join(PLUGIN_ROOT, "skills", "intent", "template.md")
TEMPLATE_CONFIG = os.path.join(PLUGIN_ROOT, "skills", "init", "config-template.json")
TEMPLATE_REVIEW = os.path.join(PLUGIN_ROOT, "skills", "init", "review-template.md")
# The lists init copies from the template and adapts; `verify` is the repository's own.
TEMPLATE_LISTS = ("protected_paths", "ungated_paths", "test_paths", "gated_commands", "protected_branches",
                  "high_risk_paths")


def template_diff(p):
    """What the repository's sdlc.config.json and REVIEW.md lack next to the current init
    templates, one line per gap, for `/ai-sdlc:init update`. Read-only."""
    lines = []
    template = read_json(TEMPLATE_CONFIG, {})
    config = read_json(os.path.join(p.root, CONFIG_NAME), {})
    for key in TEMPLATE_LISTS:
        # A list in the config replaces the plugin's default; without one the default applies.
        if not isinstance(config.get(key), list):
            continue
        missing = [entry for entry in template.get(key, []) if entry not in config[key]]
        if missing:
            lines.append("%s: %s lacks %s" % (CONFIG_NAME, key, json.dumps(missing)))
    path = os.path.join(p.root, "REVIEW.md")
    if not os.path.isfile(path):
        return lines + ["REVIEW.md: missing"]
    with open(path, encoding="utf-8") as f:
        review = f.read()
    with open(TEMPLATE_REVIEW, encoding="utf-8") as f:
        sections = re.findall(r"^##\s+(.+?)\s*$", f.read(), re.M)
    have = {heading.lower() for heading in re.findall(r"^#{2,}\s+(.+?)\s*$", review, re.M)}
    missing = [section for section in sections if section.lower() not in have]
    if missing:
        lines.append("REVIEW.md: no section named %s" % json.dumps(missing))
    if "security" not in have and re.search(r"^\|\s*Security\s*\|", review, re.M | re.I):
        lines.append("REVIEW.md: Security is a row of the passes table; the security reviewer "
                     "reads a `## Security` section")
    return lines


def cli(argv):
    root = find_root(os.getcwd()) or find_root(os.environ.get("CLAUDE_PROJECT_DIR"))
    verb = argv[0] if argv else "status"
    if verb == "doctor":
        from sdlc_doctor import doctor
        return doctor(argv[1:], root, load_config)
    if verb == "panel":
        from codex_panel import panel
        return panel(argv[1:])
    if verb == "chat":
        import codex_ui
        return codex_ui.chat(Project(root) if root else None, argv[1:])
    sid = None
    if "--session" in argv:
        index = argv.index("--session")
        if (index + 1 == len(argv) or argv.count("--session") != 1 or
                not re.fullmatch(r"[a-zA-Z0-9_.][a-zA-Z0-9_.-]*", argv[index + 1])):
            print("Expected --session ID", file=sys.stderr)
            return 2
        sid = argv[index + 1]
        argv = argv[:index] + argv[index + 2:]
    if verb in ("state", "status", "features", "template-diff", "lock-tests") and argv[1:]:
        print("Unexpected arguments for sdlc " + verb, file=sys.stderr)
        return 2
    if verb == "state":
        print(json.dumps(Project(root).state_dict(sid) if root else {"enabled": False},
                         ensure_ascii=False))
        return 0
    if not root:
        print("SDLC is not enabled here (no %s). Only the user can enable it, by running "
              "the `ai-sdlc:init` skill." % CONFIG_NAME)
        return 1
    p = Project(root)

    if verb == "metrics":
        if len(argv) != 1 and (len(argv) != 3 or argv[1] != "--version"):
            raise ValueError("Usage: sdlc metrics [--version VERSION]")
        print(json.dumps(quality.metrics(p, argv[2] if len(argv) == 3 else None), indent=2))
        return 0
    if verb == "step":
        if len(argv) not in (2, 3) or (len(argv) == 3 and argv[2] not in ("--reproduced", "--locked")):
            raise ValueError("Usage: sdlc step N [--reproduced|--locked] [--session ID]")
        return record_step(p, sid, argv[1], argv[2][2:] if len(argv) == 3 else "verified")
    if verb == "readiness":
        import argparse
        parser = argparse.ArgumentParser(prog="sdlc readiness", allow_abbrev=False)
        parser.add_argument("--json", action="store_true")
        parser.add_argument("--ci", action="store_true")
        parser.add_argument("--feature")
        parser.add_argument("--base")
        args = parser.parse_args(argv[1:])
        if args.ci:
            if not SLUG.fullmatch(args.feature or "") or not args.base or args.base.startswith("-"):
                raise ValueError("CI requires --feature SLUG --base COMMIT")
            rc, base = git(p.root, "merge-base", "HEAD", args.base)
            if rc:
                raise ValueError("Cannot determine CI merge base.")
            args.base = base.decode().strip()
        elif args.feature or args.base:
            raise ValueError("--feature and --base are only for --ci")
        report = readiness(p, sid, ci_slug=args.feature, ci_base=args.base)
        if args.json:
            print(json.dumps(report))
        else:
            outcome = {"blocked": "failed", "ready": "passed", "unverified": "passed (unverified)",
                       "legacy": "passed (earlier checks)", "not_applicable": "not applicable"}
            print("CI contract" if args.ci else "PR readiness", outcome[report["status"]])
            if "progress" in report:
                print("Steps {done}/{total}".format(**report["progress"]))
            if "criteria" in report:
                print("Mapped criteria %d/%d" % (report["criteria"] - len(report["missing_criteria"]),
                                                 report["criteria"]))
            print("Passed checks", ", ".join(key for key, ok in report["checks"].items() if ok) or "none")
            for issue in report["issues"]:
                print("- " + issue)
            for note in report["notes"]:
                print("Note: " + note)
        return 0 if report["ready"] else 1
    if verb == "branch":
        if argv[1:]:
            raise ValueError("Usage: sdlc branch [--session ID]")
        slug = p.active(sid)
        if not slug:
            raise ValueError("No active feature.")
        remember_branch(p, slug, moved=True)
        known = (p.feature_value(slug, "branch") or {}).get("name")
        if not known or known != current_branch(p):
            print("Nothing changed. Check out the feature's own branch first: a detached HEAD, a "
                  "protected branch or the default branch cannot belong to one feature.")
            return 1
        print("`%s` belongs to branch `%s`." % (slug, known))
        return 0
    if verb in ("baseline", "reproduce", "lock-tests"):
        if verb == "reproduce":
            if len(argv) != 3 or argv[1] != "--expect" or not argv[2].strip():
                raise ValueError("Usage: sdlc reproduce --expect 'specific failure' [--session ID]")
            return collect_evidence(p, sid, argv[2])
        if argv[1:]:
            raise ValueError("Unexpected arguments for " + verb)
        return lock_tests(p, sid) if verb == "lock-tests" else collect_evidence(p, sid)
    if verb == "verify":
        if argv[1:] not in ([], ["--force"]):
            print("Usage: sdlc verify [--session ID] [--force]", file=sys.stderr)
            return 2
        sid = sid or os.environ.get("CODEX_THREAD_ID")
        ok, report = verify(p, sid, force="--force" in argv)
        print(report)
        warn_off_branch(p, p.active(sid))
        return 0 if ok else 1
    if verb == "status":
        print(p.status(sid, verbose=True))
        return 0
    if verb == "template-diff":
        gaps = template_diff(p)
        print("\n".join(gaps) if gaps else
              "%s and REVIEW.md have everything the init templates have." % CONFIG_NAME)
        return 0
    if verb == "features":
        active = p.active(sid)
        for f in p.features():
            stage, st = p.current_stage(f)
            print("%s %-30s stage=%s%s%s" % ("*" if f == active else " ", f, stage,
                                              " (%s)" % st if st else "", " done" if p.is_done(f) else ""))
        return 0
    if verb == "new":
        if (len(argv) not in (2, 3) or not SLUG.fullmatch(argv[1])
                or (len(argv) == 3 and argv[2] not in ("feature", "bugfix", "incident"))):
            print("Usage: sdlc new <slug> [feature|bugfix|incident]  (slug: lowercase, digits, dashes)")
            return 2
        slug, kind = argv[1], (argv[2] if len(argv) > 2 else "feature")
        dest = os.path.join(p.fdir(slug), "intent.md")
        os.makedirs(p.fdir(slug), exist_ok=True)
        with open(TEMPLATE_INTENT, encoding="utf-8") as f:
            text = f.read()
        text = (text.replace("{{feature}}", slug).replace("{{author}}", who())
                .replace("{{created}}", now()).replace("{{type}}", kind))
        with p.transaction():
            active = p.session(sid).get("active") if sid else p.active()
            if active and p.is_done(active):
                active = None
            if os.path.exists(dest):
                print("%s already exists." % p.rel(dest))
                return 1
            with open(dest, "x", encoding="utf-8") as f:
                f.write(text)
            if not active or active == slug:
                p.set_active(slug, sid)
                note = "Active feature: %s." % slug
            else:
                note = "Active feature is still %s. Switch with sdlc feature %s." % (active, slug)
        print("Created %s. %s" % (p.rel(dest), note))
        return 0
    if verb in USER_ONLY:
        print("`sdlc %s` is a user-only command. Ask the user to type `sdlc %s ...` in the chat."
              % (verb, verb))
        return 1
    print("Usage: sdlc <status|state|chat|features|new <slug> [type]|baseline|reproduce --expect TEXT|"
          "lock-tests|step N|branch|verify [--force]|readiness [--json]|metrics [--version VERSION]|"
          "template-diff|doctor|panel> [--session ID]")
    return 2


GATING_HOOKS = ("pre-edit", "pre-bash", "pre-publish")


def hook_failed(p, name, exc):
    """A bug in a hook. The gates fail closed unless the config says "on_hook_error": "allow";
    the other hooks are skipped. Either way the person sees it and audit.log keeps it."""
    error = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    sys.stderr.write("sdlc hook error: %r\n" % exc)
    try:
        p.audit("hook-error", hook=name, error=error)
    except Exception:
        pass
    note = "SDLC hook `%s` failed (%s)." % (name, error)
    if name in GATING_HOOKS and p.cfg.get("on_hook_error") != "allow":
        emit({"systemMessage": note + " The gate failed closed and blocked this call. To let calls "
                                      "through until it is fixed, set \"on_hook_error\": \"allow\" in "
                                      "sdlc.config.json.",
              "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                     "permissionDecisionReason": note + " The SDLC gate failed closed, "
                                     "so this call is blocked. Tell the user; do not work around the gate."}})
    emit({"systemMessage": note + " It was skipped for this call."})


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "hook":
        name = sys.argv[2]
        data, p = load_hook(name)
        handler = {"prompt": hook_prompt, "pre-edit": hook_pre_edit, "pre-bash": hook_pre_bash,
                   "post-edit": hook_post_edit, "post-tool": hook_post_tool, "pre-publish": pre_publish,
                   "subagent-start": hook_subagent_start, "subagent-stop": hook_subagent_stop,
                   "stop": hook_stop}.get(name)
        if handler:
            try:
                handler(data, p)
            except SystemExit:
                raise
            except Exception as exc:
                hook_failed(p, name, exc)
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "cli":
        try:
            sys.exit(cli(sys.argv[2:]))
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            print("SDLC: %s" % exc, file=sys.stderr)
            sys.exit(2)
    print(__doc__)
    sys.exit(2)


if __name__ == "__main__":
    main()
