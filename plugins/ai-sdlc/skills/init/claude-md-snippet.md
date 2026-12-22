## SDLC (enforced by the `ai-sdlc` plugin)

Every change follows: **Intent → Spec → Plan → Build → Verify → Review → Maintain**.
Artifacts live in `docs/sdlc/<feature>/` (intent.md, spec.md, plan.md, progress.md, approvals.json).

- No production code without an approved `plan.md`. Hooks block it; never work around them
  (no `sed -i`, redirects or patches to bypass the gate). Make file changes with Edit/Write.
- Only the user approves a stage, by typing `sdlc approve <stage>`. Never claim an approval.
- A change with no new behaviour (typo, copy, comment, config value)? Ask the user to type
  `sdlc trivial`. A new option, flag or rule is a feature, however small: start with intent.
- Need to deviate from the plan? Stop, update `plan.md`, ask for re-approval.
- Definition of Done: `<test>`, `<lint>`, `<typecheck>` pass and their output is shown.
- Use the CLI path and exact --session ID from [SDLC CLI] for session commands.
  Run `sdlc baseline` before edits. For fixes add a regression, run `sdlc reproduce --expect 'assertion'`
  and `sdlc lock-tests` before changing production code. Record verified steps with `sdlc step N`.
- Follow required test design and review passes. Require `sdlc readiness` before publishing.
- Claude made the same mistake twice → add the correction to this file.

## Commands

- Build: `<build>`
- Test: `<test>`
- Lint: `<lint>`
- Type check: `<typecheck>`
