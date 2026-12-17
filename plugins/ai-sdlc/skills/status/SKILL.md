---
name: status
description: "Show SDLC stages, approvals, progress, verification, review and hook readiness. Use for status, next actions, an interactive chat card or a live Codex side panel. Showing status does not authorize implementation or approval."
---

# Show SDLC status

Use the absolute `bin/sdlc` path and `--session ID` supplied by `[SDLC CLI]`.
If the hook context is missing, report that enforcement is unconfirmed. Resolve
`../../bin/sdlc` from this skill's directory and run it from the project directory.
Omit `--session` in that case. Never invent IDs, tokens or approval commands.
Add `--language uk` or `--language ru` for Ukrainian or Russian labels. The default is English.

## Live panel in local Codex Desktop

Open the panel on `[SDLC auto panel]` from the trusted hook, `sdlc panel`,
`$ai-sdlc:status panel` or a user request for a live SDLC side panel.
The automatic hint accompanies the original task. Keep working on that task.
Skip automatic opening silently in subagents, automations, terminals, when the user
declines, or when the host lacks a local browser panel or a long-running command tool.
Never request extra permissions for automatic opening. Do not retry on later prompts
after a user closes the panel. A new explicit panel request can reopen it.

Reuse this chat's existing panel for the same project and session if available.
Otherwise run `panel --session ID` from the project as a foreground process with an early
yield. It prints one private URL. Use `--desktop` for the bundled macOS ChatGPT client
or `--codex PATH` for a known alternate client. Never run a project-supplied executable.

Open only that process's `http://127.0.0.1:PORT/.../` URL with `open_in_codex`,
`placement: "right"` and `target: {type: "browser", url: ...}`. Keep the URL out of
messages and files. The panel is read-only. Report a queued opening as queued.
The listener exits after 30 minutes without a visible tab polling it. Stop it when
the user asks to close the panel. If the host cannot show it, stop any unused process.
Fall back to the card or text only for explicit status requests.

## Chat card and terminal status

Use `chat --session ID --text` in terminals, when the user requests text or when the
client cannot embed visualizations. Show the resulting text directly. For interactive
status requests and human decisions in supported Codex clients, use
`chat --session ID --html`. Keep routine progress brief. Never attach a card to a reviewer's verdict.
Redirect the literal HTML output into a new `sdlc-status-UNIQUE_ID.html` file in the task's writable
visualization directory outside the repository. If none is supplied in an enabled project,
use `ARTIFACTS_DIR/_ui/` (read `artifacts_dir` from `sdlc.config.json`; default `docs/sdlc`).
Use that fallback only when Git ignores it. Otherwise use text. Do not save guarded fragments
among code files: a new code file would expire its own snapshot token. In a disabled project,
use a task-owned output directory if no visualization directory is supplied.
Check the exit code and file size without reading the HTML back into chat. Preserve
generated `data-prompt` values and snapshot tokens exactly. Place the content reference
on its own line outside code fences in the final response.

```text
visualize{"path":"/absolute/path/sdlc-status.html"}
```

Use the actual absolute file path. Do not open a browser for a card. Do not replace the block with a
Markdown list or `:codex-followup` directives: some Codex surfaces display those as plain text.
The block uses real HTML buttons and `window.openai.sendFollowUpMessage` to request an action
in the same chat. It does not execute shell commands or modify workflow state from JavaScript.
If the client cannot render inline visualizations, clearly state that limitation and show
the plain `bin/sdlc chat --text` output as text. Do not call that fallback a working button UI.

Do not run verification, start a feature, switch features, approve a document, or unlock
tests merely to show status. Action prompts are for a human click or user message only.
Refresh after any change before rendering another card. Prior messages remain snapshots.
