# Reproduce and validate via run-any-tenant.yml

`run-any-tenant.yml` inputs used: `stack`, `tenant_url`, `product`
(→ `tests/<product>/`), `workers`, `extra_pytest_args`. Leave
`tenant_admin_username`, `tenant_admin_password`, `api_token` **empty** — the
dispatch inputs are visible in the run; stack secrets + a minted token cover auth.

`pytest-repeat` is installed: `--count=N` yields nodeids `test_x[1-N]…[N-N]`.
Use `workers=1` so repeats are sequential on one tenant. Each repeat of a UI
test costs ~2–4 min; budget ~3 min × N + ~5 min setup.

## 1. Reproduce (Phase 1, main baseline)

```bash
gh workflow run run-any-tenant.yml -R netskope-qe/vanguard --ref main \
  -f stack=<stack> \
  -f tenant_url=<base_url> \
  -f product=<area/subdir containing the test> \
  -f workers=1 \
  -f extra_pytest_args="-k <test_name> --count=<N> -p no:randomly"
gh run list -R netskope-qe/vanguard --workflow=run-any-tenant.yml --branch main --limit 1 --json databaseId,url
```
(List right after dispatch to get the run id; if empty, list again — use Monitor for the real wait.)

Score:
```bash
python3 -I ~/.claude/skills/validate-e2e-failure/scripts/e2e_evidence.py run-count --run <id> --test <test_name> --expect <N>
```
`verdict` is `GREEN` / `RED` / `INCONCLUSIVE`. INCONCLUSIVE when the run is
not completed, the test executed ≠ N times (`-k` matched nothing, collection
error), or `guard-nightly` blocked the `test` job.

Choosing N: `history` output `recommended.n` — smallest N with
`(1-p)^N < 0.05`, cap 10, default 5 without history.

| p | N | false-pass at that N |
|---|---|---|
| 1.0 (deterministic) | 1–2 | 0 |
| 0.50 | 5 | 3% |
| 0.33 | 8 | 4% |
| 0.25 | 11 → cap 10 | 6% (weak) |
| 0.10 | 29 → cap 10 | 35% (weak) |

Tenant: the failing tenant (from history `environment` / nightly config). If
it is locked by nightly, pick a free tenant from the area's pool in
`.github/nightly/triage-tenants.yml` and say so in the report.

## 2. Validate (Phase 2, before/after)

Two dispatches, **same tenant, same args**, different refs:
```bash
# before
gh workflow run run-any-tenant.yml -R netskope-qe/vanguard --ref main   -f stack=… -f tenant_url=… -f product=… -f workers=1 -f extra_pytest_args="-k <t> --count=<N> -p no:randomly"
# after
gh workflow run run-any-tenant.yml -R netskope-qe/vanguard --ref <branch> -f stack=… -f tenant_url=… -f product=… -f workers=1 -f extra_pytest_args="-k <t> --count=<N> -p no:randomly"
```
The tenant lock serializes them; dispatch both, wait for both, score both.
If Phase 1 already ran a main baseline on this tenant with the same N within
24h, reuse it as "before" instead of re-dispatching.

## 3. Proof rules

| Before (main) | After (branch) | Proof type | Pass? |
|---|---|---|---|
| ≥1 RED | N/N GREEN | `same-tenant revert-proof` | ✅ |
| N/N GREEN (intermittent) | N/N GREEN | `history + code argument` (weaker) — cite history runs + explain why the race window is gone | ✅ flagged |
| any | any RED | — | ❌ stay draft, back to rooting |
| INCONCLUSIVE | any | — | ❌ re-dispatch after Gate C, or report |
| any | INCONCLUSIVE | — | ❌ |

`recommended.weak == true` → append `statistical-weak` to the proof type and
require the code argument regardless of before/after.
