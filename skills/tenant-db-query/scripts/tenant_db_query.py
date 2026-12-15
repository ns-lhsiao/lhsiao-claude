#!/usr/bin/env python3
"""Run one read-only SQL query across a by-MP tenant list via each MP's webui pod.

Subcommands:
  plan  --tenants FILE --sql FILE   validate + print by-MP summary (no cluster contact)
  run   --tenants FILE --sql FILE   re-validate, then execute and write run dir

Exit codes: 0 ok, 2 blocking validation errors, 3 setup failure (feature_flag.py import).
Password never leaves pod: creds read in-pod, passed to mysql via MYSQL_PWD.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

FEATURE_FLAG_DIR = Path.home() / "ns" / "git" / "script-utils" / "flags"
DEFAULT_OUT_ROOT = Path.home() / "tenant-sql-runs"
DEFAULT_TIMEOUT = 120
DEFAULT_MAX_TENANTS = 200
DEFAULT_MAX_ROWS = 10000

ALLOWED_FIRST = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH"}
DENIED = {
    "INSERT", "UPDATE", "DELETE", "REPLACE", "MERGE", "DROP", "ALTER", "CREATE",
    "TRUNCATE", "RENAME", "GRANT", "REVOKE", "CALL", "DO", "HANDLER", "LOAD",
    "LOCK", "UNLOCK", "SET", "USE", "INTO", "OUTFILE", "DUMPFILE",
}

# In-pod script. $1=db $2=sql $3=max_rows. Creds stay in pod; MYSQL_PWD not argv.
# init-command forces read-only txn: extra layer under validator.
POD_SCRIPT = r'''
c=/opt/ns/common/remote/mysql
if command -v jq >/dev/null 2>&1; then
  g() { jq -r ".$1" "$c"; }
else
  g() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$c" "$1"; }
fi
MYSQL_PWD="$(g password)" || exit 97
export MYSQL_PWD
exec mysql -h "$(g host)" -P "$(g port)" -u "$(g user)" \
  --batch --safe-updates --select-limit="$3" \
  --init-command="SET SESSION TRANSACTION READ ONLY" \
  -D "$1" -e "$2"
'''


# ---------------------------------------------------------------- MP mapping

class SetupError(Exception):
    pass


def load_cluster_map():
    """Import CLUSTER + select_nsk_profile from feature_flag.py (single source of truth)."""
    path = FEATURE_FLAG_DIR / "feature_flag.py"
    if not path.is_file():
        raise SetupError(f"feature_flag.py not found at {path} (needed for CLUSTER map)")
    sys.path.insert(0, str(FEATURE_FLAG_DIR))
    try:
        from feature_flag import CLUSTER, select_nsk_profile  # type: ignore
    except Exception as e:  # noqa: BLE001
        raise SetupError(f"cannot import CLUSTER/select_nsk_profile from {path}: {e}") from e
    return CLUSTER, select_nsk_profile


# ---------------------------------------------------------------- tenant list

@dataclass
class Tenant:
    tenantid: str
    mp: str  # normalized
    name: str = ""
    ui_hostname: str = ""
    country: str = ""
    line: int = 0

    @property
    def db(self) -> str:
        return f"tenant{self.tenantid}db"


def _split(line: str) -> list[str]:
    if "\t" in line:
        return [c.strip() for c in line.split("\t")]
    return [c.strip() for c in re.split(r"\s{2,}", line.strip())]


def parse_tenants(text: str) -> tuple[list[Tenant], list[str]]:
    """Header-driven parse. Tab or 2+ spaces; fallback single-space w/ name as only spaced field."""
    errors: list[str] = []
    lines = [(i, l.rstrip("\r\n")) for i, l in enumerate(text.splitlines(), 1) if l.strip()]
    if not lines:
        return [], ["tenant list is empty"]
    hdr_no, hdr_line = lines[0]
    cols = [c.lower() for c in _split(hdr_line)]
    if len(cols) == 1:
        cols = [c.lower() for c in hdr_line.split()]
    for req in ("tenantid", "mp"):
        if req not in cols:
            return [], [f"header (line {hdr_no}) missing required column '{req}': {hdr_line!r}"]
    tenants: list[Tenant] = []
    for no, line in lines[1:]:
        cells = _split(line)
        if len(cells) != len(cols):
            cells = _fallback_split(line, cols)
        if cells is None or len(cells) != len(cols):
            errors.append(f"line {no}: expected {len(cols)} columns, cannot split: {line!r}")
            continue
        row = dict(zip(cols, cells))
        tid = row["tenantid"].strip()
        if not tid.isdigit():
            errors.append(f"line {no}: tenantid {tid!r} is not numeric")
            continue
        tenants.append(Tenant(
            tenantid=str(int(tid)), mp=row["mp"].strip().lower(),
            name=row.get("name", ""), ui_hostname=row.get("ui_hostname", ""),
            country=row.get("country", ""), line=no,
        ))
    return tenants, errors


def _fallback_split(line: str, cols: list[str]) -> Optional[list[str]]:
    """Single-space paste: every col but `name` is one token; name absorbs the rest."""
    toks = line.split()
    if "name" not in cols or len(toks) < len(cols):
        return None
    i = cols.index("name")
    right = len(cols) - i - 1
    left_toks, rest = toks[:i], toks[i:]
    name_toks = rest[: len(rest) - right] if right else rest
    right_toks = rest[len(rest) - right:] if right else []
    return left_toks + [" ".join(name_toks)] + right_toks


# ---------------------------------------------------------------- SQL validator

def strip_sql(sql: str) -> tuple[str, list[str]]:
    """Replace comments, string literals, quoted identifiers with spaces. Returns (stripped, errors)."""
    out: list[str] = []
    errs: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "*":
            if i + 2 < n and sql[i + 2] in "!+":
                errs.append("executable/hint comment (/*! or /*+) not allowed")
            end = sql.find("*/", i + 2)
            if end == -1:
                errs.append("unterminated /* comment")
                break
            out.append(" ")
            i = end + 2
        elif ch == "#" or (ch == "-" and nxt == "-" and (i + 2 >= n or sql[i + 2] in " \t\r\n")):
            end = sql.find("\n", i)
            out.append(" ")
            i = n if end == -1 else end
        elif ch in ("'", '"', "`"):
            q = ch
            j = i + 1
            closed = False
            while j < n:
                if sql[j] == "\\" and q != "`":
                    j += 2
                    continue
                if sql[j] == q:
                    if j + 1 < n and sql[j + 1] == q:  # doubled quote
                        j += 2
                        continue
                    closed = True
                    break
                j += 1
            if not closed:
                errs.append(f"unterminated {q} quote")
                break
            out.append(" x " if q == "`" else " '' ")
            i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out), errs


def validate_sql(sql: str) -> list[str]:
    """Return blocking errors; empty list = read-only single statement."""
    if not sql.strip():
        return ["SQL is empty"]
    stripped, errs = strip_sql(sql)
    if errs:
        return [f"SQL not read-only: {e}" for e in errs]
    if "\\" in stripped:
        return ["SQL not read-only: backslash outside literal (mysql client command)"]
    parts = stripped.split(";")
    if any(p.strip() for p in parts[1:]):
        return ["SQL not read-only: multiple statements"]
    body = parts[0]
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_$]*", body)
    if not words:
        return ["SQL is empty"]
    errors = []
    first = words[0].upper()
    if first not in ALLOWED_FIRST:
        errors.append(f"SQL not read-only: first keyword {first} not in {sorted(ALLOWED_FIRST)}")
    bad = sorted({w.upper() for w in words if w.upper() in DENIED})
    if bad:
        errors.append(f"SQL not read-only: denied keyword(s) {', '.join(bad)}")
    return errors


# ---------------------------------------------------------------- plan

@dataclass
class Plan:
    tenants: list[Tenant]
    sql: str
    groups: dict[str, list[Tenant]] = field(default_factory=dict)
    clusters: dict[str, str] = field(default_factory=dict)
    profiles: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def build_plan(tenant_text: str, sql: str, cluster_map: dict, profile_fn, max_tenants: int) -> Plan:
    tenants, errors = parse_tenants(tenant_text)
    plan = Plan(tenants=tenants, sql=sql, errors=list(errors))
    n_rows = len(tenants) + sum(1 for e in errors if e.startswith("line "))
    if n_rows > max_tenants:
        plan.errors.append(f"tenant count {n_rows} exceeds max {max_tenants}")
    unknown: dict[str, list[str]] = {}
    seen: set[tuple[str, str]] = set()
    for t in tenants:
        key = (t.mp, t.tenantid)
        if key in seen:
            plan.errors.append(f"line {t.line}: duplicate tenant {t.tenantid} on {t.mp}")
        seen.add(key)
        if t.mp not in cluster_map:
            unknown.setdefault(t.mp, []).append(t.tenantid)
            continue
        plan.groups.setdefault(t.mp, []).append(t)
        plan.clusters[t.mp] = cluster_map[t.mp][0]
        plan.profiles[t.mp] = profile_fn(t.mp)
    for mp, ids in unknown.items():
        plan.errors.append(f"Unknown MP: {mp or '<empty>'} (tenants {', '.join(ids)})")
    plan.errors.extend(validate_sql(sql))
    return plan


def render_summary(plan: Plan, out_root: Path, max_rows: int, timeout: int) -> str:
    L: list[str] = ["=" * 72, "TENANT DB QUERY — SUMMARY (no cluster contacted yet)", "=" * 72]
    for mp, ts in plan.groups.items():
        L.append(f"\nMP {mp}  cluster={plan.clusters[mp]}  profile={plan.profiles[mp]}  "
                 f"kubeconfig=~/.nsk/{plan.clusters[mp]}.yaml  tenants={len(ts)}")
        for t in ts:
            L.append(f"  {t.tenantid:>8}  {t.db:<20}  {t.name[:40]:<40}  {t.ui_hostname}")
    L.append("\nSQL (verbatim):")
    L.extend("  " + l for l in plan.sql.strip().splitlines())
    total = sum(len(v) for v in plan.groups.values())
    L.append(f"\nTotal queries: {total} across {len(plan.groups)} MP(s)")
    L.append(f"Limits: max-rows/tenant={max_rows} (server-side select-limit), timeout={timeout}s")
    L.append(f"Output: {out_root}/<timestamp>/  (results.csv, report.md, query.sql, tenants.tsv)")
    prod = [mp for mp in plan.groups if plan.profiles[mp] == "prod"]
    if prod:
        L.append(f"\n!! PRODUCTION MPs: {', '.join(prod)} — queries hit live customer DBs (read-only)")
    if plan.errors:
        L.append(f"\nBLOCKING ERRORS ({len(plan.errors)}) — fix input; nothing will run:")
        L.extend(f"  - {e}" for e in plan.errors)
    else:
        L.append("\nNo blocking errors. Awaiting explicit confirmation before `run`.")
    return "\n".join(L)


# ---------------------------------------------------------------- execution

def _kube_env(cluster: str) -> dict:
    env = os.environ.copy()
    env["KUBECONFIG"] = str(Path.home() / ".nsk" / f"{cluster}.yaml")
    return env


def find_pod(env: dict) -> Optional[tuple[str, str]]:
    try:
        r = subprocess.run(
            ["kubectl", "get", "pods", "-l", "pod=webui", "-A",
             "-o", "jsonpath={.items[0].metadata.namespace},{.items[0].metadata.name}"],
            env=env, capture_output=True, text=True, timeout=60,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    parts = r.stdout.strip().split(",")
    if r.returncode != 0 or len(parts) != 2 or not all(parts):
        return None
    return parts[0], parts[1]


def resolve_pod(mp: str, cluster: str, profile: str) -> tuple[Optional[tuple[str, str]], dict]:
    env = _kube_env(cluster)
    pod = find_pod(env)
    if pod is None:
        print(f"  [{mp}] no webui pod; refreshing kubeconfig via nsk ({profile}) …", flush=True)
        try:
            subprocess.run(["nsk", "cluster", "kubeconfig", f"--name={cluster}", f"--profile={profile}"],
                           env=env, check=True, timeout=300)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
            print(f"  [{mp}] nsk refresh failed: {e}", flush=True)
        pod = find_pod(env)
    return pod, env


def kubectl_argv(ns: str, pod: str, db: str, sql: str, max_rows: int) -> list[str]:
    # No -t/-i: no TTY → no CR line endings.
    return ["kubectl", "exec", "-n", ns, pod, "--", "bash", "-c", POD_SCRIPT, "_", db, sql, str(max_rows)]


def unescape_cell(cell: str) -> str:
    if cell == "NULL":
        return ""
    if "\\" not in cell:
        return cell
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "0": "\0", "\\": "\\"}.get(m.group(1), m.group(1)), cell)


@dataclass
class Result:
    tenant: Tenant
    status: str = "error"  # ok | empty | error
    rows: int = 0
    reason: str = ""
    truncated: bool = False
    replaced: bool = False


_STDERR_NOISE = ("[Warning]", "Defaulted container", "Unable to use a TTY")


def _first_err_line(stderr: str) -> str:
    # Skip kubectl/mysql noise; prefer mysql "ERROR nnnn" line.
    lines = [l.strip() for l in stderr.splitlines()
             if l.strip() and not any(n in l for n in _STDERR_NOISE)]
    for l in lines:
        if l.startswith("ERROR"):
            return l[:300]
    return lines[0][:300] if lines else ""


def run_tenant(t: Tenant, ns: str, pod: str, env: dict, sql: str, max_rows: int, timeout: int,
               state: dict, writer, mp: str) -> Result:
    res = Result(tenant=t)
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.run(kubectl_argv(ns, pod, t.db, sql, max_rows), env=env,
                               stdout=out, stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            res.reason = f"timeout after {timeout}s"
            return res
        stderr = p.stderr.decode("utf-8", errors="replace")
        if p.returncode != 0:
            res.reason = _first_err_line(stderr) or f"exit {p.returncode}"
            return res
        out.seek(0)
        header: Optional[list[str]] = None
        for raw in out:
            line = raw.rstrip(b"\n")
            text = line.decode("utf-8", errors="replace")
            if "�" in text and b"\xef\xbf\xbd" not in line:
                res.replaced = True
            cells = [unescape_cell(c) for c in text.split("\t")]
            if header is None:
                header = cells
                if state.get("cols") is None:
                    state["cols"] = header
                    writer.writerow(["mp", "tenantid", "name", "tenant_db"] + header)
                elif state["cols"] != header:
                    res.reason = f"column mismatch ({', '.join(header)})"
                    return res
                continue
            writer.writerow([mp, t.tenantid, t.name, t.db] + cells)
            res.rows += 1
    res.status = "ok" if res.rows else "empty"
    res.truncated = res.rows >= max_rows
    return res


def _label(r: Result) -> str:
    if r.status == "ok":
        return f"ok (truncated at {r.rows})" if r.truncated else f"ok ({r.rows})"
    if r.status == "empty":
        return "empty"
    return f"error: {r.reason}"


def write_report(run_dir: Path, plan: Plan, results: list[Result], started: str, aborted: str = "") -> None:
    c = _counts(results)
    L = [f"# Tenant DB query run — {started}", "",
         "> **This directory holds customer data. Delete it when done:** "
         f"`rm -r {run_dir}`", ""]
    if aborted:
        L += [f"**Run aborted:** {aborted}", ""]
    L += [f"Totals: ok={c['ok']} empty={c['empty']} error={c['error']} "
          f"(of {sum(len(v) for v in plan.groups.values())} planned)", "",
          "## SQL", "", "```sql", plan.sql.strip(), "```", ""]
    by_mp: dict[str, list[Result]] = {}
    for r in results:
        by_mp.setdefault(r.tenant.mp, []).append(r)
    for mp, rs in by_mp.items():
        L += [f"## MP `{mp}` — cluster `{plan.clusters.get(mp, '?')}`", "",
              "| tenantid | tenant_db | name | status | rows | notes |",
              "|---|---|---|---|---|---|"]
        for r in rs:
            notes = "non-UTF8 bytes replaced" if r.replaced else ""
            name = r.tenant.name.replace("|", "\\|")
            L.append(f"| {r.tenant.tenantid} | {r.tenant.db} | {name} | {_label(r).replace('|', '/')} | {r.rows} | {notes} |")
        L.append("")
    errs = [r for r in results if r.status == "error"]
    L += ["## Errors", ""]
    L += [f"- `{r.tenant.mp}` {r.tenant.tenantid} ({r.tenant.db}): {r.reason}" for r in errs] or ["None."]
    (run_dir / "report.md").write_text("\n".join(L) + "\n")


def _counts(results: list[Result]) -> dict:
    return {k: sum(1 for r in results if r.status == k) for k in ("ok", "empty", "error")}


def audit(out_root: Path, run_dir: Optional[Path], plan: Plan, results: list[Result], status: str) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    c = _counts(results)
    line = "\t".join([
        dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        f"user={getpass.getuser()}",
        f"dir={run_dir or '-'}",
        f"mps={','.join(plan.groups) or '-'}",
        f"tenants={len(plan.tenants)}",
        f"sql_sha256={hashlib.sha256(plan.sql.encode()).hexdigest()}",
        f"status={status}",
        f"ok={c['ok']} empty={c['empty']} error={c['error']}",
    ])
    with open(out_root / "audit.log", "a") as f:
        f.write(line + "\n")


def do_run(plan: Plan, tenants_file: Path, out_root: Path, max_rows: int, timeout: int) -> int:
    if plan.errors:
        print("Refusing to run: blocking errors present (run `plan` to see them):", file=sys.stderr)
        for e in plan.errors:
            print(f"  - {e}", file=sys.stderr)
        audit(out_root, None, plan, [], "refused")
        return 2
    started = dt.datetime.now().strftime("%Y-%m-%dT%H%M%S")
    run_dir = out_root / started
    run_dir.mkdir(parents=True, exist_ok=False)
    os.chmod(run_dir, 0o700)
    shutil.copyfile(tenants_file, run_dir / "tenants.tsv")
    (run_dir / "query.sql").write_text(plan.sql)
    results: list[Result] = []
    state: dict = {"cols": None}
    aborted = ""
    try:
        with open(run_dir / "results.csv", "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)  # RFC 4180 minimal quoting
            for mp, ts in plan.groups.items():
                cluster, profile = plan.clusters[mp], plan.profiles[mp]
                print(f"\n== MP {mp} ({cluster}, {profile}) — {len(ts)} tenant(s)", flush=True)
                pod, env = resolve_pod(mp, cluster, profile)
                if pod is None:
                    for t in ts:
                        results.append(Result(tenant=t, reason="MP unreachable"))
                    print(f"  [{mp}] MP unreachable — {len(ts)} tenant(s) marked error", flush=True)
                    continue
                ns, podname = pod
                print(f"  pod {ns}/{podname}", flush=True)
                for t in ts:
                    r = run_tenant(t, ns, podname, env, plan.sql, max_rows, timeout, state, writer, mp)
                    results.append(r)
                    fh.flush()
                    print(f"  {t.tenantid:>8} {t.db:<20} {_label(r)}", flush=True)
            if state["cols"] is None:
                writer.writerow(["mp", "tenantid", "name", "tenant_db"])
    except KeyboardInterrupt:
        aborted = "interrupted by user"
    finally:
        write_report(run_dir, plan, results, started, aborted)
        audit(out_root, run_dir, plan, results, "aborted" if aborted else "done")
    c = _counts(results)
    print(f"\nDone: ok={c['ok']} empty={c['empty']} error={c['error']}")
    print(f"Run dir: {run_dir}\n  results.csv: {run_dir / 'results.csv'}\n  report.md:   {run_dir / 'report.md'}")
    errs = [r for r in results if r.status == "error"]
    if errs:
        print("Errors:")
        for r in errs:
            print(f"  - {r.tenant.mp} {r.tenant.tenantid}: {r.reason}")
    return 130 if aborted else 0


# ---------------------------------------------------------------- CLI

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--tenants", required=True, type=Path, help="tenant list file (header row required)")
        s.add_argument("--sql", required=True, type=Path, help="file with one read-only SQL statement")
        s.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT)
        s.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="per-tenant seconds")
        s.add_argument("--max-tenants", type=int, default=DEFAULT_MAX_TENANTS)
        s.add_argument("--max-rows", type=int, default=DEFAULT_MAX_ROWS, help="per-tenant server-side cap")
    a = ap.parse_args(argv)
    try:
        cluster_map, profile_fn = load_cluster_map()
    except SetupError as e:
        print(f"SETUP ERROR: {e}", file=sys.stderr)
        return 3
    plan = build_plan(a.tenants.read_text(), a.sql.read_text(), cluster_map, profile_fn, a.max_tenants)
    if a.cmd == "plan":
        print(render_summary(plan, a.out_root, a.max_rows, a.timeout))
        return 2 if plan.errors else 0
    return do_run(plan, a.tenants, a.out_root.expanduser(), a.max_rows, a.timeout)


if __name__ == "__main__":
    sys.exit(main())
