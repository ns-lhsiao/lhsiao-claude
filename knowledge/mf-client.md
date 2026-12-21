# mf-client (netskope-ng-base/frontends/mf-client)

## ENG-1356094 — Internet Security row must read `lseDeviceEvent.status`, not `status_v2` (2026-11-06)

- L3 mapping: `client_status` == Internet Security status == Tunnel status; `client_status_v2` = IS + NPA aggregate.
- Internet Security row: read `lse_event_status` (i.e. `lseDeviceEvent.status`), submit `client_status_v2`.
- All Client Status row: read `lse_event_status_v2`, submit `client_status`.
- Bug: `handleInternetSecurityStatus` originally read top-level `selectedDevice.last_event__status_v2` (aggregate) while the button label + status cell read service-level `lseDeviceEvent.status`. On OTP-disabled devices these diverge → button says "Enable" but handler submits `client_status_v2: 0`.
- First-pass fix wrongly pivoted everything to `status_v2` — that's the IS+NPA aggregate, not pure IS. Correct fix: all three (status cell, button label, `isEnabled` payload) read `lseDeviceEvent.status`.
- Test divergence case must set `last_seen_device_event.status='Disabled'` AND `last_seen_device_event.status_v2='Enabled'` (and top-level `last_event__status_v2='Enabled'`) to prove the handler ignores both aggregates.

## Run jest via `yarn test` (craco), never `npx jest` directly (2026-11-06)

- Symptom: `npx jest <path>` fails with `SyntaxError: Unexpected token 'export'` from
  `@netskope-ui/core/dist/es/index.js` (ESM inside a CJS-consumed package), or earlier with
  `ReferenceError: MutationObserver is not defined` when the suite needs the jsdom29 env.
- Root cause: mf-client is a CRA + craco repo. The CRA default jest config (babel transform,
  jsdom env, transformIgnorePatterns covering `@netskope-ui/*`) is only applied through
  `craco test`. Bare `npx jest` uses the minimal `jest` block in `package.json`, which lacks
  the CRA transform pipeline.
- Fix: always run `yarn test --testPathPattern="<name>"` (script is `craco test --watchAll=false`).
- Related: for suites that hit `MutationObserver is not defined`, add the docblock
  `/** @jest-environment <rootDir>/src/test-utils/jest-environment-jsdom29.js */` at the top
  of the test file (sibling suites already do this — see
  `src/components/SteeringConfigModal/PrivateAppsGatewaySelection.test.tsx`). The custom env
  uses `pretendToBeVisual: true` so `MutationObserver` is defined. mf-cfw has a similar
  custom-env trap — see [[mf-cfw]].

## Submodule bumps surface in the parent `netskope-ng-base` worktree

- `frontends/mf-client` is a git submodule of `netskope-ng-base`. Committing inside the
  submodule leaves the parent worktree with `M frontends/mf-client` until the parent is
  updated to point at the new submodule SHA. Boot-feature flow: do the feature work in the
  submodule's own branch (`pr/ENG-XXX/...`), push, PR against mf-client's `master`. Parent
  submodule bump is a separate, later step (usually handled by release tooling).

## tsc --noEmit baseline is ~300 pre-existing errors (2026-11-10)

- `npx tsc --noEmit` on mf-client `master` reports ~300 errors (TS2345 x299, TS2589 x1) across 26 files — template-literal types vs `i18n.t(string)`, unrelated to your change. Don't try to fix them; the `lint` script's `tsc` step is dead weight locally, CI gates on its own config.
- Correct use: run `npx tsc --noEmit` on BOTH the worktree and the primary checkout (same commit = same count), diff the counts. "No new errors" = same count, not zero. Verify your touched files contribute nothing via `npx tsc --noEmit 2>&1 | grep <your-file-names>` (empty = clean).
- Coverage baseline for reference: `DevicesFilters.tsx` sits at ~95% stmts / 86% branches with UNCOVERED lines only in the JIT-provisioning `processQuery`/`processCacheQuery` memos and `handlerWhenQueryStartsOrStopsPending` (lines ~174/184/219-221) — pre-existing gaps, not yours to close when validating a filter-mapping change.

## "Bump version" after a mf-app-core release = bump the `@netskope-ui/*` dependency (2026-11-17, ENG-1400286)

- User correction: after publishing a stable `@netskope-ui/filter`, "help me bump version for mf-client master" meant **raise the `@netskope-ui/filter` range in mf-client `package.json`**, NOT mf-client's own `version`. mf-client's own `[bump version] bump version to X` commits come from a github-actions bot PR (`nsbot/version-bump-X`) — never hand-roll one (wasted PR #1377, left in master). When "bump" is ambiguous, ask which package before touching anything.
- A dependency bump MUST update `yarn.lock` in the same PR. `package.json`-only (PR #1378 first push) fails CI `yarn install --frozen-lockfile --ignore-engines` with `error Your lockfile needs to be updated, but yarn was run with --frozen-lockfile` (lint/Cypress/sq_scan all red). Fix: in the worktree `yarn install --ignore-engines` (unsandboxed, ~40s; also runs `husky install`), commit `yarn.lock`. Expect transitive churn (core/combo-box...) — the new filter's deps get resolved too.
- Remotes: the submodule checkout `frontends/mf-client` only has `lhsiao` = `ns-lhsiao/mf-client` (fork). User wants PRs from an **in-repo branch**, not the fork: `git remote add upstream https://github.com/netSkope/mf-client.git`, `git fetch upstream master`, `git worktree add -b pr/ENG-X/slug <path> upstream/master`, `git push upstream <branch>`, `gh pr create --repo netSkope/mf-client --head <branch>` (no `owner:` prefix).
- **Remote layout drifts — check `git remote -v` before reading master.** As of 2026-12-21 `frontends/mf-client` has `origin` = fork `ns-lhsiao/mf-client` and `netskope` = upstream `netSkope/mf-client`. `origin/master` can lag/differ; triage must read `netskope/master` (`git fetch netskope master`). Release branches are `release/YYYYMM.N` on `netskope`; master gets squash "Release/YYYYMM.N" merges, so `merge-base --is-ancestor <feature-sha> release/<later>` says `no` even when the code is there — confirm with `git show <branch>:<file> | grep` instead.
- Who consumes the hook: mf-client uses `useGlobalQueryFieldOptions` only via `DevicesFilters` (`queryFieldKey="client_status"`). The Angular host seeds `window.ns.queryFieldOptions` (17 keys) so a filter bump is a no-op on devbox/real tenants unless the seed is blocked — see [[playwright]] for the unseeded repro.

## Fresh worktree commit: husky shim missing → prettier via primary node_modules + `--no-verify` (2026-12-18, ENG-1479417)

- Symptom: `git commit` in a new `mf-client-*` worktree (no `node_modules`) prints `.husky/pre-commit: line 2: .husky/_/husky.sh: No such file or directory` and the commit silently does NOT happen (log unchanged).
- lint-staged = `*.{js,jsx,ts,tsx}` eslint+prettier, `*.{css,md,json}` prettier. For a CI/docs-only change (py/md): `ln -s <primary>/node_modules node_modules`, run `node_modules/.bin/prettier --write <staged md/json>`, `rm node_modules`, then `git commit --no-verify`. Commitlint from primary can't load the worktree config (Node crash) → just hand-check the `ENG-NNN: subject` format.
- Self-close tooling tests: `python3 -m unittest discover -s .github/self-close/tests` (+ `.github/ai-review/tests`). No jest/yarn needed for `.github/` Python changes.

## self-close/eligibility "Self-close judge returned invalid output" = judge MODEL_ID drift (2026-12-18, ENG-1479417)

- Every PR since 2026-12-08 errored. Workflow conclusion still `success`; only the commit status says `error`. Debug path: `gh run view <id> --log` review job shows `Invalid judge output: <reason>` → `gh run download <id> -n self-close-result-<pr>` → `transcript.jsonl` `response.info` (`modelID`, `finish`, `structured`).
- Cause: #1414 bumped ai-review runtime (`structured.py` request body + `review.MODEL_ID`) to `kimi-k3p1-pro`; `sc_judge.MODEL_ID` was a separate `kimi-k3` literal → `parse_envelope` raised "Incomplete or unexpected assistant message" though the model returned a valid verdict. Fix (PR #1439): import `MODEL_ID` from `review` + contract test regexing `structured.py`'s requested `modelID`.
- Self-close tooling is checked out from `master` (`tooling_sha`), so a PR fixing self-close can't turn its own status green; `tool-tests` (runs proposed tooling) is the PR-level gate. Verify end-to-end on the next PR after merge. Replay locally: `parse_envelope(text, messages[0].parts[0].text)` with `sys.path` = self-close + ai-review dirs.

## commitlint format: `ENG-NNN: subject`, NOT `fix(ENG-NNN): ...` (2026-12-21, ENG-1472599)

- Repo CLAUDE.md example `fix(ENG-1234567): ...` is wrong: `commitlint-config-jira` parses the scope as taskId → `taskId must start with project key` + `commitStatus must be uppercase`. Use `ENG-1472599: skip stale ...` (same as PR title). Hook rejects before commit; just rewrite message.
