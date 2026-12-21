## SDLC with the `ai-sdlc` plugin

Every change follows: **Intent → Spec → Plan → Build → Verify → Review → Maintain**.
Artifacts live in `docs/sdlc/<feature>/` (intent.md, spec.md, plan.md, progress.md, approvals.json).

- Production code needs an approved `plan.md`. Use `apply_patch` for file edits;
  never bypass a gate through another tool or shell script.
- Only the user approves a stage. Show the current draft first. Use a standalone
  `sdlc approve <stage>` message or a fresh card action. Plan mode acceptance does
  not approve `plan.md`. Never send guarded actions yourself.
- A change with no new behaviour (typo, copy, comment, config value) may use
  `sdlc trivial` if the user types it. New behaviour starts with intent.
- A plan change needs a fresh `sdlc approve plan`. Keep progress in `progress.md`.
- Definition of Done: `<test>`, `<lint>`, `<typecheck>` pass with observed output.
- Run `sdlc baseline` before edits. For fixes add a regression, run `sdlc reproduce --expect 'assertion'`
  and `sdlc lock-tests` before changing production code. Record verified steps with `sdlc step N`.
- Follow required test design and review passes. Require `sdlc readiness` before publishing.
- Repeated mistakes become a concise correction in these instructions.
- Use the absolute CLI in `[SDLC CLI]` and append its exact `--session ID` to all session commands.
  Run `sdlc verify --session ID` before handover.
- If the context is missing, report that enforcement is unconfirmed. Check `sdlc doctor`
  in the same client. Do not edit trust. Cloud orchestration has no local command hooks.
- Give the user a proposed diff for protected files. Leave gated deploys to the user.
- Reviews and audits report findings by default. Require explicit permission to edit,
  commit, push or publish. Create a draft PR only on request.
- Keep routine updates short. Use `ai-sdlc:status` on request or at human decisions.
  On `[SDLC widget]`, append a compact inline snapshot to the final Desktop reply.
  Use `sdlc panel` only for an explicit live browser request. Never open tabs automatically.
  Use `chat --session ID --text` in terminals. Keep HTML fragments out of Git.

## Commands

- Build: `<build>`
- Test: `<test>`
- Lint: `<lint>`
- Type check: `<typecheck>`
