---
name: verify
description: "SDLC stage 4 (Test) - test-first bug fixes, locked tests, and a Definition of Done backed by real command output. Only in repositories where the SDLC is enabled (prompts carry an [SDLC] status line): use before reporting any coding task complete, when fixing a bug, or when tests, lint, typecheck or build fail."
---

# Stage 4 - Verify your own work

Use the project's configured checks and report observed results. In both clients run the
absolute CLI from `[SDLC CLI]` as `sdlc verify --session ID` with that exact session ID.
This records the checked inputs. Stop reuses a current pass. If the command reports a
cached pass and you need the original output, use `--force`. Without a trusted session,
report the limitation and run the project's checks directly when authorized. Never invent
an ID. Append the same --session ID to baseline, reproduce, lock-tests, step and readiness.

## Definition of Done
1. Check every command listed under `verify` in `sdlc.config.json`. Include pass counts
   and a short relevant output excerpt. Omit credentials and personal data. Report an
   empty list or invalid configuration as a gap. Without verify commands the CLI collects no
   evidence: `sdlc step N` records the step as unverified. Run the project's checks yourself.
2. Map each AC to the exact test and observed outcome. When the spec was skipped use
   the plan's numbered outcomes and intent constraints. Check that the test actually ran.
   Challenge the solution with unseen input, a boundary and a failure path where applicable.
   Inspect the original behavior for regressions. A test file path alone proves no behavior.
3. For UI changes, verify visually: run the app and take a screenshot (browser or
   simulator tools), compare with the spec's UX description.
4. If the change adds network requests, count the requests per user flow and compare them
   with the spec's request budget. Without a budget, report the missing budget as a gap: a
   measured count alone is not a pass.
5. Report failures honestly with their output, and claim only what a command you ran
   showed; name anything left unverified.
6. For high risk inspect high_risk_verify in the config. Run integration and recovery
   checks in an isolated environment, including data compatibility before and after the
   change. Inspect mutation testing results for critical logic when supported. Give
   observed outcomes to the independent test reviewer. Never test a rollback on live
   infrastructure. Report missing facilities and unresolved risks.

## Bug fix flow (test-first)
1. For a bugfix or incident run `sdlc baseline` before edits. Capture the trigger, observed
   output, expected output and root cause. Write a regression test. Run it and check the
   assertion failed for the expected reason. Run `sdlc reproduce --expect 'specific assertion'`
   using a distinctive non-secret fragment of that failure. It reruns every configured check.
   A setup failure or a failure the baseline already showed is invalid. For a plan step marked
   `verify: reproduce` record `sdlc step N --reproduced`.
2. Run `sdlc lock-tests`. For a plan step marked `verify: lock-tests` record `sdlc step N --locked`.
   Until production code changes, `sdlc verify` reports the open reproduction instead of a failure.
3. Fix production code and rerun the same checks with `sdlc verify`. Do not weaken,
   skip or delete tests. Only record a completed fix with a passing `sdlc step N`.
4. If the test itself is wrong, or a review finds cases that need new tests, explain why
   and ask the user to type `sdlc unlock tests`. In Claude Code, the SDLC bar may also offer
   the `request_test_unlock` tool; use it only if it is present. Then wait.

## When checks fail
Before another edit, record the observed failure, root cause hypothesis, evidence,
proposed change and predicted result. Compare the actual result with the prediction.
After two failures of the same check and error, pause automatic fixes. In Claude Code
launch sdlc-diagnostician. In Codex give a fresh read-only subagent the
[diagnostic procedure](../../agents/sdlc-diagnostician.md). Supply sanitized failure
details and both hypotheses. Report its findings and test the distinguishing prediction
before a focused correction. If unavailable, report the gap and stop guessing. A changed
comment does not reset the count. A different failure or a pass starts a new sequence.
