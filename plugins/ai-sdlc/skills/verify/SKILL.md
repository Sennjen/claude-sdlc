---
name: verify
description: "SDLC stage 4 (Test) - test-first bug fixes, locked tests, and a Definition of Done backed by real command output. Only in repositories where the SDLC is enabled (prompts carry an [SDLC] status line): use before reporting any coding task complete, when fixing a bug, or when tests, lint, typecheck or build fail."
---

# Stage 4 - Verify your own work

Use the project's configured checks and report observed results. In Codex, run the
absolute CLI from `[SDLC CLI]` as `sdlc verify --session ID` with that exact session ID.
This records the checked inputs. Stop reuses a current pass. If the command reports a
cached pass and you need the original output, use `--force`. Without a trusted session,
report the limitation and run the project's checks directly when authorized. Never invent
an ID. In Claude Code run the project's commands directly as before.

## Definition of Done
1. Check every command listed under `verify` in `sdlc.config.json`. Include pass counts
   and a short relevant output excerpt. Omit credentials and personal data. Report an
   empty list or invalid configuration as a gap.
2. Every acceptance criterion from `spec.md` has at least one test that exercises it;
   list the mapping AC → test.
3. For UI changes, verify visually: run the app and take a screenshot (browser or
   simulator tools), compare with the spec's UX description.
4. If the change adds network requests, count the requests per user flow and compare them
   with the spec's request budget. Without a budget, report the missing budget as a gap: a
   measured count alone is not a pass.
5. Report failures honestly with their output, and claim only what a command you ran
   showed; name anything left unverified.

## Bug fix flow (test-first)
1. Write a test that reproduces the bug. Run it and confirm it **fails for the right reason**.
2. Run `sdlc lock-tests`. From now on hooks block edits to test files.
3. Fix the production code until the test passes. Do not weaken, skip or delete tests.
4. If the test itself is wrong, or a review finds cases that need new tests, explain why
   and ask the user to type `sdlc unlock tests`. In Claude Code, the SDLC bar may also offer
   the `request_test_unlock` tool; use it only if it is present. Then wait.

## When checks fail
After two failed attempts at the same error, stop and report what you tried instead of
looping.
