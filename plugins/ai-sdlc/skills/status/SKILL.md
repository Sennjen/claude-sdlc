---
name: status
description: "Show SDLC stages, approvals, progress, verification, review and hook readiness. Use for status, next actions, an inline widget, an interactive chat card or an explicitly requested live browser panel. Showing status does not authorize implementation or approval."
---

# Show SDLC status

Use the absolute `bin/sdlc` path and `--session ID` supplied by `[SDLC CLI]`.
If the hook context is missing, report that enforcement is unconfirmed. Resolve
`../../bin/sdlc` from this skill's directory and run it from the project directory.
Omit `--session` in that case. Never invent IDs, tokens or approval commands.
Add `--language uk` or `--language ru` for Ukrainian or Russian labels. The default is English.

For a question about publication blockers, read `readiness --json --session ID` with the
same CLI. Report its `status`, failed checks, notes, the risk level, missing criterion IDs
and the next action. `unverified`, `legacy` and `not_applicable` pass with fewer checks:
say which, never call them a full pass. A blocked report exits 1. This inspection runs no project checks. If state reports
`verify.diagnosis_required`, explain that an independent diagnosis is due before another fix.

If the selected feature is in another Git worktree, identify the preview source and
keep the current checkout's permissions separate. Direct the user to the worktree
containing the documents for edits or approvals. For multiple matches, ask which
checkout to use. Never create a duplicate or copy approvals to resolve a mismatch.

## Compact inline status in Codex Desktop

For `[SDLC widget]` in an interactive Desktop conversation, finish the original task,
then render one fresh compact snapshot at the bottom of the reply. Skip automatic
widgets in subagents, automations, terminals, strict output formats, when the user
declines, or when already sending a full interactive card. An explicit `sdlc widget`
or `$ai-sdlc:status widget` asks for the compact snapshot alone.

Run `chat --session ID --widget` separately from the user's commands. Add `--desktop`
for the bundled macOS Codex client. When the hook provides a complete command, check
that its parent directory is this thread's writable visualization root outside the
project. Preserve the literal absolute output path, `umask 077` and `set -C`. Put
language and client flags before `>`. Never construct the target with shell variables,
command substitutions or a shell-generated filename. Embed the supplied reference
only after a successful write.

When the hint provides a filename alone, capture the fragment on stdout without
redirection. Use `apply_patch` to add its exact contents to a new file with that name
in the thread's supplied visualization root. If the root is missing, mismatched or
unsafe, use one short status line. Never retry a denied write through another tool.
Never open a tab or run a listener for a widget. This view cannot authorize work.

## Live panel in local Codex Desktop

Only start this optional view for an explicit `sdlc panel`, `$ai-sdlc:status panel`
or a user request for a live browser tab. Use the compact inline widget when the
user wants status without a browser. Do not start a listener in subagents or automations.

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
Redirect the HTML output to a new `sdlc-status-UNIQUE_ID.html` file using a literal absolute
path in the task's writable visualization directory outside the repository. Avoid shell
variables and substitutions in the path. If none is supplied in an enabled project,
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
