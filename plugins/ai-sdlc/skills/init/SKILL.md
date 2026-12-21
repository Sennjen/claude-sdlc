---
name: init
description: "Enable the AI-native SDLC in the current repository - creates sdlc.config.json, repository instructions, REVIEW.md and docs/sdlc/. With `update`, proposes what the current templates add to an enabled repository's REVIEW.md and sdlc.config.json. Use when the user asks to set up, enable, install or update the SDLC workflow in a project."
disable-model-invocation: true
---

# Enable the SDLC in this repository

The plugin's hooks stay inert until `sdlc.config.json` exists at the repo root, so write
that file **last** (after it exists, repository instructions and REVIEW.md become protected paths).

Invoked with `update`: if `sdlc.config.json` exists, follow
[Update an enabled repository](#update-an-enabled-repository) instead of the steps below. If
it does not, there is nothing to update yet: say so and offer the full init.

In Codex, run `../../bin/sdlc doctor` from the project directory using the absolute
path resolved from this skill. Select the same client with `--desktop` or `--codex PATH`
when needed. Missing project config is expected before setup. Report missing, disabled
or untrusted hooks and cloud orchestration as skills-only operation. Never edit trust.
Repeat the check after setup and ask the user to verify the next prompt in a local chat.

1. **Detect the verification commands.** Inspect `package.json` scripts, `Makefile`,
   `pyproject.toml`, `build.gradle`, `Package.swift`, `Cargo.toml`, CI workflows. Find the
   single commands for test, lint/format check, type check and build. Prefer fast,
   non-interactive, non-watch variants (e.g. `npm test -- --watch=false`, `CI=1`).
   Show the list to the user and confirm it before continuing.
2. **Repository instructions.** In Codex, merge
   [agents-md-snippet.md](agents-md-snippet.md) into repo-root `AGENTS.md`. In Claude Code,
   merge [claude-md-snippet.md](claude-md-snippet.md) into `CLAUDE.md`.
   Create the target if missing and preserve existing content. Fill in the real
   commands. Keep the whole file under roughly one page: commands, conventions,
   architecture, common mistakes. If an architecture overview is missing, add 3-6 lines.
3. **REVIEW.md.** If absent, create it from [review-template.md](review-template.md) and
   adapt the categories to the stack (for example add accessibility for UI apps).
4. **Git hygiene.** Ignore `.sdlc/` and `docs/sdlc/_ui/` in `.gitignore` for local state
   and status cards. Use the actual `artifacts_dir` for a custom path. Keep the remaining
   artifacts, including `approvals.json`, under version control.
5. **Config (last).** Write `sdlc.config.json` from
   [config-template.json](config-template.json) with the confirmed `verify` commands.
   Adjust `test_paths` and `gated_commands` to the stack: add its own release and deploy
   commands, and remove entries that do not apply.
   Match high_risk_paths to the repository's critical modules. Add safe, non-interactive
   integration, rollback rehearsal and mutation checks to high_risk_verify when available.
   Never configure deployment, destructive or live recovery commands as checks.
6. **Report to the user** in a short summary:
   - what was created;
   - the user-only chat commands: `sdlc approve intent|spec|plan`, `sdlc skip spec <reason>`,
     `sdlc trivial [reason|off]`, `sdlc unlock tests`, `sdlc feature <slug>`, `sdlc done`,
     `sdlc status`, `sdlc require spec`, `sdlc outcome <feature> success|false-ready|escaped [total-cost-usd]`
     and `sdlc outcome <feature> ci-pass|ci-fail`
   - CI checks. Run the project tests and use a trusted installation with full Git history
     for `sdlc readiness --ci --feature "$FEATURE_SLUG" --base "origin/$BASE_BRANCH" --json`.
     CI validates the committed artifacts. Local verification and review evidence stay private.
   - recommended repo settings: branch protection with required human review,
     CODEOWNERS for critical paths, a CI review integration driven by `REVIEW.md`, a CI
     security review (on GitHub, the `anthropics/claude-code-security-review` Action), and
     the branch protection rule that requires every review conversation to be resolved
     before merge;
   - in supported Codex clients, `$ai-sdlc:status` embeds an interactive status block in chat in place of the Claude bar;
     card buttons send guarded `sdlc ui ...` user messages; protected edits and gated
     deploy commands must be performed by the user outside the agent because Codex
     hooks cannot show an interactive approval request;
   - that they should commit the new files.

## Update an enabled repository

A plugin update changes the templates, not the files init wrote from them. Bring those files
up to date without losing what the repository made its own:

1. **Find the gaps.** In either client resolve `bin/sdlc` from `[SDLC CLI]` or this skill.
   Run `sdlc template-diff`. It lists the template entries that
   `sdlc.config.json` lacks and the template sections that `REVIEW.md` lacks, and changes
   nothing. Also check Git ignores `.sdlc/` and `ARTIFACTS_DIR/_ui/`. In Codex compare
   `AGENTS.md` with [the current snippet](agents-md-snippet.md). In Claude Code compare
   `CLAUDE.md` with [its snippet](claude-md-snippet.md). Check session arguments, baseline,
   reproduction, verified steps and publication. Inspect active plans for missing numbered
   steps, AC mappings, test review requirements and risk. Explain any re-approval and
   evidence needed before publication. Propose only relevant changes as diffs. If all checks
   find no gaps, report that and stop.
2. **sdlc.config.json.** A list in the repository's config replaces the plugin's default
   list, so a new template entry has no effect until the list has it. Add each reported entry
   to the end of its list if it applies to this repository. Init removes gated commands and
   test paths that do not apply: leave out what was removed on purpose. Keep every existing
   entry and value, `verify` included. A project without high_risk_paths has none: ask
   the user before adding the list, because edits under each pattern then need a high-risk
   plan. Check high_risk_paths against this project's critical
   paths and suggest isolated integration, recovery or mutation checks for high_risk_verify
   only when the project supports them.
3. **REVIEW.md.** Add each missing section from [review-template.md](review-template.md),
   adapted to the stack. Move a Security row out of the passes table into the *Security*
   section. A section that exists under another name stays as it is. Keep the repository's
   own passes, rules, paths and severity definitions word for word; if one contradicts the
   template, keep it and tell the user.
4. **Ask before writing.** Show the user each file's proposed change as a diff, and write only
   what they accept. For protected paths Claude Code asks to confirm the edit and
   Codex denies it, so in Codex give the user the exact text to apply instead.
5. **Report** what changed and what stayed as it was, and remind the user to commit.
