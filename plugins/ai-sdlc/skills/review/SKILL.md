---
name: review
description: "Independent SDLC code and security review. Use in an enabled repository for a review request or after verification. Report findings by default. Publish a draft pull request only when explicitly requested."
---

# Stage 5 - Independent review

**Review only by default.** Inspect the current diff and report findings. A request to review,
including a pre-PR review, does not authorize edits, commits, pushes or publication.
If the user also authorizes fixes, apply steps 3–4 within the approved plan. A request to
open a PR or the explicit `pr` argument authorizes step 5. Never infer permission to merge.

In both clients use the absolute CLI path and `--session ID` from `[SDLC CLI]` for `state` and
`verify`. Use the configured artifacts directory. If no hook context is available, report
that automatic checks are unconfirmed. Keep an inspection read-only even with missing checks.

1. **Pre-flight.** Inspect `git status`, the diff against the target branch, and `sdlc state`.
   Report missing or stale verification. For publication require current passing verification,
   a clean feature branch and committed artifacts. With `pr`, reuse current ready verdicts
   only if their findings are available. Otherwise run the reviews first.
2. **Independent reviews.** Record the commit with `git rev-parse HEAD`. Launch fresh read-only reviewers
   in parallel for all required checks. Give each the feature slug, base branch and artifact paths.
   Keep the code, requirements and review policy unchanged until all reviewers return.
   - **Code review.** In Claude Code, the `sdlc-reviewer` subagent. In Codex, a fresh
     read-only subagent with the [reviewer procedure](../../agents/sdlc-reviewer.md); its
     first output line must be `SDLC REVIEW: <slug>`.
   - **Security review.** In Claude Code, the `sdlc-security-reviewer` subagent. In Codex, a
     fresh read-only subagent with the
     [security procedure](../../agents/sdlc-security-reviewer.md); its first output line
     must be `SDLC SECURITY REVIEW: <slug>`.

   - **Test review.** When test_review_required is true also launch a fresh read-only
     sdlc-test-reviewer in review mode. In Codex give it the
     [test procedure](../../agents/sdlc-test-reviewer.md). Require
     `SDLC TEST REVIEW: <slug>` first. Check the current test_review verdict. Include its
     counterexamples in triage and repeat this review after fixes. A missing reviewer
     remains outstanding. For critical logic run the project's mutation tests in an
     isolated checkout when available. Record surviving mutations or missing tooling.

   In Codex, require the exact marker on line one of each report. In Claude Code, only the
   test review starts with a marker. In both, require an exact final line of `READY FOR HUMAN REVIEW`
   or `CHANGES REQUIRED`, without formatting or punctuation, and no other line that consists
   of a verdict. Claude Code returns a report
   with another verdict form or a second verdict line to its reviewer once. A rejected report voids the earlier
   verdict of that review, in any spelling of the verdict: run the review again. A report is
   not recorded when the code or the documents changed while its reviewer ran. Do not edit
   them during a review, and run the review again after such a change. Check the recorded results against `state`. Report unpaired,
   stale or unavailable reviews as outstanding. Never label self-review as independent.
   Quote all required verdicts and list findings by severity with file and line evidence.
   **Stop here for a review-only request.** For an explicit PR request without permission
   to fix issues, report any required changes and wait. Proceed to step 5 when ready.
3. **Triage findings** from all reviews. Fix every Blocker. Fix every Major or justify it
   in the PR. Minor findings are optional. When a finding names a defect class, fix every
   instance it lists. Do not widen the change to fix a Pre-existing finding: list it in the
   PR as a follow-up, and tell the user if it is severe.
   A reviewer's note about a defect in code this change adds is a finding, even when the
   reviewer calls it out of scope, and you fix it in code. A documented limitation is not a
   fix: it is allowed only for a Major that the user accepts and the PR justifies, and when
   you give the user options, recommend the fix.
   You wrote the code, so your wish to dispute a finding is not evidence. Dispute a finding,
   or justify a Major, only with something the reviewer could have read: a file and line, a
   test, or a decision recorded in `spec.md` or `plan.md`. When the evidence is outside the
   repository (a team convention, a decision made in a call), do not decide alone: ask the
   user. Give their answer to the repeat review with the finding and put it in the PR; if it
   is a standing team rule, propose adding it to `REVIEW.md`. Do not lower a finding's
   severity: dispute the finding instead.
4. **Repeat review after authorized fixes.** Re-run verification. Commit only when
   authorized and note the new commit. Launch
   all required reviewers once more, the same way as in step 2. Give each the commit the previous
   review read and its earlier findings with what you did about each. Each reads only
   `git diff <that commit>` (and `git status` for new files), checks each fix and reports
   new defects in that diff. It reports an earlier finding again only if its fix does not
   hold. If a Blocker is still open after that, report it to the user instead of opening
   the PR.
5. **Publish only on explicit request.** In both clients run `sdlc readiness --session ID`
   with the exact ID and absolute path from [SDLC CLI] before pushing or opening a PR.
   Stop and report every unmet check on failure. Never infer authorization from a pass.
   Read its status. `ready` is the only full pass. For `unverified` (no commands ran) or
   `legacy` (the plan follows the earlier checks) tell the user which checks did not run
   and wait for their confirmation. `not applicable` means no planned feature is checked.
   Re-read the current session state. Require a current verification pass when commands
   are configured, current ready verdicts for all required reviews, a clean feature branch, and the
   intended target. If checks are missing, report exactly what remains. Push only the
   feature branch. Open a draft by default with `gh pr create --draft`, `glab mr create --draft`
   or the forge's draft option. If draft creation is unavailable, report it. The plugin
   records the PR URL from its output. The description contains:
   - links to `intent.md`, `spec.md`, `plan.md`;
   - summary of changes and any deviations from the plan;
   - acceptance criteria mapped to tests and relevant verification excerpts with secrets removed;
   - review outcome: all required verdicts, justified Majors, and Pre-existing findings
     as follow-ups;
   - risks, rollback, and what needs human attention (the risky files/decisions).
   Protected pushes and deploys ask in Claude Code. In Codex they are denied; the user
   must run them outside the agent.
6. **Human gate.** Leave merging to the repository's approval process.
7. **Close the loop.** Propose recurring findings as instruction changes. In Codex,
   provide a diff for protected files. Once the PR exists, the user closes the feature
   with the *Close feature* action or `sdlc done`.
