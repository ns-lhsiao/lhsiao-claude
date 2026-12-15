---
name: tenant-db-query
description: Run ONE read-only SQL query against many tenants' `tenant<id>db` across MPs (by MP, by tenant) via each MP's webui pod MySQL, and collect a single merged results.csv + report.md. Use when the user pastes a tenant list (columns tenantid, name, ui_hostname, country, MP) plus a SQL query and says "query tenant db", "run SQL by tenant", "by MP by tenant", "run this against tenant<id>db for these tenants", "check global_vars for these customers". Confirmation-gated: always prints a by-MP summary and waits for explicit user approval before contacting any cluster. Read-only only (SELECT/SHOW/DESC/EXPLAIN/WITH). Do NOT use for writes or flag changes (use webui-ff-toggle / feature_flag.py), or for a single interactive mysql session (use k8sgo "[Pod] Execute shell DB").
---

# tenant-db-query

Batch-run one read-only SQL statement across a pasted tenant list, grouped by MP. Runner:
`~/.claude/skills/tenant-db-query/scripts/tenant_db_query.py` (`plan` / `run`).

MP → cluster/profile mapping is imported from `~/ns/git/script-utils/flags/feature_flag.py`
(`CLUSTER`, `select_nsk_profile`) — single source of truth. Needs `kubectl` + `nsk` on PATH.

## Safety model

- **Read-only, enforced 3 ways**: (1) validator — single statement, first keyword in
  `SELECT SHOW DESCRIBE DESC EXPLAIN WITH`, whole-word deny-list (`INSERT UPDATE DELETE … SET USE INTO OUTFILE`)
  outside literals/comments, rejects `/*!` executable comments and `\` client commands;
  (2) mysql `--safe-updates --select-limit=<max-rows>`; (3) `--init-command="SET SESSION TRANSACTION READ ONLY"`.
- **Password never local**: creds read inside pod from `/opt/ns/common/remote/mysql`, passed via
  `MYSQL_PWD`. Local argv = namespace, pod, fixed script, DB name, SQL, max-rows. Never `cat` the creds file.
- **Bulk caps**: `--max-tenants` (200) blocks at plan time; `--max-rows` (10000) per tenant, server-side.
  Tenant hitting cap → `ok (truncated at N)`.
- **Gate is structural**: `plan` never contacts a cluster; `run` re-validates and refuses on any blocking error.
- Sequential, per-tenant timeout (`--timeout`, 120s). Timeout kills local `kubectl`; in-pod query may
  linger briefly — prefer indexed predicates on big tables in prod.

## Flow (follow exactly)

1. **Save inputs to files** — never inline user SQL into a shell command:
   - Write the pasted tenant list verbatim (header row included) to `$TMPDIR/tdq-tenants.tsv`
     using the Write tool. Tabs preferred; 2+ spaces works; single-space works when only `name` has spaces.
   - Write the SQL to `$TMPDIR/tdq-query.sql` (one statement).
2. **Plan**:
   ```bash
   python3 ~/.claude/skills/tenant-db-query/scripts/tenant_db_query.py plan \
     --tenants "$TMPDIR/tdq-tenants.tsv" --sql "$TMPDIR/tdq-query.sql" [--max-rows N] [--timeout S]
   ```
   - Exit 2 → show **all** blocking errors (unknown MP, non-numeric id, SQL not read-only, over max)
     to the user and stop. Do **not** offer confirmation. Fix input, re-plan.
   - Exit 3 → `feature_flag.py` missing/unimportable; report path and stop.
3. **Show summary** to user verbatim (MP → cluster → profile → tenants → `tenant<id>db`, SQL, totals,
   output dir, `!! PRODUCTION MPs` line).
4. **Confirm** with AskUserQuestion ("Run this SQL against N tenants on MPs …?" — options: Run / Cancel).
   Anything other than explicit Run → stop. No cluster contact, no run dir.
5. **Run** with the **same** args as plan:
   ```bash
   python3 ~/.claude/skills/tenant-db-query/scripts/tenant_db_query.py run \
     --tenants "$TMPDIR/tdq-tenants.tsv" --sql "$TMPDIR/tdq-query.sql" [same flags]
   ```
   Needs network + `~/.nsk/` kubeconfigs + `~/tenant-sql-runs/` write → likely needs
   `dangerouslyDisableSandbox: true` (nsk refresh writes `~/.nsk`, kubectl reaches clusters).
   Use a long Bash timeout (≈ tenants × few s; up to 600000 ms) or `run_in_background` for big lists.
6. **Report back**: run dir, `results.csv` + `report.md` paths, ok/empty/error counts, and the error list
   (one line per failed tenant). Remind: run dir holds customer data — delete when done.

## Output

`~/tenant-sql-runs/<YYYY-MM-DDTHHMMSS>/` (mode 700, outside any repo):

| file | content |
|---|---|
| `tenants.tsv` | input list as given |
| `query.sql` | SQL as given |
| `results.csv` | `mp,tenantid,name,tenant_db,<query cols…>`; rows of every `ok` tenant; RFC 4180; `NULL` → empty |
| `report.md` | per-MP/per-tenant status table (`ok (n)` / `ok (truncated at n)` / `empty` / `error: …`), errors list, SQL |

`~/tenant-sql-runs/audit.log` — one TSV line per `run` (incl. refused/aborted): time, user, dir, MPs,
tenant count, SQL sha256, status, ok/empty/error counts. No credentials.

Per-tenant errors never stop the run: `Unknown database 'tenantNdb'` (wrong MP in input), `timeout after Ns`,
`column mismatch (…)` (schema drift vs first ok tenant — rows dropped), `MP unreachable` (no webui pod after
one `nsk cluster kubeconfig` refresh → every tenant on that MP).

## Notes

- `--safe-updates` also sets `max_join_size`; a huge unindexed SELECT may fail with
  "would examine more than MAX_JOIN_SIZE rows" — add an indexed `WHERE`/`LIMIT` instead of bypassing.
- MySQL `--batch` can't distinguish `NULL` from the string `'NULL'`; both → empty in CSV.
- Re-running only failed MPs: build a smaller tenant file from `report.md` errors and re-plan.
- Tests: `cd ~/.claude/skills/tenant-db-query/scripts && python3 -m unittest test_tenant_db_query`.
