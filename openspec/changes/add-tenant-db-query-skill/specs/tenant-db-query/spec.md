## ADDED Requirements

### Requirement: Parse tenant list input
The skill SHALL accept a pasted tab- or multi-space-separated tenant list with a header row containing at least `tenantid` and `MP` (case-insensitive), and optional `name`, `ui_hostname`, `country`. Each row SHALL map to target database `tenant<tenantid>db`.

#### Scenario: Valid list parsed
- **WHEN** the user pastes rows `11166 Ternium ternium.goskope.com AR SJC1` and `9000 Inghams Enterprises Pty Ltd inghams.goskope.com AU SJC1` under the standard header
- **THEN** the skill produces two targets: `(sjc1, 11166, tenant11166db)` and `(sjc1, 9000, tenant9000db)` with names preserved including spaces

#### Scenario: Non-numeric tenant id
- **WHEN** a row has `tenantid` value `abc`
- **THEN** the summary lists it as a blocking input error and no queries run

### Requirement: Resolve MP to cluster
The skill SHALL normalize each MP value (trim, lowercase) and resolve it via the `CLUSTER` map imported from `~/ns/git/script-utils/flags/feature_flag.py`, along with its nsk profile from `select_nsk_profile`.

#### Scenario: Known MP
- **WHEN** MP is `SJC1`
- **THEN** it resolves to cluster `c4-sjc1` with profile `prod`

#### Scenario: Unknown MP blocks the run
- **WHEN** any row has an MP not present in `CLUSTER` (e.g. `XYZ9`)
- **THEN** the summary lists `Unknown MP: XYZ9` with its tenant ids, and the skill does not proceed to confirmation or execution

#### Scenario: feature_flag.py missing
- **WHEN** `~/ns/git/script-utils/flags/feature_flag.py` cannot be imported
- **THEN** the skill fails before printing a summary, naming the expected path

### Requirement: Enforce read-only SQL
The skill SHALL accept exactly one SQL statement whose first keyword is one of `SELECT`, `SHOW`, `DESCRIBE`, `DESC`, `EXPLAIN`, `WITH`, and SHALL reject any statement containing a write, DDL, session, or file keyword (`INSERT UPDATE DELETE REPLACE MERGE DROP ALTER CREATE TRUNCATE RENAME GRANT REVOKE CALL DO HANDLER LOAD LOCK UNLOCK SET USE INTO OUTFILE DUMPFILE`) outside comments and string literals.

#### Scenario: Plain SELECT accepted
- **WHEN** SQL is `SELECT var_name, var_value FROM global_vars WHERE var_name = 'update_mode';`
- **THEN** validation passes (the literal `'update_mode'` is ignored)

#### Scenario: Write rejected
- **WHEN** SQL is `UPDATE global_vars SET var_value='1'`
- **THEN** the summary shows a blocking `SQL not read-only` error and nothing runs

#### Scenario: Multiple statements rejected
- **WHEN** SQL is `SELECT 1; DELETE FROM users`
- **THEN** validation fails with `multiple statements`

#### Scenario: Column name containing a keyword
- **WHEN** SQL is `SELECT update_time FROM t`
- **THEN** validation passes because `update_time` is a single identifier, not the keyword `UPDATE`

### Requirement: Summary and confirmation gate
Before connecting to any cluster, the skill SHALL display a summary grouped by MP showing cluster name, nsk profile, tenant count, and per tenant `tenantid`, `tenant_db`, `name`, `ui_hostname`; plus the SQL verbatim, the total query count, the output directory, and a warning line listing production MPs. The skill SHALL NOT execute any query until the user explicitly confirms.

#### Scenario: User confirms
- **WHEN** the summary has no blocking errors and the user confirms
- **THEN** execution starts

#### Scenario: User declines
- **WHEN** the user declines or does not answer affirmatively
- **THEN** no cluster is contacted and no run directory with results is created

#### Scenario: Blocking errors present
- **WHEN** the summary contains any unknown MP, invalid tenant id, or SQL validation error
- **THEN** the skill lists all of them together and does not offer confirmation

### Requirement: Credential-safe in-pod execution
The skill SHALL execute each query inside the MP's webui pod via `bash -c`, reading MySQL credentials from `/opt/ns/common/remote/mysql` inside the pod and passing the password through the `MYSQL_PWD` environment variable. The password SHALL NOT appear in local process arguments, local files, or skill output.

#### Scenario: Password never local
- **WHEN** a query runs
- **THEN** the local `kubectl` argv contains only namespace, pod, the fixed script, the tenant DB name, and the SQL — no credential values

### Requirement: Continue on per-tenant failure
The skill SHALL record each tenant's outcome as `ok`, `empty`, or `error` (with a one-line reason) and SHALL continue with remaining tenants and MPs after any error.

#### Scenario: Tenant DB missing
- **WHEN** `tenant9495db` does not exist on the MP
- **THEN** tenant 9495 is recorded as `error: Unknown database 'tenant9495db'` and the next tenant runs

#### Scenario: MP unreachable
- **WHEN** no webui pod can be found for an MP even after one nsk kubeconfig refresh
- **THEN** every tenant in that MP is recorded as `error: MP unreachable` and the next MP runs

### Requirement: Merged CSV and run report
The skill SHALL write a timestamped run directory under `~/tenant-sql-runs/` containing `query.sql`, `results.csv`, and `report.md`. `results.csv` SHALL contain one header row `mp,tenantid,name,tenant_db,<query columns>` and the rows of every `ok` tenant, with RFC 4180 quoting and MySQL `NULL` written as empty. `report.md` SHALL list per-MP and per-tenant status, row counts, and a consolidated error list.

#### Scenario: Mixed outcomes
- **WHEN** tenant 11166 returns 2 rows, 9000 returns 0 rows, and 9495 errors
- **THEN** `results.csv` has a header plus 2 data rows (all `tenantid=11166`), and `report.md` shows 11166 ok (2), 9000 empty, 9495 error with reason

#### Scenario: Column mismatch
- **WHEN** a tenant returns a different column set than the first `ok` tenant
- **THEN** that tenant is recorded as `error: column mismatch` and its rows are not written to `results.csv`

### Requirement: Bulk limits
The skill SHALL block at summary time any tenant list longer than `--max-tenants` (default 200), and SHALL cap rows returned per tenant at `--max-rows` (default 10000) server-side via mysql `--safe-updates --select-limit`. A tenant whose row count equals the cap SHALL be reported as truncated.

#### Scenario: Too many tenants
- **WHEN** the pasted list has 250 tenants and `--max-tenants` is 200
- **THEN** the summary shows a blocking `tenant count 250 exceeds max 200` error and nothing runs

#### Scenario: Row cap reached
- **WHEN** a tenant query would return 50000 rows with `--max-rows` 10000
- **THEN** exactly 10000 rows are written for that tenant and `report.md` marks it `ok (truncated at 10000)`

### Requirement: Local audit log
Every `run` invocation SHALL append one line to `~/tenant-sql-runs/audit.log` containing timestamp, local user, run directory, MP list, tenant count, SQL sha256, and final status counts, without any credential values.

#### Scenario: Run audited
- **WHEN** a run completes with 2 ok and 1 error
- **THEN** `audit.log` gains one line with `ok=2 empty=0 error=1` and the SQL hash

### Requirement: Encoding safety
The skill SHALL decode query output as UTF-8 with replacement for invalid bytes and SHALL note in `report.md` any tenant where replacement occurred.

#### Scenario: Binary column
- **WHEN** a result cell contains invalid UTF-8 bytes
- **THEN** the run does not crash, the cell contains replacement characters, and the tenant's report row notes `non-UTF8 bytes replaced`
