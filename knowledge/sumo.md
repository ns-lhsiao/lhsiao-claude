# Sumo Logic

## Partition retention: read it, don't guess

- `GET {api_url}/api/v1/partitions?limit=1000` (creds from `~/.claude/connections/sumo.json`) returns every
  partition with `retentionPeriod` (days), `analyticsTier`, `newRetentionPeriod`/`retentionEffectiveAt`
  (pending change). Metadata only, **not billed** — safe outside the `sumo-query` gate (the gate exists for
  search-job scan cost). Single page (942 partitions, no `next`) as of 2026-12-17.
- Measured 2026-12-17 (all `infrequent` tier, no pending changes):
  - 60 days: `ch_zur2_debug`, `de_fra2_debug`, `in_bom3_debug`, `sg_sin2_debug`, `uk_lon3_debug`, `us_dfw3_debug`
  - 14 days: `au_mel2_debug`, `de_fr4_debug`, `nl_am2_debug`, `sa_ruh1_debug`, `us_sjc1_debug`,
    `us_sjc2_debug`, `us_sv5_debug`, all `aws_eks_cpcs_*_prod_debug`
  - 7 days: NPE `qa01/stg01/npa01/perf01_webui_debug`
  - 90 days: `sumologic_audit`, `sumologic_audit_events` (who searched/exported what — caps any
    "did anyone read these logs" investigation at 90 days)
- **Trap:** the `sumo-query` skill's `clusters.md` previously claimed ~2-day MP retention with no source.
  Wrong. Always re-check via the partitions API before planning a historical sweep or claiming an event
  is (un)reachable.

## Cost sizing for historical sweeps

- Proxy rate ≈ $0.00234 per cluster-window-minute → ~$3.37 per cluster-day.
- Full sweep of all 13 prod MP `*_debug` at actual retention = 6×60 + 7×14 = 458 cluster-days ≈ $1,550
  (+ ~$520 if the 11 Crane EKS partitions are included). Prefer DB/audit-derived event timestamps and
  ±5 min targeted windows; use `| count by` so secret-bearing lines are never fetched.
- Worked example: ENG-1363473 (CloudTap Vault write secrets in webui logs) — report in
  `all-html/eng-1363473-cloudtap-secret-logging/`.
