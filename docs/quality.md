# Quality checks in Claude Code and Codex

Version 0.17.2 uses the same local Python policy in both clients. Install the updated
plugin and review the changed hooks in the target client. Run the init skill in update
mode in existing projects. Keep Git history available and ignore the local .sdlc folder.
In chat the user sends approvals and outcome commands. In the shell the agent uses the
absolute CLI and exact session ID supplied by the prompt hook.

## Plan the checks

Trace the current entry point, callers, dependencies, deployed data and behavior that
must survive the change. Cite evidence. Separate hypotheses from confirmed causes.
Give every outcome an ID such as AC1 in the specification's Acceptance criteria section.
For each outcome consider a normal example, a boundary, a failed dependency, invalid
input, a general invariant and a regression. Include only relevant cases.

| Risk in plan front matter | Process |
|---|---|
| low | Small, reversible change. The user can skip the spec with a reason. Design review is optional. |
| normal (default) | Standard spec and advisory design review. Set test_review to required for cross-system behavior, ambiguous outcomes and complex calculations. |
| high | Approved spec, ready plan design verdict, independent test design before production edits and fresh counterexample review before publication. Include integration and rollback checks. |

An elevated approval level or a planned file matching high_risk_paths raises the level to
high. Unknown risk values also take the high-risk path. The list is empty until the project
sets it. The init template suggests patterns for common auth, payment, migration,
infrastructure and OpenAPI paths. Adapt them to the modules that are critical in this
repository and classify semantic changes such as data deletion explicitly. A broad glob in
a normal plan does not authorize edits to a critical path. If the spec was already skipped,
the user can send `sdlc require spec` to reopen it. The prior plan approval is cleared.
For high-risk plans the design pass is required even with design_review set to off.

In sdlc.config.json put safe, noninteractive commands in verify. Optionally add integration
tests, a local rollback rehearsal or a mutation test runner to high_risk_verify. These
commands run after the regular checks on high-risk work, including baseline and Stop.
Use isolated fixtures. Never point them at production. A mutation test makes a plausible
mistake in a disposable copy and checks that a test fails. For example, replacing a
list-length divisor with 2 should fail on a three-element input.

## Minimal plan example

```markdown
---
feature: fix-mean
risk: normal
approval_level: routine
test_review: required
---
## Files affected
| File | Change | Why |
|------|--------|-----|
| tests/test_mathx.py | modify | Reproduce and cover edge cases |
| app/mathx.py | modify | Correct the denominator |

## Work sequence
1. [ ] Reproduce the wrong result — verify: reproduce
2. [ ] Lock the tests — verify: lock-tests
3. [ ] Correct the divisor — verify: python3 -m unittest discover

## Risks
Integration: run the caller with a three-element list and expect its mean.
Rollback: restore the previous package in a disposable environment and smoke-test its CLI.

## Validation
| Acceptance criterion | Test(s) |
|----------------------|---------|
| AC1 non-empty list | tests/test_mathx.py::test_two_values tests/test_mathx.py::test_three_values |
| AC2 empty input | tests/test_mathx.py::test_empty |
```

Keep the section names and numbered checkboxes. Mark the two pre-fix steps of a bug fix
with `verify: reproduce` and `verify: lock-tests`. Only these steps take the `--reproduced`
and `--locked` flags. When the user skips the spec, define
the numbered outcomes in the plan's Validation table. Column two needs a repository-relative
test file matched by test_paths. A simple optional selector after `::` must occur in that
file. The mapping is a structural check. The reviewer determines whether the test
actually ran and asserted the behavior. Commands in Markdown are never executed by hooks.

## Collect evidence

Use the following sequence for the example above. Substitute the current session ID
and run each command at the indicated point in the implementation.

```bash
sdlc baseline --session ID
# Obtain the independent test design verdict if required. Add the regression tests.
sdlc reproduce --expect '2.0 != 3' --session ID
sdlc step 1 --reproduced --session ID
sdlc lock-tests --session ID
sdlc step 2 --locked --session ID
# Implement the fix.
sdlc step 3 --session ID
sdlc verify --force --session ID
# After authorized commits and independent reviews
sdlc readiness --session ID --json
```

Baseline records existing failures and exits nonzero when checks fail. Investigate them.
Resuming the same approved plan reuses its initial result, including a failed baseline.
Changing the plan requires a new baseline. Run it before recording steps.
For bugfixes and incidents the reproduction must change a test and leave production inputs
unchanged. Supply a distinctive, non-secret assertion fragment from the last 60 lines
of the failing check. Baseline and reproduce run every configured command, so a check that
was already red cannot hide the regression test. The fragment must be new: a line the same
command already printed at baseline does not count. A timeout or a passing check cannot
establish a reproduction. Inspect the failure to confirm the cause. The test lock is
shared by this checkout. Only a user can unlock tests. Changed regression tests require
fresh evidence against the original behavior.

A reproduction belongs to the approved intent and to the tests it ran. It stays valid when
the plan is approved again and when CLAUDE.md, AGENTS.md, REVIEW.md or the configuration
change, because the original behavior cannot be reproduced once the fix exists. After a
new plan approval run baseline and record the steps again. `--reproduced` and `--locked`
are accepted after the fix while the proven tests are unchanged. Review verdicts and the
last verification still follow those policy files. Run them again after such a change.

Until the fix changes production code, the red run is the expected state. `sdlc verify`
reports the open reproduction without running the checks. Stop does not hold the turn and
the run does not count as a failed attempt. Use `--force` to see the output again.

For regular features run baseline before edits and use `sdlc step N --session ID` for
each passing increment. Each step runs or reuses the configured checks. It appends a
plan-specific entry to progress.md and keeps local evidence. Manual checkboxes alone
cannot satisfy local readiness. Recheck steps after changing requirements or the plan.
`sdlc state` reports the logged steps that do not count as `to_record`: they were recorded for
an earlier approval of the plan or written by hand. The Claude bar offers `Record steps` for
them. Local evidence does not transfer across clones or worktrees.

Two consecutive matching failures trigger independent diagnosis. The signature uses
the command index, exit code and normalized test or error lines. It ignores timing and
common line-number changes. It is a heuristic. Changed code can still be checked for
recovery. Another identical failure does not start another automatic repair loop.
The CLI can always run verification explicitly.

## Work on the feature's branch

The first `sdlc step N` ties the feature to the checked-out branch. A detached HEAD, a branch
from `protected_branches` and the default branch are never recorded. When the checkout later
lacks the commits of that branch, the bar shows `wrong branch`. The status line and the output
of `baseline`, `reproduce`, `step`, `verify` and `Stop` warn that the checks describe other
code. This is a warning, not a gate: a step recorded there still counts. Publication still
needs a current verification and changes inside *Files affected*.

A branch that contains the feature's commits gives no warning, for example a branch stacked on
it or one it was merged into. The warning also ends when the feature's branch is deleted or
renamed. When the work moved to another branch, check that branch out and run
`sdlc branch --session ID`.

## Publication and CI

`sdlc readiness --session ID` reports unmet conditions and exits 1 when blocked.
It checks approval hashes, baseline, step evidence, AC mappings, current verification,
applicable regression and review evidence, scope, tracked artifacts and a clean feature
branch. Scope uses the Git diff including untracked files and deletions. The project's
ungated documentation, local state and SDLC artifacts are excluded. Both clients
check readiness before recognized gh/glab and forge MCP creation calls. The user must
still request publication. The check is local and cannot cover arbitrary scripts or
clients without trusted hooks. Normal feature-branch pushes retain their existing policy.

Readiness is the one decision. The hooks, the CLI, both interfaces and CI read the same
result. Its `status` says how the result was reached, and `ready` is false only for `blocked`.

| Status | Meaning |
|---|---|
| `ready` | Every required check passed. |
| `blocked` | A required condition is unmet. `issues` lists each one. |
| `unverified` | The checks passed, but no commands are configured to supply evidence. |
| `legacy` | The checks of the plan's earlier approval passed. |
| `not_applicable` | This session has no planned feature to check. |

Every interface prints this status: the SDLC bar in Claude Code, the Codex card, widget
and panel. Only `ready` is a full pass. `unverified` and `legacy` allow publication with
fewer checks and are shown under their own names. The step count is also shared. With
command evidence a step counts only when its entry carries the result the step declares.

A session has nothing to check in two cases: no feature is open, or fast-track is on and
no feature of the session is in build. A fast-track or documentation change can then be
published. When features are open and the session has selected none, publication is
blocked until the user types `sdlc feature <slug>` or `sdlc trivial`. End fast-track before
publishing a feature that is in build. Only calls that open a request are checked. Review
and comment tools pass, and so does a `save` call that names an existing request. Such a
call is also not recorded as the feature's request.

A reviewer's verdict counts only as the exact final line. A report that states a verdict
in any other spelling, case or formatting is rejected. So is a report with another line
that consists of a verdict, in any formatting or after a label such as `Verdict:`: that
line can say the opposite of the final one. Claude Code returns the report to the reviewer
once to correct it. In both clients the rejected report voids the verdict it would
have replaced, because it may be the newer `CHANGES REQUIRED`. The audit log gets a
`review-rejected` event. Run the review again. In Codex a design report must also name its
artifact on the second line, exactly as `Artifact: <path>`. A design report that names only
another artifact is ignored. Markdown or spaces around the path do not make it another
artifact: such a report is about this artifact, and its wrong form voids the earlier verdict.

Both clients record the state each reviewer starts from, at `SubagentStart`. A report on an
earlier state is ignored and logged as `review-stale`: it neither approves the current state
nor voids a newer verdict. Claude Code also shows a notice. Run the review again. Claude
Code applies this rule to both ways a report arrives: `SubagentStop`, and the
`SubagentHandback` call of auto mode. The start record stays for seven days, so the same
report delivered again is judged against the same state. Version
0.17.2 adds this hook to Claude Code, so review the changed hooks after the update.

The commands of a feature are `verify` plus, for high risk, `high_risk_verify`. A high-risk
feature therefore has command evidence even when `verify` is empty. With no commands at all
baseline, verification and reproduction are not required, and `sdlc step N` records the
step as unverified. Every step must still be recorded, locally and in CI.

A plan approved before 0.17.2 keeps the earlier local checks: current verification, both
reviews, a clean feature branch and tracked artifacts. Its bug fix needs no recorded
reproduction. The user types `sdlc approve plan` to adopt the current checks. This works
for the unchanged plan. Adopt them before the fix: a reproduction cannot be recorded once
production code has changed. Any later plan approval adopts them as well.

A high-risk plan needs a current plan design review for this approval. Run the plan design
review on the approved plan first. SDLC records it while the plan waits to adopt the
current checks.

In a pull request job use a trusted installation of the CLI, a full checkout and an
explicit feature slug and target ref. Run the repository's tests separately.

```bash
sdlc readiness --ci --feature "$FEATURE_SLUG" --base "origin/$BASE_BRANCH" --json
```

This mode checks the portable contract against the merge base. It reads approvals,
numbered progress for the approved plan, test mappings, risk and scope. Each progress
entry must carry the result its step declares: `reproduced` and `locked` only for the
steps marked that way, `verified` for the others. CI has no earlier rules to fall back
on. For a plan approved before 0.17.2 and for a project without commands it still
requires numbered steps, a complete progress log and changes inside *Files affected*. It cannot
attest private reviewer events, authenticate the approval author, or prove that
commands ran locally. Require test jobs and human review in branch protection.

## Measure changes

`sdlc metrics` summarizes this checkout's audit log. Add `--version 0.17.2` for events
from one plugin version. A person can report a result even after closing the feature.

```text
sdlc outcome fix-mean ci-fail
sdlc outcome fix-mean false-ready
sdlc outcome fix-mean success 1.25
```

| Field | Meaning |
|---|---|
| first_pass_rate | Fraction of features whose first recorded verification passed. Baseline and expected reproduction failures are separate. |
| ci_first_pass_rate | Fraction of features whose first reported CI run passed. The first `ci-pass` or `ci-fail` per feature counts. |
| rework_cycles | Failed verification sequences followed by a pass. |
| escaped_defects | Distinct features with a human-reported escaped defect. |
| false_ready_rate | Fraction of features with reported outcomes ever labeled false-ready. |
| cost_per_success_usd | Average known total cost of features whose latest reported outcome is success. |

Use `escaped` for a defect found after delivery. Costs are optional totals in USD.
Missing measurements are null. These metrics reflect local verification and human
reports. Use the actual first CI result for the feature. CI reports do not replace
success or defect reports. Compare equivalent samples with the
same model and budget. Keep offline checks separate from live agent runs.
