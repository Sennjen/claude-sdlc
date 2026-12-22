---
name: build
description: "SDLC stage 3b (Build) - implement an approved plan.md step by step with small verified increments. Use after plan approval when implementation starts or continues, including when test design or regression evidence is still required to open the code gate."
---

# Stage 3b - Build against the approved plan

In both clients use the absolute CLI in [SDLC CLI] and append its exact --session ID to
each command below. Report missing context. Never invent a session or approval.

1. **Load context.** Read the intent, plan, spec unless skipped, progress log and repository
   instructions (`AGENTS.md` in Codex, `CLAUDE.md` in Claude Code).
   Create a branch if you are on the default branch (`feat/<slug>` or `fix/<slug>`).
   Run `sdlc baseline` before editing. Report pre-existing failures separately. Inspect
   existing changes and leave unrelated work alone. Confirm the affected callers, risk
   and acceptance criteria. For bugfixes and incidents follow the verify skill's bug fix
   flow immediately, before any production change.
   Read `sdlc state`. When test_review_required is true, before implementation launch
   a fresh read-only test designer with the slug, base and artifact directory. In Claude
   Code use sdlc-test-reviewer. In Codex give the subagent the
   [same procedure](../../agents/sdlc-test-reviewer.md). Use design mode and require
   `SDLC TEST DESIGN: <slug>` first. Check for current ready test_design in state.
   If missing or unsuccessful, report the gap. Amend the plan and seek re-approval if
   needed. Never label your own review independent.
   When the status line warns about a wrong branch, stop and tell the user. Do not switch
   branches yourself in a checkout with other work. Run `sdlc branch` only when the user
   confirms that the feature moved to the current branch.
   When the status line names logged steps that do not count, the plan was approved again or
   the log was written by hand. Run `sdlc baseline`. For each of those steps confirm in the
   code that the current plan step is done, then run `sdlc step N` with the flag the plan
   marks. Do not implement it again. Never write these entries by hand.
2. **Follow the work sequence.** One step at a time:
   - write or update the test for the step first where practical;
   - implement the smallest change that makes it pass;
   - run the step's verification command and read the output;
   - run `sdlc step N` for this approved step. It runs or reuses the configured checks
     and appends the versioned result to progress.md. Record useful observations below it.
     Use --reproduced only for a step the plan marks `verify: reproduce` and --locked only
     for `verify: lock-tests`. Other steps need a passing run. Confirm the
     required behavior yourself. A passing command alone cannot prove it.
   When authorized, commit at meaningful checkpoints and include the feature slug.
3. **Stay inside the plan.** Touch only files listed in *Files affected*. The approved plan is
   the scope, not the chat: when the user asks for more work there, even in the message that
   starts the build, that request does not approve it. Finish the approved steps and leave the
   other files unchanged. Then name the extra work and let the user choose: a separate change,
   or an updated `plan.md` that they re-approve (`sdlc approve plan`).
   If an approved step itself needs another file, a different approach or a new dependency:
   stop, explain why, update `plan.md` and ask the user to re-approve. A hook only warns about
   an edit outside the plan, so do not wait for it to stop you.
4. **Parallelise safely.** Independent steps marked *(parallel)* can go to subagents or
   separate worktree sessions. Give each one the plan step, the files it owns and the
   verification command, and review their diffs before integrating.
5. **Never bypass the gates.** Use `apply_patch` in Codex or Edit/Write in Claude Code.
   Do not bypass a denial via shell redirects, `sed -i`, shell-applied patches or generated
   scripts. Do not touch `docs/sdlc/*/approvals.json` or `.sdlc/`.
6. When all steps are done, continue with the **ai-sdlc:verify** skill, then **ai-sdlc:review**.
