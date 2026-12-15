## 1. Skill scaffold

- [x] 1.1 Create `skills/tenant-db-query/SKILL.md` with frontmatter (name, description with triggers: "query tenant db", "run SQL by tenant", "by MP by tenant", "tenant<id>db")
- [x] 1.2 Create `skills/tenant-db-query/scripts/tenant_db_query.py` with `plan` and `run` subcommands (`--tenants <file> --sql <file> [--out-root] [--timeout]`)

## 2. Input parsing and validation

- [x] 2.1 Import `CLUSTER` / `select_nsk_profile` from `~/ns/git/script-utils/flags/feature_flag.py` with clear failure message (D2)
- [x] 2.2 Parse tenant list (tab or 2+ spaces, header-driven, case-insensitive columns; numeric tenantid check)
- [x] 2.3 MP normalization + resolution; collect unknown MPs (D3)
- [x] 2.4 Read-only SQL validator: comment/literal stripping, single statement, allow-list first keyword, whole-word deny-list (D4)
- [x] 2.5 `--max-tenants` blocking cap (D10)
- [x] 2.6 Unit tests for validator and parser covering every spec scenario (keyword-in-identifier, literal containing `update`, multi-statement, unknown MP, non-numeric id, over max-tenants)

## 3. Summary (`plan`)

- [x] 3.1 Render by-MP summary: cluster, profile, tenant rows with `tenant_db`, SQL verbatim, totals, output dir, prod-MP warning
- [x] 3.2 Exit non-zero listing all blocking errors together

## 4. Execution (`run`)

- [x] 4.1 Re-run plan validation; refuse on blocking errors
- [x] 4.2 Per MP: set `KUBECONFIG=~/.nsk/<cluster>.yaml`, find pod `-l pod=webui -A`, one nsk refresh retry, else mark all tenants `error: MP unreachable` (D6)
- [x] 4.3 Per tenant: in-pod `bash -c` with `MYSQL_PWD`, DB + SQL as positional args, jq with python3 fallback, subprocess timeout (D5, D9)
- [x] 4.4 Add `--safe-updates --select-limit=<max-rows>` to mysql; stream stdout to per-tenant temp file (D10)
- [x] 4.5 Parse `--batch` TSV (unescape `\t \n \\`, `NULL` → empty); classify ok/empty/error; detect column mismatch (D7); flag truncation at max-rows; UTF-8 `errors=replace` with report note (D12)

## 5. Output

- [x] 5.1 Create `~/tenant-sql-runs/<timestamp>/` with `tenants.tsv`, `query.sql`, `results.csv`, `report.md` (D8)
- [x] 5.2 Append run line to `~/tenant-sql-runs/audit.log` incl. aborted runs (D11)
- [x] 5.3 `report.md`: per-MP / per-tenant status table, row counts, consolidated error list, reminder that the directory holds customer data

## 6. SKILL.md flow and verification

- [x] 6.1 Document flow in SKILL.md: save paste + SQL to `$TMPDIR` files → `plan` → show summary → AskUserQuestion confirm → `run` → report paths + error list back to user
- [x] 6.2 Grep local argv/output during a run to confirm no password value appears
- [x] 6.3 Live verification on a non-prod MP (qa01) with one valid tenant, one nonexistent tenant, one unknown MP, and `--max-rows 5` on a multi-row query; confirm summary blocking, error continuation, and CSV/report contents
- [x] 6.4 Commit to `~/.claude` (tracked config repo) and push
