# Privacy policy

Updated 2026-12-17

AI-native SDLC runs local commands for Claude Code and Codex. The plugin has no author-operated
backend or telemetry. Its author does not receive your project data through the plugin.

## Project files and local state

The default artifact directory is `docs/sdlc/`. The project can set another `artifacts_dir`.

- Feature documents may contain requirements, designs, test results and decisions. Each
  `approvals.json` records approved document hashes, skip reasons, closure, timestamps and
  the Git user name or local account name. These files are intended for version control.
  Review them before sharing a commit.
- `.sdlc/` contains per-session feature selections, pending document hashes, flags, change
  and verification fingerprints, timestamps and retry counts. It also holds the shared test
  lock, review snapshots and verdicts, recorded PR URLs and `audit.log`.
- Audit entries can include file paths, triggered rules, tool names, user and session
  identifiers, user-provided reasons, approvals, gate decisions, errors and check outcomes.
  New entries omit raw shell command arguments and verification output. Older logs can
  still contain them. Avoid secrets in reasons, configuration, file names and URLs.
- Local quality records include test and input hashes, command indexes, normalized failure
  digests, short hashes of normalized output lines of a failing baseline check, risk, step results and plugin version. Optional user outcome reports and USD costs
  stay in the local audit log. The versioned step log in progress.md is intended for Git.
  Avoid secrets in the expected failure fragment, which appears in the CLI invocation.
- A Codex status card is an HTML snapshot. It can contain project paths, artifact names,
  status, a PR link and action prompts with state tokens. The status skill saves it in
  the task's visualization directory or a Git-ignored `_ui/` in the artifact directory.
  The terminal text renderer needs no file. Init instructs the agent to ignore `.sdlc/`
  and the card directory. Existing projects should check their ignore rules.
- For open work, Codex can include a compact read-only snapshot in each reply.
  It contains feature names, stages, check outcomes and optionally a PR number and
  local plugin readiness. The widget stores only its expanded state in the host.
  It sends no requests. A session can record a pending turn for work started after
  the prompt. Set `"codex_auto_panel": false` for manual snapshots only.
- If the selected feature folder is missing, Codex can look for the same project
  and feature in registered local Git worktrees. A unique match can supply a branch
  or directory label, document states and a design review status to chat and panel
  previews. The lookup reads configuration, documents, approvals and review inputs.
  It does not import sessions, execute checks or write to another worktree.
- An explicit live panel request starts a temporary listener on `127.0.0.1`. Its
  random URL grants read access to the session summary and any linked preview. Treat the URL
  as private. It can appear in local tool output and browser history. The summary includes
  project and feature names, stages, check outcomes, a recorded HTTPS PR link, and local
  plugin readiness. It excludes document contents, approval reasons, session IDs, command
  lines and logs. A visible tab polls every four seconds. The listener exits after
  30 minutes without polls. It writes no status files and serves no project files.

## What enters a conversation or leaves the machine

The client supplies prompts, tool inputs and results, working directories and session
metadata to the relevant local hooks. Reviewer events can contain the final reviewer
message. The plugin sends the client status, paths, next actions, gate diagnostics and
verification information. Configured commands and excerpts of their output can appear
in chat or terminal history. A card button requests a follow-up message through the host.
The client and model provider handle this context under their own data settings.

The hooks and `sdlc verify` run the project's configured shell commands with the local
environment. Those commands can read files, write output, use credentials or contact
external services. Inspect `sdlc.config.json` before enabling a project. `sdlc doctor`
starts the selected local Codex CLI and reads its effective plugin metadata.
`sdlc chat --widget --desktop` makes a single lookup through the bundled macOS CLI.
The live panel repeats this lookup every two minutes while visible and on manual
refresh. These checks do not start a model turn or approve hooks. Following a PR link contacts the
code hosting service. Repository pushes, PR creation and external
review tools can share data with the selected services.

## Retention and deletion

Local state persists until removed. Removing `.sdlc/` also removes locks, session state and
local evidence. Remove obsolete status fragments in their respective output directories.
Deleting local files does not remove copies in Git history, other checkouts, client
history, backups or external services.

## Contact

Ask questions in [GitHub Issues](https://github.com/Sennjen/claude-sdlc/issues).
Do not include private project files, credentials or sensitive logs.
