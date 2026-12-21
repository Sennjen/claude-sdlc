---
feature: <slug>
spec: ./spec.md
approval_level: routine  # routine | elevated
risk: normal  # low | normal | high
test_review: optional  # optional | required
---

# Plan: <title>

## Approach
<!-- The chosen approach in a few sentences, and the main alternative rejected and why. -->
<!-- If the spec is skipped include the current flow, evidence, impact and preserved behavior here. -->

## Files affected
| File | Change | Why |
|------|--------|-----|
|      | create / modify / delete | |

## Work sequence
1. [ ] <step> — verify: <test or command>
2. [ ] <step> — verify: <test or command>
<!-- Each step: which file, what changes in it, and the decisions it needs already made
     (data shape, signature, error handling, dependency). Use a passing increment per step.
     A bug fix starts with two steps before the first fix, written as
     `<step> — verify: reproduce` and `<step> — verify: lock-tests`.
     Mark parallelisable steps with (parallel). -->

## Risks
| Risk | Impact | Mitigation |
|------|--------|------------|
|      |        |            |

Integration: <!-- high risk: representative end-to-end check and expected outcome -->
Rollback: <!-- how to undo safely and validate recovery in isolation -->

## Validation
| Acceptance criterion | Test(s) |
|----------------------|---------|
| AC1 | tests/test_example.py::test_behavior |
<!-- Use real repository-relative test paths. If the spec was skipped include the
     observable outcome beside each AC number. Cover the intent and its constraints. -->

Commands: <!-- exact test / lint / typecheck / build commands -->
