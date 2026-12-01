## Context

Vanguard already has the pieces but no orchestration:

| Piece | Role here |
|---|---|
| `ai-triage-v4.yml` / `/manual-triage` | Optional upstream classification; its issue may be the skill input |
| `wb:debug-e2e-test` `rules.md` | Fix patterns reused in Phase 2 (not re-written) |
| `run-any-tenant.yml` | Reproduce (main ref) and validate (PR ref); accepts `product`, `extra_pytest_args`, `workers` |
| `gh-pages-data` `history/*.json` | Per-test nightly history → failure rate `p`, co-failure ratios |
| `.github/nightly/triage-tenants.yml` | Tenant pools for picking a reproduce tenant |
| locator comments (`# GreTable.tsx:277`) | Pointer from locator to product source file |

`specs/42-pr-e2e-gate.md` (`e2e-gate`) is Proposed, not implemented, so a
vanguard PR does not run its own tests; the skill must dispatch validation.

Explore-session samples:
- **VALID, intermittent:** PR #2460 — nightly 2/4 red on same commit; root
  cause in `mf-inlineswg` (`ConfirmPopup` closes before DELETE in flight,
  `useDeployDestProfiles` resolves `Promise.all([])` on stale `pendingIds`);
  fix waits on DELETE/deploy responses; validated with `-k ... --count=5`.
- **NOT_VALID_ENV:** GRE `wait_for_mounted` 120s timeout — both testids present
  on webui2 `master` (`GreTable.tsx:278`, `GreEmptyState.tsx:34,42`), render
  branches at `GreSitePage.tsx:411` are complementary, `isLoaded` = RQ
  `isFetched` (true on error) → page never reached React render; env/shell.

## Goals / Non-Goals

**Goals:**
- Deterministic verdict rules so two runs of the skill on the same failure agree.
- Evidence-backed verdict: every claim cites file:line, commit, or run URL.
- Phase 2 proof strong enough that a reviewer need not rerun anything.

**Non-Goals:**
- Fixing product bugs in webui2/MF repos (`NOT_VALID_PRODUCT` → report +
  `known_bug` suggestion only).
- Replacing `ai-triage-v4` or the nightly dashboard.
- Implementing `e2e-gate` or any new GH workflow.
- Adding `smoke`/`pdv`/`flaky` markers (banned for same-PR anyway).

## Decisions

### D1. Verdict taxonomy, with "intermittent" as a signal not a verdict
```
VALID              test-side defect: locator drift, wrong assertion, fixture/data
                   coupling, missing sync on mutation/response (race)
NOT_VALID_PRODUCT  product behaves wrong vs spec/test intent
NOT_VALID_ENV      tenant/session/shell/deploy/seed problem
FLAKY              false alert: intermittent AND test-side race ruled out
INCONCLUSIVE       evidence insufficient; next step names what is missing
```
Rule: red+green on the same commit MUST NOT yield `FLAKY` until the test's
sync points (mutation responses, toast/row waits) were checked against the
product source. Rationale: PR #2460 looked flaky and was a test race.
Alternative (classify by rerun outcome alone) rejected — it hides test races.

Co-failure signal: history rows for red runs carry leg + whole-run fail
ratios from `gh-pages-data/history/<run_id>.json` (nightly dashboard's rolling
30-day store, no artifact download needed). GRE sample: isolated red on a
301/5071-red night → FLAKY leaning.

### D2. Failure-stage triage before rooting
Classify the failing frame first, to narrow where to look:

| Stage | Example frame | Prior |
|---|---|---|
| auth/login, `goto` | login redirect, session drop | ENV |
| mount | `wait_for_mounted`, MF remoteEntry | ENV (or product shell) |
| locate | locator not found / strict-mode | TEST (drift) or PRODUCT |
| act | click intercepted, disabled | TEST (sync) or PRODUCT |
| assert | value/row/toast mismatch | TEST (sync/intent) or PRODUCT |
| fixture/API | setup 4xx/5xx, teardown | ENV / data / TEST |

Prior only — rooting can override it.

### D3. Root against the deployed version of the owning repo
Owning repo resolved from the page object's locator source comments
(`GreTable.tsx` → webui2 `apps/shell/...`) and repo search; MF pages map to
their `mf-*` repo. Compare against the tenant's deployed build (from `/ns`
build hash / RP attributes) when obtainable, else the default branch
(`webui2` = `master`) flagged as "default-branch assumption" in the report,
lowering confidence one step. Rationale: master-vs-deployed skew produces
false locator-drift verdicts.

Rooting MUST also record the flag/renderer state that decides which code path
the test hit: feature flags the page reads (`useGreFlags`-style hooks, the
test's `feature_flag` markers) and React-vs-Angular-legacy mount. A locator
"missing" under the legacy renderer is `NOT_VALID_ENV` (wrong path), not drift.

### D4. Reproduce only when rooting is not conclusive; N from failure rate
Dispatch `gh workflow run run-any-tenant.yml --ref main` with
`extra_pytest_args="-k <test> --count=N -p no:randomly"`, `workers=1` and the
test's `product`. Estimate `p` from the last ≤10 nightly results of that
nodeid; choose the smallest N with `(1-p)^N < 0.05`, capped at 10. If `p`
< 0.10 the cap cannot reach 95%: report that, and require a code-level
argument (race window removed) in Phase 2 proof. Default when no history:
N=5. Tenant: the failing tenant if known, else a free tenant from the
area's pool in `triage-tenants.yml`.

### D5. Hard gates between outward actions
User confirmation required before: any workflow dispatch, entering Phase 2,
`gh pr ready`. Draft PR creation happens inside an approved Phase 2.
Rationale: dispatches lease shared tenants; PRs are public to the team.

### D6. Phase 2 fix constraints
- Work in a worktree `../vanguard-<slug>`, branch `pr/<TICKET>/<slug>` or
  `pr/<slug>`; all repo CLAUDE.md non-negotiables apply.
- Fix patterns from `wb:debug-e2e-test` `rules.md` and shared UI ops
  (`NSToast.wait_for_mutation_result`, `expect_response`, `walk_until_row_visible`).
- **Assertion strength MUST NOT decrease**: no widened timeouts as the fix, no
  removed/softened asserts, no `known_bug`/skip to go green. The report has an
  explicit "assertion strength" row the agent must fill (tightened / unchanged,
  with justification).
- Pre-push: `uv run ruff check`, `ruff format --check`, `mypy src/`,
  `pytest --collect-only` on the touched tests.

### D7. Validation = same-tenant before/after
Two dispatches on the same tenant, same args: `--ref main` (expect ≥1 red when
the failure is intermittent / all red when deterministic) and `--ref <PR
branch>` (expect N/N green). If main baseline comes back all green for an
intermittent failure, the proof falls back to nightly history + code-level
argument, flagged as weaker. Wait via `gh run watch` / Monitor, not polling
loops. **A green run is not a pass unless the junit artifact shows the
target nodeid executed exactly N times** — `-k` matching 0 tests, collection
errors, `guard-nightly` skip, or a cancelled/skipped `test` job are
`INCONCLUSIVE`, never green. Results written back into the PR `## Validation` section (replacing
"Pending"), then `gh pr ready` after user confirmation.

### D8. Skill form
Global user skill in `~/.claude/skills/` (not a vanguard project skill): it
spans vanguard + webui2 + MF repos and is personal workflow. It reads the
vanguard primary checkout via `git show origin/main:<path>` and never edits it.
Single `SKILL.md` (orchestration + gates) plus `references/verdict-rules.md`
(D1/D2 tables), `references/reproduce.md` (D4/D7 commands, N table),
`references/report-templates.md` (Phase 1 + Phase 2 outputs),
`references/samples.md` (the two samples). Rationale: SKILL.md stays small;
rules load on demand.

## Risks / Trade-offs

- [Deployed version not discoverable] → default-branch assumption, flagged,
  confidence lowered.
- [Low-rate flakes (p<10%) need impractical N] → cap at 10, require code-level
  proof, label proof "statistical-weak".
- [Baseline on main passes by chance] → fall back to nightly history; report
  says so.
- [Agent loosens assertion to get green] → D6 rule + mandatory report row +
  reviewer callout in PR body.
- [Tenant contention / nightly guard] → `run-any-tenant` `guard-nightly` job
  already blocks; skill reports the block instead of retrying elsewhere silently.
- [Credentials in dispatch inputs] → never pass `tenant_admin_password`/
  `api_token` inputs; rely on stack secrets and the minted token.

## Open Questions

- Programmatic source for tenant deployed webui2 build hash (RP attribute vs
  `/ns` probe) — resolve during implementation; fall back per D3.
- Whether Phase 1 should post its verdict as a comment on a triage issue when
  the input is one (default: no, local report only).
