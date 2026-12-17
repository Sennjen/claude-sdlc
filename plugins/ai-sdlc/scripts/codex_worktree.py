"""Read-only document previews for explicitly selected features absent from this checkout."""
import os
from pathlib import Path
import re
import subprocess

import sdlc


def _regular(path):
    """Only direct regular files may supply feature data."""
    return path.resolve() == path and path.is_file()


def _candidates(project, slug):
    rc, listing = sdlc.git(project.root, "worktree", "list", "--porcelain", "-z", timeout=2)
    if rc:
        return
    roots = {}
    for record in listing.split(b"\0\0"):
        fields = {}
        for field in record.split(b"\0"):
            key, _, value = os.fsdecode(field).partition(" ")
            fields[key] = value
        if "worktree" in fields and "bare" not in fields and "prunable" not in fields:
            roots[Path(fields["worktree"])] = fields.get("branch", "").removeprefix("refs/heads/")
    # A linked checkout can itself be inside the main checkout. Keep a nested
    # project's relative path, so a sibling project cannot supply its documents.
    here = Path(project.root).resolve()
    current = next((p for p in (here, *here.parents) if p in roots), None)
    if current is None:
        return
    for root, branch in roots.items():
        if root == current:
            continue
        folder = root / here.relative_to(current)
        try:
            if not _regular(folder / sdlc.CONFIG_NAME):
                continue
            other = sdlc.Project(str(folder))
            if _regular(Path(other.fdir(slug), "intent.md")):
                # Only a plain label is safe for the hook, terminal and browser.
                name = branch or root.name
                yield other, name if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{0,159}", name) else ""
        except (OSError, RuntimeError, ValueError):
            continue


def _design(other, slug, stage):
    # Design freshness depends on the selected documents, policy and review record.
    # Some projects share one policy via CLAUDE.md -> AGENTS.md.
    policy = {Path(other.root, f) for f in ("REVIEW.md", "AGENTS.md", "AGENTS.override.md", "CLAUDE.md")}
    records = [Path(other.state, "features", slug, "design.json"), Path(other.state, "features", slug + ".json")]
    if any(os.path.lexists(f) and (f.resolve() not in policy or not f.is_file()) for f in policy):
        return None
    if any(os.path.lexists(f) and not _regular(f) for f in records):
        return None
    review = other.design_review(slug, stage)
    if not review:
        return "not run" if other.design_on() else None
    value = review["verdict"] if review["current"] else "stale"
    return value if value in ("ready", "changes", "stale") else None


def preview(project, slug):
    """Return display values only. Never import sessions, gates, commands or action tokens."""
    if not slug or not sdlc.SLUG.fullmatch(slug) or os.path.lexists(project.fdir(slug)):
        return None
    empty = {"stage": None, "stages": {}, "design": None, "source": ""}
    try:
        candidates = _candidates(project, slug)
        match = next(candidates, None)
        if not match:
            return None
        if next(candidates, None):
            return dict(empty, notice="Feature found in multiple worktrees. Open the intended checkout.")
        other, source = match
        docs = Path(other.fdir(slug))
        for path in (docs / "approvals.json", docs / "spec.md", docs / "plan.md"):
            if os.path.lexists(path) and not _regular(path):
                return dict(empty, notice="Cannot read documents in another worktree.")
        audit = docs / "approvals.json"
        approvals = sdlc.read_json(audit, None) if audit.exists() else {}
        if not isinstance(approvals, dict):
            return dict(empty, notice="Cannot read documents in another worktree.")
        if "done" in approvals:
            return dict(empty, source=source, notice="Feature closed in another worktree.")
        stages = {s: other.stage_state(slug, s, approvals) for s in sdlc.STAGES}
        stage = next((s for s, value in stages.items() if value not in ("approved", "skipped")), "build")
        design = None
        if stage in sdlc.DESIGN_STAGES and stages[stage] != "missing":
            design = _design(other, slug, stage)
        return dict(source=source, notice="Read-only preview from another worktree",
                    stage=stage, stages=stages, design=design)
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError, subprocess.SubprocessError):
        return dict(empty, notice="Cannot read documents in another worktree.")
