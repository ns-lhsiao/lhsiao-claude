## Context

Two existing tools already reach tenant MySQL from a laptop:

- `script-utils/k8sgo/k8sgo.sh` → `pod_execute_shell_db` (line ~807): finds a `webui-webui` pod, `kubectl exec -it` into an **interactive** `mysql` prompt. Fine for humans, not drivable by an agent.
- `script-utils/flags/feature_flag.py`: same access path but **non-interactive** — `CLUSTER` map (short MP → kubeconfig name), `select_nsk_profile`, `nsk cluster kubeconfig` refresh into `~/.nsk/<cluster>.yaml`, pod lookup via `-l pod=webui`, creds from `/opt/ns/common/remote/mysql` (JSON: `host/port/user/password`), and `mysql ... tenant<id>db -e`.

The new skill reuses the `feature_flag.py` path but tightens credential handling and adds the batch/summary/CSV layer. Stakeholder: the user alone (personal skill), operating against production MPs.

## Goals / Non-Goals

**Goals:**
- One command flow: parse list + SQL → summary → confirm → run → `results.csv` + `report.md`.
- Hard read-only guarantee at the SQL-validation layer.
- Password never on the local machine, local argv, or local logs.
- Partial failure tolerated and reported, never silent.

**Non-Goals:**
- Writes of any kind (use `feature_flag.py` / provisioner, which enforce deployment windows).
- Cross-tenant joins or queries against non-tenant DBs (`use` of anything other than `tenant<id>db`).
- Parallel execution across MPs (sequential is fast enough for tens of tenants and keeps prod load trivial).
- Per-tenant CSV files (user chose a single merged CSV).

## Decisions

### D1 — Runner is a Python script; SKILL.md orchestrates the gate
`SKILL.md` tells the agent to: save the pasted list and SQL to files, run `tenant_db_query.py plan` (prints summary, exits non-zero on blocking errors), ask the user to confirm via AskUserQuestion, then run `tenant_db_query.py run`. Splitting `plan` / `run` makes the confirmation gate structural — `run` re-validates the same inputs and refuses if `plan` would have blocked.
*Alternative:* single interactive script with `input()` prompt — rejected; agent Bash calls have no TTY.

### D2 — Import MP mapping from `feature_flag.py`
`sys.path.insert(0, ~/ns/git/script-utils/flags)` then `from feature_flag import CLUSTER, select_nsk_profile`. Import is side-effect free (only `logger` at module level; CLI under `__main__`). If the path is missing, fail with a clear message.
*Alternative:* copy the map — rejected; two maps drift.

### D3 — MP normalization
Input MP is trimmed and lowercased (`SJC1` → `sjc1`) and looked up in `CLUSTER`. Unknown values are collected and reported in the summary with their tenant IDs; `plan` exits non-zero and `run` refuses.

### D4 — Read-only SQL validation (allow-list)
Strip comments (`--`, `#`, `/* */`) and string literals, then require:
- exactly one statement (a single optional trailing `;`),
- first keyword ∈ `SELECT | SHOW | DESCRIBE | DESC | EXPLAIN | WITH`,
- no denied keywords anywhere outside literals: `INSERT UPDATE DELETE REPLACE MERGE DROP ALTER CREATE TRUNCATE RENAME GRANT REVOKE CALL DO HANDLER LOAD LOCK UNLOCK SET USE INTO OUTFILE DUMPFILE`.
`USE` is denied because the runner selects the DB itself; `INTO OUTFILE/DUMPFILE` and `SELECT ... INTO @var` are caught by `INTO`.
*Alternative:* rely on a read-only MySQL user — not available; the pod's `webui` user can write. Validation is defense in depth, not a substitute for reviewing the SQL in the summary.

### D5 — In-pod execution, password via `MYSQL_PWD`
Per tenant:
```
kubectl exec -n <ns> <pod> -- bash -c '
  c=/opt/ns/common/remote/mysql
  export MYSQL_PWD="$(jq -r .password "$c")"
  exec mysql -h "$(jq -r .host "$c")" -P "$(jq -r .port "$c")" \
       -u "$(jq -r .user "$c")" --batch --raw=false -D "$1" -e "$2"
' _ "tenant<id>db" "<SQL>"
```
DB name and SQL are passed as positional args (`$1`, `$2`), so no shell-quoting of user SQL. `jq` is already relied on in-pod by `feature_flag.py`'s `read_flag`; if absent, fall back to `python3 -c 'import json…'` in the same `bash -c`. No `-t`/`-it` (no TTY → no CR line endings).
*Alternative:* `feature_flag.py`'s `-p<password>` argv — rejected per user (visible in pod `ps`, risks local logging).

### D6 — Pod + kubeconfig per MP, once
For each MP: `KUBECONFIG=~/.nsk/<cluster>.yaml`; find pod with `kubectl get pods -l pod=webui -A`; on failure run `nsk cluster kubeconfig --name=<cluster> --profile=<profile>` once and retry. If still failing, every tenant in that MP is marked `error: MP unreachable` and the run continues with the next MP.

### D7 — Output parsing and merged CSV
`mysql --batch` emits TSV with header row, escaping `\t \n \\` and literal `NULL`. Parse with unescape; emit CSV via Python `csv` (RFC 4180 quoting). Header = `mp,tenantid,name,tenant_db,` + query columns from the first `ok` tenant. If a later tenant returns a different column set (schema drift), mark it `error: column mismatch (<cols>)` rather than corrupting the CSV.
Statuses: `ok` (≥1 row), `empty` (0 rows), `error` (non-zero exit / mismatch / unreachable), with stderr first line captured (password-free since it never appears in the command).

### D8 — Run directory
`~/tenant-sql-runs/<YYYY-MM-DDTHHMMSS>/` containing `tenants.tsv` (input), `query.sql`, `results.csv`, `report.md`. Outside any git repo, so results never get committed by accident.

### D9 — Per-tenant timeout
`kubectl exec` wrapped with a 120 s subprocess timeout (configurable `--timeout`); timeout → `error: timeout`.

### D10 — Bulk caps (escalation gate C2 / WAD3)
- `--max-tenants` (default 200): list larger than this is a blocking summary error. Prevents an accidental paste of thousands of tenants hammering prod.
- `--max-rows` (default 10000) per tenant, enforced **server-side** via mysql client `--safe-updates --select-limit=<max-rows>`. `--safe-updates` also refuses keyless UPDATE/DELETE — extra layer under D4. A tenant hitting exactly `max-rows` rows is reported `ok (truncated at N)` in `report.md` and summary output, never silently.
- mysql stdout streamed to a per-tenant temp file, parsed line-by-line into `results.csv`; no whole-result buffering in memory.

### D11 — Local audit trail (escalation gate WAD4)
Every `run` (including aborted/failed) appends one line to `~/tenant-sql-runs/audit.log`: ISO time, `$USER`, run dir, MP list, tenant count, sha256 of SQL, final ok/empty/error counts. `report.md` embeds the SQL verbatim. Credentials never logged.

### D12 — Encoding (escalation gate FE4)
Decode mysql output as UTF-8 with `errors="replace"`; if any replacement occurred for a tenant, note `non-UTF8 bytes replaced` in its report row.

## Risks / Trade-offs

- [Keyword validator false positive, e.g. column named `update_time`] → match whole words only, after literal stripping; `update_time` is one token, not `UPDATE`. A true false positive just blocks; user rewrites the query.
- [Heavy SELECT on a big tenant DB in prod] → server-side `--select-limit` cap (D10), per-tenant timeout (D9), summary shows SQL verbatim and flags prod MPs; sequential execution; skill guidance recommends indexed predicates.
- [Large paste of tenants] → `--max-tenants` blocking cap (D10).
- [Wrong MP in input → `Unknown database`] → recorded as `error` per user decision; report lists it so the list can be corrected.
- [Results contain customer data on local disk] → run dir under `~/`, not a repo; `report.md` reminds to delete when done.
- [`feature_flag.py` moves or renames `CLUSTER`] → import failure is loud and immediate at `plan` time.

## Open Questions

- None blocking. Possible later: `--mp` filter to re-run only failed MPs from a previous `report.md`.
