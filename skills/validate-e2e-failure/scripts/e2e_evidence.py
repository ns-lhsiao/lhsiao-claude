#!/usr/bin/env python3
"""Evidence helpers for the validate-e2e-failure skill (stdlib + `gh` only).

Subcommands:
  history    Last N nightly results for one test, from the gh-pages-data
             history branch (history/index.json + history/<run_id>.json).
             Prints JSON: per-run rows + failure rate p + recommended N.
  run-count  How many times a test executed / passed / failed in a GH Actions
             run, parsed from the job log. run-any-tenant uploads junit only on
             failure, so a green run's proof must come from the log.

Usage:
  e2e_evidence.py history  --test tests/a/test_b.py::test_c [--limit 10] [--schedule nightly]
  e2e_evidence.py run-count --run 46610174841 --test test_c
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from typing import Any

REPO = "netskope-qe/vanguard"
HISTORY_REF = "gh-pages-data"
CONFIDENCE = 0.05  # target false-pass probability (1-p)^N
N_CAP = 10
N_DEFAULT = 5


def _gh_raw(path: str) -> Any:
    out = subprocess.run(
        ["gh", "api", f"repos/{REPO}/contents/{path}?ref={HISTORY_REF}", "-H", "Accept: application/vnd.github.raw"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def _split_test(test: str) -> tuple[str | None, str]:
    """`tests/x.py::test_y[param]` -> ("tests/x.py", "test_y"); bare name -> (None, name)."""
    path, _, name = test.rpartition("::")
    base = re.split(r"[\[@]", name or test, maxsplit=1)[0]
    return (path or None), base


def recommend_n(p: float | None) -> dict[str, Any]:
    """Smallest N with (1-p)^N < CONFIDENCE, capped; flags statistical-weak."""
    if p is None or p <= 0:
        return {"n": N_DEFAULT, "basis": "no failures in history -> default", "weak": False}
    if p >= 1:
        return {"n": 1, "basis": "deterministic failure (p=1)", "weak": False}
    need = math.ceil(math.log(CONFIDENCE) / math.log(1 - p))
    n = max(1, min(need, N_CAP))
    return {"n": n, "basis": f"(1-{p:.2f})^N<{CONFIDENCE} needs N={need}", "weak": need > N_CAP}


def cmd_history(args: argparse.Namespace) -> int:
    path, base = _split_test(args.test)
    index = sorted(_gh_raw("history/index.json"), key=lambda r: r["started_at"], reverse=True)
    if args.schedule:
        index = [r for r in index if r.get("schedule") == args.schedule]
    rows: list[dict[str, Any]] = []
    for run in index:
        if len(rows) >= args.limit:
            break
        data = _gh_raw(f"history/{run['run_id']}.json")
        hits = []
        leg: dict[str, Any] = {}
        for area in data.get("areas", {}).values():
            for fpath, f in area.get("files", {}).items():
                if path and fpath != path:
                    continue
                for t in f.get("tests", []):
                    if re.split(r"[\[@]", t["name"], maxsplit=1)[0] == base:
                        hits.append((area.get("environment"), t))
                        leg = area
        if not hits:
            continue  # test not in this run (leg skipped / area off)
        statuses = [t["status"] for _, t in hits]
        failed = [t for _, t in hits if t["status"] in ("failed", "error")]
        leg_health = None
        if failed:
            # Co-failure signal: high leg/stack fail ratio that night -> ENV leaning.
            leg_tests = [t for f in leg.get("files", {}).values() for t in f.get("tests", [])]
            leg_failed = [t for t in leg_tests if t["status"] in ("failed", "error")]
            run_tests = [
                t
                for a in data.get("areas", {}).values()
                for f in a.get("files", {}).values()
                for t in f.get("tests", [])
            ]
            run_failed = sum(t["status"] in ("failed", "error") for t in run_tests)
            leg_health = {
                "leg": leg.get("name"),
                "leg_failed": f"{len(leg_failed)}/{len(leg_tests)}",
                "run_failed": f"{run_failed}/{len(run_tests)}",
            }
        rows.append(
            {
                "run_id": run["run_id"],
                "schedule": run.get("schedule"),
                "started_at": run["started_at"],
                "commit": run["commit"][:9],
                "run_url": run["run_url"],
                "environment": hits[0][0],
                "status": "failed" if failed else ("passed" if "passed" in statuses else statuses[0]),
                "retries": sum(t.get("retries", 0) for _, t in hits),
                "failure_excerpt": (failed[0].get("failure_excerpt") or "")[:300] if failed else None,
                "rp_url": hits[0][1].get("rp_test_item_url"),
                "night_health": leg_health,
            }
        )
    counted = [r for r in rows if r["status"] in ("passed", "failed")]
    p = (sum(r["status"] == "failed" for r in counted) / len(counted)) if counted else None
    by_commit: dict[str, set[str]] = {}
    for r in counted:
        by_commit.setdefault(r["commit"], set()).add(r["status"])
    intermittent = [c for c, s in by_commit.items() if s == {"passed", "failed"}]
    print(
        json.dumps(
            {
                "test": args.test,
                "runs": rows,
                "failure_rate_p": p,
                "intermittent_same_commit": intermittent,
                "recommended": recommend_n(p),
            },
            indent=2,
        )
    )
    return 0


_RESULT = re.compile(r"\b(PASSED|FAILED|ERROR)\s+(\S+)")
_SUMMARY = re.compile(r"=+ (.*?(?:passed|failed|error|no tests ran).*?) in [\d.]+s")


def cmd_run_count(args: argparse.Namespace) -> int:
    _, base = _split_test(args.test)
    view = json.loads(
        subprocess.run(
            ["gh", "run", "view", str(args.run), "-R", REPO, "--json", "status,conclusion,headBranch,jobs,url"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    log = subprocess.run(
        ["gh", "run", "view", str(args.run), "-R", REPO, "--log"], capture_output=True, text=True
    ).stdout
    counts = {"PASSED": 0, "FAILED": 0, "ERROR": 0}
    seen: set[tuple[str, str]] = set()
    for m in _RESULT.finditer(log):
        word, nodeid = m.group(1), m.group(2)
        name = nodeid.rpartition("::")[2]
        if re.split(r"[\[@]", name, maxsplit=1)[0] == base and (word, nodeid) not in seen:
            seen.add((word, nodeid))
            counts[word] += 1
    summary = _SUMMARY.findall(log)
    jobs = {j["name"]: j["conclusion"] for j in view.get("jobs", [])}
    executed = sum(counts.values())
    expected = args.expect
    verdict = "INCONCLUSIVE"
    if view.get("status") == "completed" and executed:
        if expected is not None and executed != expected:
            verdict = "INCONCLUSIVE"
        elif counts["FAILED"] or counts["ERROR"]:
            verdict = "RED"
        else:
            verdict = "GREEN"
    print(
        json.dumps(
            {
                "run": view.get("url"),
                "branch": view.get("headBranch"),
                "status": view.get("status"),
                "conclusion": view.get("conclusion"),
                "jobs": jobs,
                "executed": executed,
                "expected": expected,
                "passed": counts["PASSED"],
                "failed": counts["FAILED"] + counts["ERROR"],
                "pytest_summary": summary[-1] if summary else None,
                "verdict": verdict,
            },
            indent=2,
        )
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("history")
    h.add_argument("--test", required=True, help="nodeid (path::name) or bare test name")
    h.add_argument("--limit", type=int, default=10)
    h.add_argument("--schedule", help="nightly / balkan / ... (default: all)")
    h.set_defaults(func=cmd_history)
    r = sub.add_parser("run-count")
    r.add_argument("--run", required=True, type=int)
    r.add_argument("--test", required=True)
    r.add_argument("--expect", type=int, help="expected executions (N); mismatch -> INCONCLUSIVE")
    r.set_defaults(func=cmd_run_count)
    args = ap.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
