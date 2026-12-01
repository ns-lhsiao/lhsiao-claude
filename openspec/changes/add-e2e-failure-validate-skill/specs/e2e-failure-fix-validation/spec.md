## ADDED Requirements

### Requirement: Phase 2 entry gate
The skill SHALL enter Phase 2 only when the Phase 1 verdict is `VALID` and the
user has explicitly confirmed.

#### Scenario: Non-VALID verdict
- **WHEN** the Phase 1 verdict is anything other than `VALID`
- **THEN** the skill does not offer or start Phase 2

### Requirement: Fix in an isolated worktree under repo rules
The skill SHALL create a vanguard worktree `../vanguard-<slug>` on branch
`pr/<TICKET>/<slug>` or `pr/<slug>` before editing, SHALL apply fixes using
existing shared UI ops and `wb:debug-e2e-test` fix patterns, and SHALL pass
`ruff check`, `ruff format --check`, `mypy src/`, and `pytest --collect-only`
on touched tests before pushing.

#### Scenario: Quality gate fails
- **WHEN** any pre-push check fails
- **THEN** the skill fixes and re-runs the checks and does not push until all pass

### Requirement: Assertion strength must not decrease
The fix SHALL NOT widen timeouts as the remedy, remove or soften assertions,
or add `known_bug`, `skip`, `xfail`, `flaky`, `smoke`, or `pdv` markers. The
Phase 2 report SHALL contain an "assertion strength" row stating tightened or
unchanged, with justification.

#### Scenario: Candidate fix only raises a timeout
- **WHEN** the only change that turns the test green is a larger timeout
- **THEN** the skill rejects that fix and reports the case back to the user

### Requirement: Draft PR with pending validation section
The skill SHALL open the PR as a draft with a Conventional Commits title and a
body containing root cause (with source citations), fix logic, and a
`## Validation` section marked pending.

#### Scenario: PR created
- **WHEN** the fix is pushed
- **THEN** a draft PR exists and its URL is recorded for the report

### Requirement: Same-tenant before/after CI validation
After user confirmation, the skill SHALL dispatch `run-any-tenant.yml` twice on
the same tenant with identical `-k <test> --count=N` args: once on `--ref main`
(baseline) and once on `--ref <PR branch>`, with N chosen as in Phase 1. A run
SHALL count as a pass only if junit shows the nodeid executed exactly N times
with N passes; cancelled, skipped, guard-blocked, or zero-collected runs SHALL
be reported as `INCONCLUSIVE`.

#### Scenario: Fix proven
- **WHEN** baseline shows at least one failure and the PR branch shows N/N passes
- **THEN** the proof is "same-tenant revert-proof"

#### Scenario: Baseline green by chance
- **WHEN** the failure is intermittent and the baseline also passes N/N
- **THEN** the proof falls back to nightly history plus a code-level argument and is labeled weaker

#### Scenario: Low failure rate
- **WHEN** `p` < 0.10 so N capped at 10 cannot reach 95% confidence
- **THEN** the report labels the proof "statistical-weak" and requires a code-level argument that the race window is removed

### Requirement: Write results back and mark ready
The skill SHALL replace the PR's pending `## Validation` section with a result
table (ref, run URL, executed/passed counts) and SHALL run `gh pr ready` only
after the validation passes and the user confirms.

#### Scenario: Validation fails on PR branch
- **WHEN** the PR-branch run has any failure
- **THEN** the PR stays draft, the result is written back, and the skill returns to diagnosis

### Requirement: Phase 2 summary table
The skill SHALL end Phase 2 with a table containing: issue (test nodeid +
original failure link), root cause (citations), fix logic, PR URL, before run,
after run, assertion strength, and proof type.

#### Scenario: Completed Phase 2
- **WHEN** validation passes and the PR is ready
- **THEN** the summary table is printed with every row filled
