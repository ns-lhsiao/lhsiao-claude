---
slug: traffic-simulator
title: Traffic Simulator (Simulate tab + History tab)
nav: Skope IT™ > Tools > Traffic Simulator
route: "#/traffic-simulator-page"
session: lrs-traffic-sim
kind: crud-page
renderer_matrix:
  - renderer: angular-shell + react-mf-cfw route
    when: "FF nplan6460_policy_simulator_enabled AND CF NPLAN6460_POLICY_SIMULATOR_ENABLED"
    present: ["mf-cfw remote entry contains /traffic-simulator-page route"]
    absent: ["empty mf-cfw mount (bundle predates route)"]
flags:
  globals_regex: "nplan6460|policy_simulator"
  balkan_keys: []
ff: [nplan6460_policy_simulator_enabled]
cf: [NPLAN6460_POLICY_SIMULATOR_ENABLED]
rbac_group: policy_simulator
rbac_mock:
  readonly: "GET /api/v2/rbac/roles/me with apiGroup policy_simulator = r"
  none: "GET /api/v2/rbac/roles/me -> apiGroups without policy_simulator"
probes:
  - /api/v2/policyanalyzer/simulate/history
  - /api/v2/policyanalyzer/analyze/last
critical_probes:
  - /api/v2/policyanalyzer/simulate/history
side_effects:
  - {action: "Run simulation (POST /simulate)", reversible: false, effect: "appends a run to simulate/history; rows cannot be deleted from UI"}
blocked_cases: {}
needs_design: {}
case_roles: {}
object_prefix: "(none: simulate runs are not user-named)"
mutation:
  creates: true
  cleanup: "POST /simulate appends one history row per call; no delete endpoint exposed in UI. Keep calls minimal."
apply_policy: none
open_questions:
  - "lhsiao.qa.boomskope.com deployed mf-cfw bundle predates /traffic-simulator-page (2026-10-15): page chrome mounts, mf-cfw element stays empty. Needs an integration-branch deploy (ENG-1274461) before UI cases can run."
  - "CF NPLAN6460_POLICY_SIMULATOR_ENABLED not directly readable from FE; inferred off since MFE bundle lacks route."
last_verified: 2026-10-15
---

# Traffic Simulator (Simulate page)

Source: mf-cfw `TrafficSimulatorPage` (PR #535) + `SimulateInputForm` / history tab (ENG-1270525/26/27).
API family `/api/v2/policyanalyzer/*` (canonical `/api/v2/...` after PR #561).
First fit check: 2026-10-15 on lhsiao.qa.boomskope.com — route reached, FF
`nplan6460_policy_simulator_enabled=1`, RBAC `policy_simulator=rw`, backend probes green
(simulate/history returns 7 prior runs), **but deployed mf-cfw bundle does not yet include
`/traffic-simulator-page`** (nav chrome mounts via webui integration branch, MFE renders empty).
No UI-level case can run against this tenant until the integration branch is deployed.

## Cases

| ID | Title | Pri | Mutates | Baseline (last observed) | qe_ref |
|---|---|---|---|---|---|
| TS-01 | Simulator tab mounts w/ PageHeader | P0 | N | BLOCKED: MFE bundle missing route |  |
| TS-02 | History tab mounts, table loads from GET /simulate/history | P0 | N | BLOCKED: MFE bundle missing route |  |
| TS-03 | Run simulation happy path (POST /simulate) | P0 | Y | BLOCKED |  |
| TS-04 | Form validation (empty criteria) | P0 | N | BLOCKED |  |
| TS-05 | Error dialect: 200 + success:false → toast bottom-right | P0 | N | BLOCKED |  |
| TS-06 | Double-submit lock (same-frame) | P1 | N | BLOCKED |  |
| TS-07 | 403/503 → toast bottom-right | P1 | N | BLOCKED |  |
| TS-08 | History row → detail expand | P1 | N | BLOCKED |  |
| TS-09 | Tab switch destroys in-flight form state | P2 | N | BLOCKED |  |
| TS-10 | RBAC none → route hidden / denied | P0 | N | BLOCKED |  |
