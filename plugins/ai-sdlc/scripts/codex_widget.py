"""Compact read-only status for a single Codex reply. No listener or action tokens."""
from datetime import datetime
from html import escape
from pathlib import Path
from string import Template

import codex_panel
import codex_ui
import sdlc
import sdlc_doctor as doctor


def render_widget(project, sid, language="en", desktop=False):
    root = Path(project.root) if project else Path.cwd()
    state = codex_panel.project_state(root, sid)
    labels = {**codex_ui.LABELS.get(language, {}), **codex_panel.LABELS.get(language, {})}

    def label(key):
        return escape(labels.get(key, key))

    def status(value):
        if value in ("Ready", "passed", "ready", "approved"):
            tone = "sdlc-good"
        elif value in ("Check setup", "stale", "previous change", "changes", "unverified", "legacy"):
            tone = "sdlc-warn"
        elif value == "failed":
            tone = "sdlc-fail"
        else:
            return label(value)
        return '<span class="%s">%s</span>' % (tone, label(value))

    def rows(items):
        return "<dl>" + "".join("<dt>%s</dt><dd>%s</dd>" % pair for pair in items) + "</dl>"

    template = Template((doctor.ROOT / "assets/codex-widget.html").read_text(encoding="utf-8"))
    fields = dict(lang=language, timestamp=datetime.now().strftime("%H:%M"),
                  readiness="", heading="", stages="", features="", details="")
    if state["project"] != "enabled":
        fields["heading"] = label({"disabled": "Not enabled", "invalid": "Invalid sdlc.config.json",
                                   "unavailable": "Cannot read project state"}[state["project"]])
        return template.substitute(fields)

    # A project or a saved session alone cannot establish trust in the installed hooks.
    session = label("Detected" if state["session"] else "No session")
    fields["readiness"] = label("SDLC session") + " · " + session
    diagnostics = []
    if desktop:
        try:
            client = codex_panel.client_state(doctor.DESKTOP, root)
        except codex_panel.READ_ERRORS:
            fields["readiness"] = label("Local Codex") + " · " + label("Unknown")
        else:
            hooks = list(client["hooks"].values())
            fields["readiness"] = "%s · %s %d/%d" % (status(client["status"]), label("Hooks"),
                                                       hooks.count("Trusted"), len(hooks))
            diagnostics.append((label("Skills"), "%d/%d" % tuple(client["skills"])))
            if client["version"]:
                diagnostics.append((label("Local Codex") + " · ai-sdlc", escape(client["version"])))
            if client["mismatch"]:
                diagnostics.append(("ai-sdlc", label("Version mismatch")))
            if client["errors"]:
                diagnostics.append(("ai-sdlc", label("Plugin error")))
            diagnostics.extend((escape(name), label(value)) for name, value in client["hooks"].items()
                               if value != "Trusted")
        diagnostics.append((label("SDLC session"), session))

    active = state["active"]
    notice = state.get("notice")
    others = state["others"]
    heading = []
    if active:
        heading.append("<h3>%s</h3>" % escape(active))
        progress = state["progress"]
        if progress["total"]:
            heading.append('<span class="tabular-nums">%d/%d %s</span>' %
                           (progress["done"], progress["total"], label("steps")))
        if state["pr"]:
            heading.append('<span class="viz-badge">PR #%s</span>' % escape(state["pr"].rsplit("/", 1)[1]))
        stages = []
        for stage in (*sdlc.STAGES, "build"):
            value = state["stages"].get(stage)
            attrs, prefix = "", ""
            if stage == state["stage"]:
                attrs, prefix = ' aria-current="step"', "› "
            elif value in ("approved", "skipped"):
                attrs, prefix = " data-done", "✓ " if value == "approved" else "– "
            stages.append("<li%s>%s%s</li>" % (attrs, prefix, label(stage.title())))
        if state["stage"]:
            fields["stages"] = '<ol aria-label="%s">%s</ol>' % (label("Stage"), "".join(stages))
        if notice:
            text = " · ".join(filter(None, (label(notice), escape(state["source"]))))
            fields["stages"] = '<div class="sdlc-warn">%s</div>' % text + fields["stages"]
    elif not state["fast"]:
        heading.append(label("Choose a feature in chat" if others else "No active feature"))
    if state["fast"]:
        heading.append('<span class="viz-badge">%s</span>' % label("Fast-track is active."))
    fields["heading"] = " ".join(heading)

    other_rows = [(escape(slug), label(stage.title())) for slug, stage in others]
    if others and not active:
        fields["features"] = rows(other_rows)
    checks = [(label("Code changes"), label(state["gate"])),
              (label("Tests"), label("locked" if state["locked"] else "unlocked"))]
    documents = [(key + ".md", status(value)) for key, value in state["stages"].items()]
    if notice:
        summary, details = label("This checkout"), ""
        if documents:
            stage = state["stage"]
            summary = label("Documents")
            if stage in state["stages"]:
                summary += " · " + stage + ".md · " + status(state["stages"][stage])
            if state["design"]:
                documents.append((label("Design review"), status(state["design"])))
            details = rows(documents) + "<div>%s</div>" % label("Open the feature worktree to continue.")
            details += "<h3>%s</h3>" % label("This checkout")
        checks.append((label("Verification"), status(state["verify"])))
        details += rows(checks + diagnostics)
    else:
        summary = label("Verification") + " · " + status(state["verify"])
        if active:
            checks.extend([(label("Review"), status(state["review"])), (label("Security"), status(state["security"]))])
            if state["stage"] == "build":
                checks.extend([(label("Risk"), label(state["risk"])), (label("PR readiness"), status(state["publication"]))])
                if state["test_design"]:
                    checks.extend([(label("Test design"), status(state["test_design"])),
                                   (label("Test review"), status(state["test_review"]))])
            if state["design"]:
                checks.append((label("Design review"), status(state["design"])))
        details = rows(checks + diagnostics)
        if documents:
            details += "<h3>%s</h3>" % label("Documents") + rows(documents)
        if active and others:
            details += "<h3>%s</h3>" % label("Other features") + rows(other_rows)
    fields["details"] = '<details><summary class="cursor-interaction">%s</summary>%s</details>' % (summary, details)
    return template.substitute(fields)
