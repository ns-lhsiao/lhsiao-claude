# Worked samples

Use these to calibrate, not as templates to copy verbatim.

## Sample A — VALID, intermittent test-side race (PR #2460)

Input: nightly failure of
`tests/cloud_firewall/destination_profile/test_destination_profile_crud.py::test_delete_unused_destination_profile`
— deleted row still visible after 30s.

- History (`e2e_evidence.py history`, 2026-12-01): 6 runs, p=0.33, commit
  `6bdfc1268` red on one schedule and green on another → intermittent.
  `recommended.n` = 8.
- Stage: assert (row still present).
- Rooting (mf-inlineswg): `ConfirmPopup.handleConfirm` calls `onConfirm()`
  then `resetConfirmConfig()`, so the popup closes before DELETE is in flight;
  `ApplyChangesForm` deploys the `pendingIds` captured at panel mount — stale or
  empty → `useDeployDestProfiles` resolves `Promise.all([])`, success toast, no
  deploy. The PO's `PendingChangesMixin` treated "panel closed" as "change landed".
- Why VALID and not FLAKY: the test asserted without awaiting the DELETE and
  deploy responses its assertion depends on. Sync point missing on the test side.
- Fix: `delete_profile()` waits for DELETE response, raises on non-2xx; mixin
  gains opt-in `PENDING_DEPLOY_URL`/`METHOD`, wraps apply click in
  `expect_response`. Assertion strength: tightened.
- Validation: run 46610174841, `stg01:tiger-team-automation-scp2`,
  `-k delete_unused_destination_profile --count=5` → 5/5 GREEN
  (`run-count --expect 5`).
- Gaps vs this skill's rules: N=5 < recommended 8 (false-pass ≈ 13%); no
  same-tenant `main` baseline; PR opened non-draft; Validation left "Pending".
  A conforming run would use N=8, dispatch a `main` baseline on the same
  tenant, and write results back before `gh pr ready`.

## Sample B — NOT_VALID_ENV, mount timeout (GRE site)

Input (trace only):
```
tests/cloud_firewall/gre_site/test_gre_site_form_validation.py:266: in test_special_characters_in_site_name_render_correctly
    gre_site_page.wait_for_mounted()
src/vanguard/ui/pages/cloud_firewall/gre_site_page.py:141: in wait_for_mounted
    table.or_(empty_btn).wait_for(state="visible", timeout=self.MOUNT_WAIT_MS)
E   playwright._impl._errors.TimeoutError: Locator.wait_for: Timeout 120000ms exceeded.
E     - waiting for locator("[data-testid='gre-sites-table']").first.or_(locator("[data-testid='gre-empty-state-create-btn']").first) to be visible
```

- History (2026-12-01, 10 runs): p=0.10 — single red in run 46475087097
  (`stg01:tiger-team-automation-scp2`), green on the 9 others incl. both
  neighbours. `night_health`: leg `cloud_firewall` 14/194 red (11 of them an
  unrelated `picker_mcv_header` locator), whole run 301/5071 red (skopeit
  79/400, rtp_list_8 27/164) → broadly red night; GRE was the only mount
  timeout. `recommended`: N=10, weak (needs 29).
- Stage: mount → prior ENV.
- Rooting (webui2 `origin/master`, default-branch assumption):
  - `gre-sites-table` present — `apps/shell/src/features/cloud-firewall/gre-site/components/GreTable.tsx:278`
  - `gre-empty-state-create-btn` present — `.../components/GreEmptyState.tsx:34,42`
  - Render branches: `GreSitePage.tsx:411` `!isLoading && tunnels.length === 0`
    → EmptyState else Table — complementary, predicate covers both.
  - Pre-content gate: `GreSitePage` returns `gre-site-loading` spinner until
    `useTablePreferences().isLoaded`; that is RQ `isFetched`
    (`apps/shell/src/shared/api/useAdminPreference.ts:181`), true after error
    too → cannot hang forever on a failed request.
  - No recent change to these testids (`f599c53` lint, `0cee045` AIOps tag).
- Conclusion: page never reached React render within 120s → session drop,
  MF/shell load failure, legacy renderer, or a hung (not failed) preference
  request. None are test-side.
- Phase 1 report: **FLAKY (false alert), confidence medium** — intermittent
  1/10, no test-side sync gap (mount predicate covers every render branch),
  isolated red on a broadly red night; medium because trace-only +
  default-branch assumption. Next step: none required; to raise confidence,
  pull the screenshot from run 46475087097's `leg-cloud_firewall-*` artifact.
  A reproduce run is not worth it: at p=0.10 even N=10 leaves 35% false-pass.
  (Trace-only, before history: `NOT_VALID_ENV` leaning / medium.)
