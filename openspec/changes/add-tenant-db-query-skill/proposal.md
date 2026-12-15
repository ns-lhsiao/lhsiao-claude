## Why

Investigations and audits often need the same read-only SQL run against a list of tenants spread across several MPs (e.g. "check `global_vars` for these 40 customers"). Today that means opening `k8sgo` → "[Pod] Execute shell DB" per MP, typing `use tenant<id>db;` per tenant, and hand-copying interactive `mysql` output — slow, error-prone, and easy to aim at the wrong tenant or MP in production.

## What Changes

- Add a personal skill `~/.claude/skills/tenant-db-query/` that takes (a) a pasted tenant list with columns `tenantid, name, ui_hostname, country, MP` and (b) one SQL query, and runs that query against each tenant's `tenant<id>db` on its MP.
- The skill prints a **by-MP / by-tenant summary** (MP → kubeconfig → nsk profile → tenants → target DB, prod MPs flagged) and **stops for explicit user confirmation** before connecting to any cluster.
- Unknown MPs (not in the `CLUSTER` map) and non-read-only SQL are rejected at summary time; nothing runs until they are fixed.
- Execution is non-interactive: one webui pod + one credential read per MP; the SQL runs inside the pod via `bash -c`, with the MySQL password passed via `MYSQL_PWD` so it never leaves the pod or appears in local argv/logs.
- Per-tenant failures (unknown database, timeout, SQL error) are recorded and the run continues.
- Output: one merged `results.csv` (`mp, tenantid, name, tenant_db, <query columns…>`), plus `query.sql` and `report.md` (per-tenant status + error list) in a timestamped local run directory.

## Capabilities

### New Capabilities
- `tenant-db-query`: Read-only, confirmation-gated execution of one SQL query across a by-MP tenant list via the webui pod's MySQL, with merged CSV output and a per-tenant run report.

### Modified Capabilities
<!-- none -->

## Impact

- New files only, under `~/.claude/skills/tenant-db-query/` (`SKILL.md` + a Python runner script).
- Runtime dependency on `~/ns/git/script-utils/flags/feature_flag.py` (imports `CLUSTER` and `select_nsk_profile` so MP mapping has one source of truth), plus `kubectl` and `nsk` on PATH.
- Touches production tenant databases **read-only**; no writes, no provisioner calls.
