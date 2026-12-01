# Verdict rules

## 1. Taxonomy (exactly one)

| Verdict | Meaning | Phase 2? |
|---|---|---|
| `VALID` | Test-side defect: locator drift vs deployed source, wrong/obsolete assertion, fixture/data coupling (shared rows, order dependence, leaked state), missing sync on a mutation/response/toast/row the assertion depends on (race) | Yes (Gate B) |
| `NOT_VALID_PRODUCT` | Product behaves wrong vs spec / test intent; test is correct | No — Jira + `known_bug` suggestion |
| `NOT_VALID_ENV` | Tenant, session, shell/MF load, deploy-in-progress, seed data, flag/renderer state, CI infra | No — rerun / fix tenant |
| `FLAKY` | False alert: intermittent **and** test-side sync verified correct **and** no product cause | No — rerun |
| `INCONCLUSIVE` | Evidence missing; next step names exactly what | No |

**Intermittent ≠ FLAKY.** Red+green on the same commit is a *signal*. Before
`FLAKY`, check every sync point between the test's last action and the failing
assertion against product source: does the product fire a request/close a
dialog/render a toast *before* the state the test asserts on is committed? If
yes and the test does not wait on that request → `VALID` (sample: PR #2460).

**Co-failure signal.** For each red night, `history` reports `night_health`.
Isolated red (no other red in the leg with the same excerpt) on a night with an
elevated leg/run fail ratio, and green before/after on the same commit range →
ENV/FLAKY leaning. Same excerpt repeated across many tests in the leg → shared
cause (page/helper/tenant), root that once. Neither signal alone overrides a
cited test-side sync gap.

## 2. Failure-stage table (prior only)

| Stage | Typical frame / error | Prior | Override when |
|---|---|---|---|
| auth | login page, `/locallogin`, 401 on first call, session drop on `goto`/`reload` | ENV | test logs out / uses wrong actor fixture → VALID |
| mount | `wait_for_mounted`, MF remoteEntry, spinner timeout (≥60s) | ENV | mount predicate misses a real render branch (e.g. error state not in `or_`) → VALID; page crashes on valid data → PRODUCT |
| locate | locator not found, strict-mode violation (N elements) | VALID (drift) | testid/role present at deployed version → ENV (wrong renderer) or PRODUCT (element genuinely missing) |
| act | click intercepted, element disabled/detached | VALID (sync) | product leaves overlay/disabled state permanently → PRODUCT |
| assert | value/row/toast/count mismatch | VALID or PRODUCT | decide by spec/test intent vs product source |
| fixture/API | setup/teardown 4xx/5xx, `ApiHttpError` | ENV | wrong request body / missing field per OpenAPI → VALID; documented contract broken → PRODUCT |

## 3. Rooting checklist

1. **Intent** — read the test docstring (`TC-<AREA>-<NNN>`) and the KB case if
   present (`.claude/kb/**/test-cases.md`). What should the product do?
2. **Page object path** — failing PO method → locator constant in
   `src/vanguard/ui/pages/<area>/locators.py`. Locator comments usually cite the
   source file (`# GreTable.tsx:277`).
3. **Owning repo** — webui2 (`netSkope/webui2`, default branch `master`,
   features under `apps/shell/src/features/<area>/`) or the page's `mf-*` repo
   (e.g. `mf-inlineswg`, `mf-cfw`). Search: `git -C <repo> grep -n "<testid>" origin/<default>`.
4. **Version** — compare at the tenant's deployed build when obtainable (RP
   launch attributes, `/ns` build hash via `webui2-sidecar-probe`); else default
   branch and write "default-branch assumption" in the report (confidence −1).
5. **Render branches** — for mount/locate stages, list the component's render
   branches (loading / empty / error / table) and check the PO predicate covers
   every terminal branch.
6. **Sync points** — for act/assert stages, list requests/dialog-closes/toasts
   between the last action and the assertion; check the test awaits the one the
   assertion depends on.
7. **Flags / renderer** — feature flags the page reads (`use*Flags` hooks), the
   test's `feature_flag` markers, React vs Angular legacy mount.
8. **Recent change** — `git log --since=<last green> -- <source dir>` in the
   owning repo and `git log -- <test file> <PO file>` in vanguard. A change
   landing between last green and first red is strong evidence.
9. **Artifacts** — screenshot at failure decides most mount/auth cases (login
   page vs spinner vs Angular page vs blank). Trace network tab decides most
   sync cases.

Confidence: **high** = artifact + source both point the same way; **medium** =
source only, or default-branch assumption; **low** = trace only, competing
hypotheses open.

## 4. Banned "fixes" (assertion strength)

- Raising a timeout as the remedy (timeouts may change only alongside a real
  sync fix, and must be justified).
- Removing an assertion, loosening equality to containment, dropping a field.
- `skip`, `xfail`, `known_bug`, `flaky`, `smoke`, `pdv` markers; `--reruns`.
- `try/except` around the failing step; `contextlib.suppress`.
- Explicit timeout kwargs in test files; `time.sleep`.

Allowed direction: wait on the specific response/state (`expect_response`,
`NSToast.wait_for_mutation_result`), raise on non-2xx, make the mount predicate
cover a real branch, isolate fixture data.
