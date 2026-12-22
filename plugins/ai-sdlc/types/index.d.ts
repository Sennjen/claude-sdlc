export type Stage = 'intent' | 'spec' | 'plan'

export type StageState = 'missing' | 'draft' | 'approved' | 'stale' | 'skipped'

export type StageInfo = {
  state: StageState
  path: string
  sha256: string | null
  approved_sha256: string | null
  by: string | null
  at: string | null
  reason: string | null
}

export type FeatureInfo = {
  slug: string
  stage: Stage | 'build'
  stage_state: StageState | null
  done: boolean
}

export type VerifyRun = { ok: boolean; at: string | null; report: string | null }

/** A reviewer's last verdict for the active feature (sdlc-reviewer for `review`,
 *  sdlc-security-reviewer for `security`); `current` while the code, approvals and review policy match.
 *  For `design`, while the document it read is unchanged. */
export type ReviewInfo = { verdict: 'ready' | 'changes'; at: string | null; current: boolean }

/** The PR (or MR) the agent opened for the active feature. */
export type PrInfo = { url: string; at: string | null }

/** What `sdlc.py cli state --session <id>` prints. */
export type SdlcState =
  | { enabled: false }
  | {
      enabled: true
      root: string
      active: string | null
      stage: Stage | 'build' | null
      stage_state: StageState | null
      stage_label: string | null
      next_skill: string | null
      code_gate: 'open' | 'closed'
      artifact: string | null
      stages: Partial<Record<Stage, StageInfo>>
      features: FeatureInfo[]
      tests_locked: boolean
      fasttrack: { by: string; at: string; reason: string } | null
      verify: { commands: string[]; last: VerifyRun | null; current?: boolean; diagnosis_required?: boolean }
      /** `design_review` in sdlc.config.json: whether the bar offers the design review. */
      design_review: 'advisory' | 'off' | 'required'
      /** sdlc-design-reviewer's last verdict on the spec or plan that waits for approval;
       *  `current` while the artifact, upstream requirements and policy match. */
      design: ReviewInfo | null
      progress?: { done: number; total: number }
      /** Plan steps progress.md marks done that do not count: logged for an earlier approval of
       *  the plan (`reapproved`), or written by hand. */
      to_record?: { count: number; reapproved: boolean } | null
      /** Set while the checkout lacks the commits of the branch the feature is built on: checks
       *  run here describe other code. */
      off_branch?: { feature: string; current: string } | null
      readiness?: {
        ready: boolean
        /** How the decision was reached. `ready` is false only for `blocked`. */
        status?: 'ready' | 'blocked' | 'unverified' | 'legacy' | 'not_applicable'
        issues: string[]
        checks: Record<string, boolean>
        notes?: string[]
      }
      risk?: 'low' | 'normal' | 'high' | null
      test_review_required?: boolean
      test_design?: ReviewInfo | null
      test_review?: ReviewInfo | null
      review: ReviewInfo | null
      security: ReviewInfo | null
      pr: PrInfo | null
      done?: boolean
    }

/** An artifact as it was on screen when the person pressed Approve. */
export type Approval = { stage: Stage; path: string; sha256: string }

/** Feature files beside the stage artifacts that `state` does not report, and the build's
 *  progress: plan steps done (marked in progress.md) of the plan's total. */
export type ExtraFiles = { progress: boolean; approvals: boolean; steps: { done: number; total: number } }

declare module 'claude-code' {
  interface PluginState {
    'ai-sdlc': {
      state: SdlcState | null
      error: string | null
      busy: boolean
      files: ExtraFiles
      /** Whether `SDLC` in the footer unfolded the band into the details. */
      details: boolean
      /** Whether the person hid the band with its ×; a new stage or status shows it again. */
      hidden: boolean
      /** Claude asked (request_test_unlock) for the locked tests to be unlocked, and why. */
      unlockRequest: { reason: string } | null
    }
  }
}
