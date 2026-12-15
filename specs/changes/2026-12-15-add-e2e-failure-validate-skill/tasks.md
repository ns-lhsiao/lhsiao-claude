## 1. Skill scaffold

- [x] 1.1 Create `.claude/skills/validate-e2e-failure/SKILL.md` with frontmatter (name, description, trigger phrases) and the two-phase orchestration + gates (D5)
- [x] 1.2 Create `references/` directory and link each reference file from SKILL.md

## 2. Phase 1 — verdict

- [x] 2.1 Write input-intake section: trace / run URL / RP URL / triage issue / nodeid+tenant → nodeid, frame, tenant, artifacts (`gh run download`, RP API via existing `triage_v3` helpers)
- [x] 2.2 Write nightly-history lookup procedure (last ≤10 nightly runs, per-run result + SHA + URL, compute `p`)
- [x] 2.3 Write `references/verdict-rules.md`: verdict taxonomy (D1), intermittent≠FLAKY rule, failure-stage table (D2)
- [x] 2.4 Write rooting procedure: locator source comments → owning repo (webui2 `master` / `mf-*`), deployed-version lookup with default-branch fallback, flag + renderer state check (D3)
- [x] 2.5 Write `references/reproduce.md`: `gh workflow run run-any-tenant.yml` command template, N table / formula, tenant selection from `triage-tenants.yml`, no-credential-inputs rule, junit execution-count check
- [x] 2.6 Write Phase 1 report template (verdict, confidence, next step, summary, evidence) in `references/report-templates.md`

## 3. Phase 2 — fix + self-validate

- [x] 3.1 Write worktree + branch + fix procedure, referencing `wb:debug-e2e-test` rules.md and shared UI ops; pre-push quality checks
- [x] 3.2 Write assertion-strength rule and banned fix list (timeouts, softened asserts, skip/xfail/known_bug/flaky/smoke/pdv)
- [x] 3.3 Write draft PR body template (root cause w/ citations, fix logic, `## Validation` pending)
- [x] 3.4 Write same-tenant before/after dispatch procedure + wait (`gh run watch`/Monitor) + pass criteria + INCONCLUSIVE cases (D7)
- [x] 3.5 Write PR write-back step (replace pending section, result table) and gated `gh pr ready`
- [x] 3.6 Write Phase 2 summary table template in `references/report-templates.md`

## 4. Samples and verification

- [x] 4.1 Write `references/samples.md`: PR #2460 (VALID intermittent race) and GRE `wait_for_mounted` timeout (FLAKY; NOT_VALID_ENV trace-only) with expected Phase 1 reports
- [x] 4.2 Dry-run Phase 1 on the GRE trace sample and confirm output matches `samples.md`
- [x] 4.3 Dry-run Phase 1 on PR #2460's original failure and confirm VALID verdict
- [x] 4.4 Run `uv run ruff check src/ tests/` and `openspec validate add-e2e-failure-validate-skill`
