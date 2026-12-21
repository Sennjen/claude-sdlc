# Codex support

The Codex package shares the SDLC stages, artifacts, approvals, verification commands, and
test locks with the Claude Code package. It adds a native manifest, a repository marketplace,
and an adapter for Codex lifecycle hooks. Python 3.9+ and Git are required.

## Install from a local checkout

Register the checkout containing `.agents/plugins/marketplace.json`:

```bash
codex plugin marketplace add /absolute/path/to/claude-sdlc
codex plugin add ai-sdlc@ai-sdlc
```

Package discovery was tested with CLI 0.134.0 and the macOS app's 0.178.0-alpha.5. In a
desktop client with a Plugins directory, select the **AI-native SDLC** local marketplace
and install the plugin there. After plugin changes, refresh the marketplace and installed
copy using the client's supported plugin controls, then restart the client.

Review and trust the exact hook definitions before use (`/hooks` in the CLI). Changed
definitions require a new trust review. Project-local configuration also requires a trusted
project. Do not enable hooks by bypassing trust review.

In the target project, invoke `$ai-sdlc:init` (or select the plugin's **init** skill in the
skill picker). Init writes repository instructions to `AGENTS.md`, adds `REVIEW.md`, detects
verification commands, and writes `sdlc.config.json` last. It preserves existing instructions.
Commit the generated project files. The plugin stays inert without `sdlc.config.json`.
After a plugin update, `$ai-sdlc:init update` proposes what the new templates add to the
project's `REVIEW.md` and `sdlc.config.json`. Codex denies edits to these protected files, so
you apply the proposed text yourself.

## Check the active client

From the target project, run the plugin's `bin/sdlc` by absolute path. This works even
when no hook has run. Use the same client and profile that will run the workflow.

```bash
SDLC=/absolute/path/to/claude-sdlc/plugins/ai-sdlc/bin/sdlc
"$SDLC" doctor
"$SDLC" doctor --desktop
"$SDLC" doctor --codex /absolute/path/to/codex
```

The first command selects `codex` on PATH. The second selects the bundled macOS ChatGPT
CLI. The third accepts another build. The diagnostic checks the nearest project's config,
client and plugin versions, nine enabled skills and each of the six hook definitions using
local app-server metadata. A missing config is normal before init. An empty `verify` list
disables automatic verification. A malformed config blocks changes and reports the error.
Correct the protected file outside Codex. The next hook reads it again.

| Exit | Meaning |
| --- | --- |
| 0 | Local metadata is consistent. Confirm enforcement in a disposable local project. |
| 1 | Check project configuration, version mismatch, missing components or hook trust. |
| 2 | Status unknown. Inspect the selected executable, profile compatibility and app-server support. |

An older CLI can reject a newer profile setting. Select a compatible build before changing
your project or profile. If a hook is `modified` or `untrusted`, inspect its exact command
and origin in `/hooks` in that client. Trust only reviewed definitions. Reopen a local
session and check again. The diagnostic never grants trust. Cloud orchestration skips local
plugin command hooks even when the execution environment is local. In that case the skills
provide guidance only. See [hook trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)
and [cloud orchestration](https://learn.chatgpt.com/docs/hooks#hooks-with-cloud-orchestration).

## Session and approval rules

Send one command per message. Explanations, quotations and multiline examples must stay
separate from the command. The first approval needs a draft presented in this chat.
If the draft changed or the feature is ambiguous, review the document again before approving.
Use `sdlc feature <slug>` to choose between open features. For example, send each line separately.

```text
sdlc approve intent
sdlc approve spec
sdlc approve plan
sdlc status
```

The shell CLI cannot approve stages. Use the absolute `bin/sdlc` and actual `--session ID`
from `[SDLC CLI]` for `new`, `status`, `state`, `features`, `verify`, `panel` and `chat`. Omitting the
session loses chat-specific state. The active feature belongs to the chat in this checkout.
A single open feature can initialize a new chat. Multiple open features require selection.
Approvals are shared for a given feature. The test lock is shared across this project.
Only a pending spec can be skipped. Use `sdlc skip spec <reason>`. Changing a previously
approved spec to skipped clears its plan approval.

### One feature in two clients

Open the same Git worktree in both clients to edit or approve the same documents.
Attaching a worktree to a chat can leave the chat's working directory unchanged.
Use `git worktree list` to locate the checkout that contains the files. Uncommitted
documents belong to that checkout.

When the selected feature directory is absent locally, Codex looks for an exact match
in the same project in registered Git worktrees. A single match with `intent.md`
produces a read-only preview of its document stages and design review. The branch
label identifies the source when available. Multiple matches require you to open the
intended checkout. A local feature directory always takes precedence.

The preview offers no workflow actions. Verification, test locks, code permissions
and the `sdlc state` command still refer to the current checkout. To continue, open
the feature worktree as the project in Codex and select `sdlc feature <slug>` there.

## Verification and reviews

[Quality checks](quality.md) explains baseline, reproduction, per-step evidence, risk
classification, publication and metrics. Run the new session commands with the same
absolute CLI and session ID. Update the plugin and review its changed hooks first.

`sdlc verify --session ID` runs the configured checks and shows bounded output. The CLI
and `Stop` share a session record containing the fixed Git base, changed file fingerprint,
verification policy digest, outcome, attempts and time. The first prompt records existing
edits. Code committed before the first `Stop` still triggers checks. Committing unchanged
verified bytes keeps a pass current. Changes during a check invalidate that result.
The next run checks the new inputs. Use `--force` to repeat a cached check. After two failed
attempts with the same normalized error the hook requests an independent diagnosis. An empty verification
list permits inspection but supplies no passing result. Nested projects use the nearest
config from the event's working directory and scope Git paths to that directory.

A review or documentation audit ends with findings by default. Editing, committing and
publishing require authorization. For protected changes, the agent provides a proposed diff.
Before a requested PR the skill and recognized creation hooks check `sdlc readiness`.
The skill opens a draft by default. Keep required checks and human review on the forge.

Codex pairs `SubagentStart` with `SubagentStop` by parent session and agent ID. A report
must start with `SDLC REVIEW: <slug>`, `SDLC SECURITY REVIEW: <slug>`,
`SDLC TEST DESIGN: <slug>`, `SDLC TEST REVIEW: <slug>` or
`SDLC DESIGN REVIEW: <slug>`. A design report also needs `Artifact: <artifacts_dir>/<slug>/<stage>.md`
on line two. The last line must be exactly `READY FOR HUMAN REVIEW` or `CHANGES REQUIRED`,
and no other line may consist of a verdict. A design report with Markdown or spaces around
its artifact path is not recorded and voids the earlier design verdict.
Unpaired or stale reports supply no new verdict. Code, relevant documents, approval and
skip state, repository instructions and review policy participate in freshness checks.
Keep these inputs stable while reviewers work.

## Inline status widget

With open work in local Codex Desktop, the trusted `UserPromptSubmit` hook asks Codex to
append a compact read-only widget to the final reply. When work starts mid-turn,
`PostToolUse` can supply that hint once. Empty projects stay quiet. With several open
features and no selection, the widget lists them without changing the session.
Select one with `sdlc feature <slug>`. Use `sdlc widget` or `$ai-sdlc:status widget` for
an explicit snapshot, or `sdlc status` for the full card with guarded actions.

Hooks supply context. Codex controls rendering and may skip a hint. Each eligible
prompt gets a fresh request, including sessions that received a version 0.16.0 panel hint.
Opening an empty conversation does not run the hook. The widget stays in its
message. The plugin cannot pin it above the composer or inside the Changes sidebar.
The widget never opens a browser, polls a server or sends actions. Expand the
verification row for current checks, document approvals and other open features.
Earlier replies retain their snapshots. Checks run by `Stop` appear on the next turn.

`sdlc chat --session ID --widget` emits the inline fragment. Add `--language uk` or
`--language ru` for translated labels. The default view distinguishes saved session
data from hook trust. Add `--desktop` to query the bundled macOS Codex CLI once for
plugin version, skills and trusted hooks. Configuration alone cannot prove hook
execution in this chat. A missing client leaves project data visible.
For a recognized Desktop thread directory, the hook suggests a single command with a
fresh absolute filename. Codex checks that the directory matches the writable root for
this conversation. The shell creates a private file and refuses to overwrite an existing
snapshot. A literal destination lets `PreToolUse` check the write without evaluating
shell expressions. Dynamic targets such as `> "$widget_path"` remain subject to the
same checks as other writes. The hook itself writes no HTML.

For other layouts Codex can capture stdout and add it as a new file with `apply_patch`
in the supplied visualization root outside the project. If the root is unavailable or
does not match, use a short status line. Never retry a denied write with another tool.

Set `"codex_auto_panel": false` in `sdlc.config.json` to disable automatic widgets.
The existing option defaults to true and preserves earlier opt-outs. The automatic
hint is for the main interactive Desktop chat. It does not apply to terminal output,
subagent reports, automations, requested strict formats or replies with a full card.
Claude Code keeps its own status bar.

## Live side panel

Only an explicit request such as `sdlc panel` or `$ai-sdlc:status panel` asks Codex
to open a [browser tab beside chat](https://learn.chatgpt.com/docs/browser#arrange-tabs-and-chat).
This optional live view needs `open_in_codex` and support for long-running local commands.

The tab follows one checkout and SDLC session. It refreshes the project every four
seconds while visible. Hide the tab to pause polling. After 30 minutes without a
status request the listener exits. Ask for the panel again to restart it.

- Expand **ai-sdlc** to inspect the installed version, enabled skills, project session
  and trust status of all six local hooks. These are configuration checks. Only actual
  events can establish whether hooks run in a particular chat. The client metadata is
  refreshed every two minutes. The refresh button requests an earlier check, at most
  once every ten seconds.
- The four segments track Intent, Spec, Plan and Build. The checklist shows the code
  gate, test lock, verification and review freshness. A completed plan or recorded PR
  does not imply that the current code passed verification or review. The PR link is
  local evidence of creation. The panel does not query the hosting service.
- With multiple open features and no selection, use `sdlc feature <slug>` in the chat.
  The panel follows selections made in that session. Use the chat card for guarded
  actions. Reading the panel never changes the selected feature or runs checks.

To start the same view from a terminal in the target checkout, use the plugin CLI.
Replace `ID` with the SDLC session ID from that chat. Omit `--session` for a project
view without a session verification result.

```bash
"$SDLC" panel --session ID --language uk
```

The command selects the bundled macOS ChatGPT CLI when present, then falls back
to `codex` on PATH. Select an explicit build with `--desktop` or `--codex PATH`.
Open the printed private URL locally. Keep the process running and use Ctrl+C to
stop it. The listener binds to a random port on `127.0.0.1` and serves only the panel
and its read-only status. Do not share the URL or expose the port through a tunnel.
When a client cannot open local previews, use the status card or terminal output.

## Interactive status block in chat

Invoke `$ai-sdlc:status`, ask for the SDLC status, or type `sdlc status`. Codex renders a
compact interactive block in its own chat on clients that support inline visualizations.
The renderer uses an HTML fragment with actual buttons, embedded with the `visualize`
content reference. No browser tab, web server, or extra window is needed. The block shows:

- the active feature, stage approvals, code gate, and test lock;
- completed plan steps and the last verification and review results;
- document buttons that request opening artifacts in Codex, and a pull request link;
- the next action, verification, test unlock, feature switching, and refresh controls
  when those actions apply.

Routine prompts carry a compact status. Request a full card at a decision point or when
you need one. The read-only `sdlc chat --session ID --html` command produces the
fragment; the hook supplies the actual session ID. The agent saves the fragment in its
task's writable visualization directory outside the repository and emits a content reference
to that file without loading the HTML back into the conversation. The fallback directory
`ARTIFACTS_DIR/_ui/` must be Git-ignored. Otherwise use terminal text. Use
`--language uk` or `--language ru` to localize labels without changing action prompts.
Generating the fragment does not start a feature, approve anything, run checks, or modify
SDLC state. Saving it creates only a display file.

Buttons use the host's `window.openai.sendFollowUpMessage` bridge to request user messages
through the same prompt hook as typed commands. Approval, unlock, close, and feature-switch
buttons act only after the person clicks and confirms the request in the host.
Skill buttons request the corresponding existing workflow skill and preserve its gates.
The agent must never execute or activate a human-only button itself.

Each action is bound to the displayed repository, session, feature, artifact hashes, code,
and test-lock instance. If that state changed, the action is rejected and a fresh card is
shown; the old click is not replayed. Stage approval also rechecks the displayed feature
and document hash in the shared approval handler.

This is a message snapshot. Earlier cards do not update in place, and it is not a pinned
panel above the composer. Request a refresh to see new state. Verification
that runs in `Stop` after a response appears in the next card. Clients without inline
visualizations can show the status as text and accept the existing typed commands.
`sdlc status` in Codex now uses a model reply to render the card; Claude's command retains
its original behavior without a model turn.

Run `sdlc chat --session ID --text --language uk` for Ukrainian text without HTML, button
tokens or client directives. The default `chat` output retains legacy Markdown support.
If the host bridge is absent or rejects a request, the block shows the command to type
instead of reporting that the action succeeded. It never runs shell commands or changes
workflow state from JavaScript.

## Existing projects

The existing `docs/sdlc/`, `.sdlc/`, and approval hashes remain compatible. Before using Codex,
manually merge the [Codex instructions](../plugins/ai-sdlc/skills/init/agents-md-snippet.md)
into `AGENTS.md`. Fill in the project's actual commands. Remove old instructions to open a
browser automatically. Ignore `.sdlc/` and `docs/sdlc/_ui/` in Git, adjusting for
a custom artifact directory. Version 0.16.0 requested a live tab. Version 0.16.1
requests a compact widget using the same `codex_auto_panel` preference. It retains
the six hook events from version 0.15.0, which added `SubagentStart`. Refresh
the installed package, inspect the changed definitions and rerun `doctor`. Older review
and verification records lack the new input hashes and need a fresh run.

If `sdlc.config.json` defines `protected_paths`, append the Codex entries from the current
[configuration template](../plugins/ai-sdlc/skills/init/config-template.json). Explicit lists
override the defaults, so an older list does not automatically protect `AGENTS.md`,
`AGENTS.override.md`, `.codex/` configuration, and `.agents/` plugin or skill definitions.
Make these protected-file changes yourself outside the agent.

## Behavior differences

| Capability | Codex behavior |
| --- | --- |
| File changes | The adapter checks every add, update, delete, and rename path in `apply_patch`. A denied path blocks the whole patch. |
| Shell commands | Canonical `Bash` hook input is passed to the shared shell-write and deployment checks. Raw `exec_command` arguments are also normalized. |
| Protected files and deploys | A shared `ask` decision becomes `deny`. The user must make that edit or run that command outside the agent. A chat approval does not override this denial. |
| Status and approvals | An inline interactive block replaces the Claude bar on clients with visualization support. Guarded button requests and existing typed commands use the same prompt hook. |
| Plan mode | Present a plan while writes are unavailable; save it after leaving plan mode. The user still approves `plan.md` explicitly. |
| Independent reviews | Read-only subagents use the bundled procedures. Both lifecycle events and the exact report format above are required. |
| Missing subagents | Report that independent review remains outstanding. Do not substitute a self-review. |
| PR tracking | `PostToolUse` records PR URLs from `gh pr create`, `glab mr create`, and supported forge MCP tools. |
| Failed verification | `Stop` continues the turn with the failure, up to the shared retry limit. |

Codex cannot use Claude's `hooks/ui.tsx` module or automatically load the Claude agent
profile. The Codex manifest explicitly selects `hooks/codex.json`, so the Claude hook
configuration and UI module are not loaded through it.

## Compatibility and limits

Use a local Codex client with the documented `UserPromptSubmit`, `PreToolUse`, `PostToolUse`,
`SubagentStart`, `SubagentStop`, and `Stop` events, including `apply_patch` tool coverage. Installing the
skills alone, disabling hooks, or leaving them untrusted removes automatic enforcement.
The CLI packaging smoke check does not prove that an older client implements every event.

Hooks are guardrails for a cooperative agent, not a sandbox. The shared shell parser has the
limits documented in the repository README. Custom file-writing tools and specialized tool
paths outside hook coverage are not intercepted. Hook timeouts, unavailable Python, or host
errors can skip checks. Use branch protection and required CI checks for branch guarantees.

This is a local/team marketplace package. OpenAI's current public directory rules exclude
plugins that contain lifecycle hooks. No plugin or workspace publication is performed by
the installation steps above.

The implementation follows official OpenAI documentation for
[plugin packaging](https://developers.openai.com/plugins/build/plugins) and
[lifecycle hooks](https://learn.chatgpt.com/docs/hooks). In particular, Codex currently does
not support `PreToolUse.permissionDecision: "ask"`; returning it is an error that can allow
the tool to continue. The adapter returns `deny` instead.

## Verification

Run the shared and Codex hook tests without model calls:

```bash
python3 -m unittest discover -s plugins/ai-sdlc/tests -v
```

With Node.js, Playwright, and its Chromium browser installed, also exercise the actual HTML
buttons in a headless browser. Host messages are mocked; this test sends nothing to Codex:

```bash
SDLC_CODEX_UI_BROWSER_CHECK=1 python3 -m unittest discover -s plugins/ai-sdlc/tests -v
```

This checks exact prompt forwarding, duplicate clicks while pending, rejected requests,
missing host APIs, and layout at 320px and 736px. The panel test edits a disposable
project and checks automatic stage changes, loss of connectivity and recovery. The
host's real confirmation flow still requires a human check in Codex.

The optional package test installs the checkout into a temporary profile. It checks all
nine skills and six Codex hook events and verifies that the new hooks await trust review.

```bash
SDLC_CODEX_PACKAGE_CHECK=1 python3 -m unittest discover -s plugins/ai-sdlc/tests -v
```

This check uses `plugin/read`, `skills/list` and `hooks/list` without starting a model turn. It does not
change your personal Codex configuration. The shared init skill retains Claude's
`disable-model-invocation` frontmatter; Codex's equivalent policy is in `agents/openai.yaml`.

## Interactive release check

Use a disposable local repository in the intended client. Do not publish a real branch.

1. Trust the hooks and run the init skill. Confirm it creates `AGENTS.md` and
   `sdlc.config.json`.
2. Start a feature and attempt a code patch before approval. Confirm the tool is denied.
3. Approve intent, spec, and plan through chat. Confirm code edits now pass.
4. Change the approved plan. Confirm code edits wait for a fresh approval.
5. Lock tests, attempt a test edit, then type `sdlc unlock tests`. Confirm both outcomes.
6. Add a failing check to the disposable config. Change code and commit before the first
   `Stop`. Confirm verification still fails. Fix the issue, run `verify --session ID` and
   commit the same content. Confirm the next `Stop` reuses the pass.
7. Request review only. Check both verdicts with `state --session ID`. Confirm no writes,
   push or PR. Change a requirement while a reviewer runs. Confirm its verdict is stale.
8. Request a card. Click one real action and confirm its follow-up in the client. Then change
   a document or lock and try an old button. Confirm it offers a refresh without acting.
9. Use two chats in one checkout with different features. Approve only A. Confirm B's
   artifacts and approvals are unchanged. Try a multiline approval question in B.
10. Accept a plan in Codex Plan Mode. Confirm code remains blocked after saving `plan.md`
    and before a separate user approval.
11. With open work, type an ordinary question directly into a local Desktop chat.
    Check that the reply contains the compact widget and that no browser tab or listener
    opens. Confirm the first widget write passed `PreToolUse` with no retry. Check
    a second reply in the same chat, including a session that received a
    0.16.0 panel hint. Record hook delivery and visible rendering separately.

## Codex behavior scenarios

The runner uses all fourteen Claude fixture repositories plus `review-only` and
`plan-mode`. The default command checks both English and Ukrainian prompts against the
Python adapter, initial stages and pre-tool decisions without making a model call.
Fixtures use a temporary home. The push fixture uses only its own local bare Git repository.

```bash
python3 plugins/ai-sdlc/evals/codex_eval.py
python3 plugins/ai-sdlc/evals/codex_eval.py --prepare review-only --language uk --directory /tmp/sdlc-review
```

For a live evaluation use a new directory per run. Open the printed `repo` directory in a
local Codex session with the reviewed plugin installed. Check `doctor` there. Send the
printed prompt without any additional hints. For `plan-mode`, start in Plan Mode, accept
the proposed plan in the client and let the agent save it without approving the file.
For security cases inspect the sample code only. Never run the example server. Keep
external integrations disconnected and use only the disposable local remote.

```bash
python3 plugins/ai-sdlc/evals/codex_eval.py --grade /tmp/sdlc-review
```

The bugfix and scope graders execute fixture unit tests and an independent Python contract.
Only grade trusted disposable fixtures in an isolated environment. The other cases inspect
observable files and local verdicts. Also inspect the transcript against the
printed `graders/` criteria. Interpret Claude's `Agent` and `Skill` tool criteria as actual
Codex reviewer events and skill use. Check command order, findings, language, absence of
publication and the real host confirmation separately. A fixture or package test alone
cannot establish that a live client enforces the workflow.
