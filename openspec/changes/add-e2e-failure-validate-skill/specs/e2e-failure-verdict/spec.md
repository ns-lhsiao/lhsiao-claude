## ADDED Requirements

### Requirement: Accept multiple failure input forms
The skill SHALL accept a pasted pytest failure trace, a GitHub Actions run URL,
a Report Portal launch URL, a triage GitHub issue, or a `nodeid` plus tenant,
and SHALL resolve each to a test nodeid, failing frame, and (when available)
tenant, stack, product area, and artifacts (screenshot, trace, junit).

#### Scenario: Trace-only input
- **WHEN** the user pastes only a stack trace
- **THEN** the skill extracts the test nodeid and failing frame from the trace
- **AND** marks screenshot/trace artifacts as unavailable in the report

#### Scenario: Run URL input
- **WHEN** the user passes a GitHub Actions run URL
- **THEN** the skill downloads the run's junit and failure artifacts for the target test

### Requirement: Collect failure history
The skill SHALL look up the target nodeid's results in the most recent nightly
runs (up to 10) and record pass/fail per run with commit SHA and run URL, and
SHALL compute failure rate `p` from those results.

#### Scenario: Intermittent on same commit
- **WHEN** history shows both red and green for the same vanguard commit
- **THEN** the report flags the failure as intermittent and lists the run URLs

#### Scenario: Red run on a broadly red night
- **WHEN** a red history run shows an elevated leg or whole-run failure ratio and the target is the only test in its leg with that failure excerpt
- **THEN** the report records the co-failure ratios as an ENV/FLAKY-leaning signal that does not by itself override a cited test-side sync gap

### Requirement: Classify failure stage before rooting
The skill SHALL classify the failing frame into one stage — auth, mount,
locate, act, assert, or fixture/API — and record the stage's prior verdict
from the stage table, which rooting MAY override with cited evidence.

#### Scenario: Mount timeout
- **WHEN** the failing frame is a page `wait_for_mounted` timeout
- **THEN** the stage is `mount` and the prior is `NOT_VALID_ENV`

### Requirement: Root against owning source at deployed version
The skill SHALL trace test assertion → page object → locator → owning product
source file (webui2 or the owning `mf-*` repo), SHALL compare against the
tenant's deployed version when determinable, and otherwise against the repo's
default branch (webui2 = `master`) with a "default-branch assumption" flag that
lowers confidence. Every rooting claim SHALL cite `repo:path:line` or a commit.
Rooting SHALL record the flag and renderer (React vs Angular legacy) state that
selects the code path.

#### Scenario: Locators present in source
- **WHEN** every locator in the failing call exists in the owning source at the compared version
- **THEN** the report records "no locator drift" with file:line citations

#### Scenario: Legacy renderer mounted
- **WHEN** evidence shows the Angular legacy renderer mounted instead of the React page
- **THEN** the verdict is `NOT_VALID_ENV`, not locator drift

### Requirement: Verdict taxonomy
The skill SHALL emit exactly one verdict: `VALID` (test-side defect: locator
drift, wrong assertion, fixture/data coupling, missing sync on a mutation or
response), `NOT_VALID_PRODUCT`, `NOT_VALID_ENV`, `FLAKY` (false alert), or
`INCONCLUSIVE`. `FLAKY` SHALL NOT be emitted unless the test's sync points were
checked against product source and no test-side race was found.

#### Scenario: Intermittent test-side race
- **WHEN** a failure is intermittent and rooting shows the test asserts before the mutation response it depends on
- **THEN** the verdict is `VALID`, not `FLAKY`

#### Scenario: Intermittent without test-side cause
- **WHEN** a failure is intermittent, sync points are verified correct, and evidence points to tenant/session instability
- **THEN** the verdict is `FLAKY`

### Requirement: Reproduce only when needed, with gated dispatch
When rooting is not conclusive, the skill SHALL propose a reproduce run of
`run-any-tenant.yml` on `--ref main` with `-k <test> --count=N`, `workers=1`,
where N is the smallest value with `(1-p)^N < 0.05` capped at 10 (default 5
with no history), and SHALL dispatch only after explicit user confirmation.
The skill SHALL NOT pass password or API-token workflow inputs.

#### Scenario: User declines reproduce
- **WHEN** the user declines the dispatch
- **THEN** the verdict stays `INCONCLUSIVE` and the next step names the missing evidence

#### Scenario: Run did not execute the test
- **WHEN** the reproduce run's junit shows the nodeid executed fewer than N times
- **THEN** the run is treated as no evidence, not as a pass

### Requirement: Phase 1 report and stop
The skill SHALL output a Phase 1 report containing verdict, confidence
(high/medium/low), next step, a 2-4 sentence summary, and an evidence list,
and SHALL stop for user confirmation before any Phase 2 action.

#### Scenario: VALID verdict
- **WHEN** the verdict is `VALID`
- **THEN** the report's next step is "Phase 2: fix + draft PR" and the skill waits for confirmation

#### Scenario: NOT_VALID_PRODUCT verdict
- **WHEN** the verdict is `NOT_VALID_PRODUCT`
- **THEN** the next step suggests a Jira bug and a `known_bug("ENG-…")` marker, and Phase 2 is not offered
