## Why

A red E2E result today is answered ad hoc: someone reads the trace, guesses
"flaky", reruns, or patches the test until it goes green. There is no shared
procedure that decides *whether the failure is the test's fault* before work is
spent, and no standard proof that a test-side fix actually removed the failure.
`ai-triage-v4` classifies nightly failures automatically, and
`wb:debug-e2e-test` fixes tests locally, but neither roots the failure against
the deployed product source, reproduces it in CI, and ships a self-validated PR
with before/after evidence. PR #2460 (destination-profile apply race) showed the
full manual loop works; this change makes it a repeatable skill.

## What Changes

- New **global** (user-level) skill `validate-e2e-failure` under `~/.claude/skills/`, invoked as
  `/validate-e2e-failure <input>`, where input is a pasted failure trace, a GH
  Actions run URL, an RP launch URL, a triage issue, or `nodeid` + tenant.
- **Phase 1 — verdict.** Catch the failure (trace, screenshot, trace.zip, nightly
  history), root it against the test → page object → owning product source at
  the deployed version, optionally reproduce via `run-any-tenant.yml`, and emit
  a verdict: `VALID` (test-side defect), `NOT_VALID_PRODUCT`, `NOT_VALID_ENV`,
  `FLAKY` (false alert), or `INCONCLUSIVE`, with confidence, next step, and a
  short summary. Phase 1 stops and waits for the user.
- **Phase 2 — fix + self-validate** (only for `VALID`, only after user
  confirmation). Fix in a vanguard worktree, open a **draft** PR, dispatch
  `run-any-tenant.yml` on the PR branch and a `main` baseline on the same
  tenant with `--count=N`, write results back into the PR body, mark ready on
  pass, and emit a summary table (issue, root cause, fix logic, PR,
  before/after runs, proof).
- Reference fixtures inside the skill: PR #2460 as a `VALID` intermittent
  race sample; the GRE `wait_for_mounted` 120s timeout as a `NOT_VALID_ENV`
  sample.

## Capabilities

### New Capabilities
- `e2e-failure-verdict`: Phase 1 — input intake, failure-stage triage, source
  rooting against deployed version, reproduce rules, verdict taxonomy and report.
- `e2e-failure-fix-validation`: Phase 2 — gated fix, draft PR, CI
  self-validation (N selection, same-tenant baseline), PR write-back, summary
  table.

### Modified Capabilities
<!-- none -->

## Impact

- New files only in the `~/.claude` config repo: `skills/validate-e2e-failure/`
  (SKILL.md, references, `scripts/e2e_evidence.py`). Nothing lands in vanguard;
  no library, test, or workflow changes there.
- Consumes existing workflows `run-any-tenant.yml` (dispatch via `gh workflow
  run --ref`) and nightly junit artifacts; reads source repos `netSkope/webui2`
  (default branch `master`) and MF repos (e.g. `mf-inlineswg`, `mf-cfw`).
- Spends CI minutes and leases a tenant per reproduce/validate run; outward
  actions (dispatch, PR create, mark ready) happen only after a user gate.
