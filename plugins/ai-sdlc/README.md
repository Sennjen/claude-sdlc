# AI-native SDLC for Claude Code and Codex

Claude Code writes code fast, and skips the parts of the job that keep a team safe: agreeing on
what to build, writing it down, and waiting for a human to say yes. This plugin puts those steps
back, and enforces them with hooks instead of asking nicely in a prompt.

Every change moves through **Intent → Spec → Plan → Build → Verify → Review**. Claude writes each
artifact under `docs/sdlc/<feature>/`, and you approve it. Until the plan is approved, Claude
cannot edit code. When it is done, the Definition of Done runs your verify commands, and
independent code and security reviewer agents check the change before the PR.

The workflow follows the [AI-native SDLC playbook](https://academy.claude.com/courses/ai-native-sdlc-playbook/introduction)
from Anthropic Academy. This plugin is an independent project, not made or endorsed by Anthropic.

## What you get

- **Approval gates.** Only a message you type, `sdlc approve intent|spec|plan`, records an
  approval, with the artifact's sha256, your name and the time. Editing an approved artifact
  reopens its approval. Claude cannot approve for you.
- **A design review.** Before you approve a spec or a plan, the `sdlc-design-reviewer` agent
  reads it with no chat history and reports unclear text, gaps against the intent, decisions
  left to the implementer and files that do not exist. High-risk plans need a ready verdict.
- **A code gate.** Code edits wait for an approved intent, spec and plan whose hashes still match.
  Changes with no new behavior can use `sdlc trivial`.
- **A Definition of Done.** When code changed, the `Stop` hook runs your verify commands and sends
  Claude back on a failure.
- **Locked tests for bug fixes.** Tests written to reproduce a bug stay read-only until you unlock
  them, so the fix cannot bend the tests.
- **Deploy and push gates.** Merges, publishes, deploys and pushes to protected branches ask you
  first.
- **Independent reviewers.** The `sdlc-reviewer` agent reviews the diff against the spec, the
  plan and your `REVIEW.md` with fresh context. The `sdlc-security-reviewer` agent checks it
  separately for vulnerabilities the change introduces.
- **A status bar.** A band above the prompt shows the feature, its stage and the one action that
  moves it on, such as `Approve spec`. The prompt's typeahead completes `sdlc ...` commands.
- **PR readiness.** Both clients check baseline, scope, verified steps, test mappings and
  current verdicts before recognized PR creation calls. High-risk features also require
  independent test design and a final review of counterexamples. After two matching
  failures the agent requests an independent diagnosis.

See the [quality guide](https://github.com/Sennjen/claude-sdlc/blob/main/docs/quality.md)
for the full command sequence, CI contract, metrics and upgrading active features.

## Get started

```bash
claude plugin marketplace add Sennjen/claude-sdlc
claude plugin install ai-sdlc@ai-sdlc
```

Then run `/ai-sdlc:init` in your project. It detects the verify commands, adds a short
`CLAUDE.md` section and `REVIEW.md`, and writes `sdlc.config.json`, the switch that turns the
plugin on for that repository. Without `sdlc.config.json` the plugin does nothing. After a plugin
update, `/ai-sdlc:init update` proposes what the new templates add to the project's `REVIEW.md`
and `sdlc.config.json`, and keeps the project's own rules.

Requirements: Claude Code 2.1.293 or newer for the status bar (the gates work on older
versions), `python3` 3.9 or newer, and `git`. Claude Code uses its own UI module.
See the Codex section below for the other client.

## Examples

Each example starts in a project where `/ai-sdlc:init` has run.

- **A new feature.** Ask Claude: "Add rate limiting to the login endpoint." Claude runs
  `/ai-sdlc:intent` and writes `docs/sdlc/<feature>/intent.md`. Edit it if you need to, then type
  `sdlc approve intent`. Claude writes `spec.md`, has the design reviewer read it, and waits for
  `sdlc approve spec`; then the same for `plan.md`. Claude can edit code only after
  `sdlc approve plan`. When a turn that changed code ends, the `Stop` hook runs your verify
  commands.
- **A bug fix.** Ask Claude: "Fix: the CSV export drops the last row." Claude records a bug-fix
  intent. For a small fix, type `sdlc skip spec <reason>` after you approve the intent, then
  approve the plan. Claude runs `sdlc baseline`, adds a regression test, checks the failure
  with `sdlc reproduce --expect TEXT` and runs `sdlc lock-tests`. The test stays read-only
  through the fix. Type `sdlc unlock tests` to allow changes to tests again.
- **Review and PR.** When every plan step is done, ask Claude: "Review the change and open a PR."
  Claude runs `/ai-sdlc:review`: the `sdlc-reviewer` and `sdlc-security-reviewer` agents check the
  diff with fresh context. A review alone ends with findings. Request fixes explicitly.
  Publishing requires a passing readiness check, including all required reviews.
  A requested PR opens as a draft by default.

## Codex

Register the repository's `.agents/plugins/marketplace.json`, install `ai-sdlc@ai-sdlc`, review
and trust its hooks, then invoke `$ai-sdlc:init` in the target project. Codex uses `AGENTS.md`
and can show a compact widget at the bottom of a reply in local Codex Desktop.
The hook requests a fresh snapshot on each turn with open work. Codex can skip it.
Use `sdlc widget` for a snapshot or `$ai-sdlc:status` for the full interactive card.
Set `"codex_auto_panel": false` in `sdlc.config.json` for manual requests only.
Only an explicit request such as `sdlc panel` opens the live browser view. Terminals use
`sdlc chat --session ID --text`. Run `bin/sdlc doctor` from the target project, selecting
`--desktop` or `--codex PATH` as needed. Verify all six hooks after an update.
Use `[SDLC CLI]` in both clients. Run `baseline`, `reproduce --expect TEXT` for a fix,
`lock-tests` for a reproduced failure, `step N`, `verify` and `readiness` with `--session ID`.
Cloud orchestration skips local command hooks. Old buttons
expire when their displayed state changes. Protected edits and gated deploys are denied and
require a user action outside the agent.

See the [Codex guide](https://github.com/Sennjen/claude-sdlc/blob/main/docs/codex.md) for local
installation and compatibility. The other sections of this README describe the Claude Code
interface.

## What the plugin runs, reads and stores

Local hooks return context and diagnostics to the client. Configured verification
commands can access the network. See the [privacy policy](PRIVACY.md) for what enters
chat and what remains in local state and status fragments.

- **Runs:** `python3` with the plugin's own `scripts/sdlc.py` from its hooks and its UI module;
  `git` to read the repository (`git config user.name`, diffs and hashes of the change); the verify
  commands you list in `sdlc.config.json`, through your shell, when a turn that changed code ends.
  When you click a file or PR link in the bar, it opens the file in the desktop app's Files pane,
  or runs `open` or `xdg-open`.
- **Reads:** the repository, `sdlc.config.json`, and the output of the tools Claude runs, to find
  the URL from `gh pr create` or `glab mr create`.
- **Decides:** its hooks deny Claude's tool calls or ask you about them (the gates above). They
  never approve a call: everything else goes through Claude Code's normal permission flow. The
  plugin never changes your Claude Code settings or permission mode.
- **The UI module (`hooks/ui.tsx`):** it draws the band above the prompt and `SDLC` in the
  footer. It runs only fixed programs: `python3 scripts/sdlc.py cli state` every 10 seconds and
  after each prompt and file change, to read the status; `python3 scripts/sdlc.py hook prompt`
  when you press a button, which records the same `sdlc ...` command you could type; and `open`
  or `xdg-open` for a link you click. It reads `plan.md` and `progress.md` of the active feature
  to count the plan steps. A stage button runs that stage's own skill (`/ai-sdlc:intent`,
  `/ai-sdlc:build`, `/ai-sdlc:review` and the others) as if you typed it, or fills it into the
  prompt. After a button press it adds a one-line note to the conversation, so that Claude knows
  what you pressed. In the desktop app it calls the app's `mcp__ccd_view__show_pane` tool to open
  a file or the diff. It registers one tool, `request_test_unlock`, and answers it itself: the
  call only shows `Unlock tests` in the band and unlocks nothing. Its `prompt.submit`,
  `tool.call` and `turn.complete` hooks only refresh the band and pass every prompt, tool call
  and answer on unchanged. Its `prompt.autocomplete` hook adds `sdlc ...` rows to the prompt's
  typeahead and only fills in text. In a terminal with a notification channel it sends native
  notifications about a failed verify, a review verdict, a new PR and an artifact that waits for
  approval. It makes no network requests.
- **Stores, inside your repository:** the artifacts and `approvals.json` under `docs/sdlc/`, and
  its state in `.sdlc/` (per-session features, flags and check fingerprints, the test lock, review verdicts,
  PR URLs and an `audit.log`). Approvals and the audit log record your git user name, or your OS user name
  when git has none, and the time.

## More

The full documentation, with every gate, command and limit, is in the
[repository README](https://github.com/Sennjen/claude-sdlc#readme). Report problems in
[GitHub Issues](https://github.com/Sennjen/claude-sdlc/issues).

MIT License. See [LICENSE](LICENSE).
