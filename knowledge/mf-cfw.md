# mf-cfw: CI & Playwright

## mf-cfw CI: "Unit tests" job failure is often the SonarQube gate, not Jest

- **The mf-cfw "Unit tests" CI job runs `yarn test:coverage` THEN a SonarQube scan in the same job; a red "Unit tests" with `Process completed with exit code 3` at the `Scan Code` step means the SQ quality gate failed, NOT that any Jest suite failed.** All suites can be green (`Test Suites: N passed`) while the job is red. Tell: the failing step is `Scan Code`, and the log tail shows `ERROR QUALITY GATE STATUS: FAILED` + `EXECUTION FAILURE` + `exit code 3`. Read the exact failing condition from the SQ PR comment (`gh pr view N --json comments`), e.g. `66.7% Coverage on New Code (required ≥ 90%)`. mf-cfw new-code coverage gate = **90%**. Fix = add direct unit tests for the uncovered new files. Common gap: per-page `api.ts`/`query.ts`/`store.ts` modules only get indirect coverage via the component test, which isn't enough — each needs its own `__tests__` suite (api: `jest.mock('~/api/api')` + assert endpoint/payload; query: `renderHook` + `QueryClientProvider` wrapper, assert success/error/cache-seed; store: import valtio proxy, assert default + setter). Confirmed 2026-08-05 (ENG-1118307, PR #488).

## mf-cfw Playwright / Cypress

- **mf-cfw webpack dev bundle too heavy for Playwright's isolated Chromium.** Both `cypress run --headed` (Electron OOM) and Playwright vs. dev server crash before any test runs — V8 heap limit, renderer crash. Fix: serve a static prod build with `DISABLE_ESLINT_PLUGIN=true yarn build` then `serve -s build -p 3500`. Playwright against the static build works cleanly.
  - **Update 2026-09-16**: Playwright against the plain `yarn start` dev server worked fine, no crash, when the harness route mounted just one small isolated component (no full page's worth of providers/data). The OOM above is likely specific to loading a heavier real page (auth/RBAC/query providers, big tables) through the dev bundle, not a blanket "dev server + Playwright" incompatibility — try the dev server directly for lightweight component-level harnesses before reaching for the static-build workaround.
- **Default dev port 8014 (from `.env`) can already be occupied by a different worktree's long-lived stale server** (`lsof -i :8014` showed a process alive 4+ days, `cwd` pointing at a sibling `mf-cfw-eng-*` worktree). `craco start` silently no-ops with "Something is already running on port 8014" instead of erroring, so `curl localhost:8014` "succeeds" against the WRONG worktree's build. Don't kill an unrecognized long-running process — use an alternate port instead: `PORT=8114 WDS_SOCKET_PORT=8114 yarn start`. Confirmed 2026-09-16 (ENG-1266586).
- **`DISABLE_ESLINT_PLUGIN=true` required for mf-cfw prod build** when a circular import exists. ESLint `Dependency cycle detected` error aborts normal `yarn build`. Use this env var to bypass for validation-only builds; fix the underlying cycle before shipping.
- **Circular import in `DNSSecurityRoutes.tsx`: `import('./dnsSecurity')` resolved to outer router, not subdirectory index.** On case-insensitive + case-sensitive filesystem, `import('./dnsSecurity')` matched `DNSSecurity.tsx` (outer router component) instead of `dnsSecurity/` subdirectory. `DNSSecurity.tsx` in turn imported `DNSSecurityRoutes.tsx` — circular — causing V8 OOM on every page load. Fix: `import('./dnsSecurity/index')` (explicit subdirectory index). Confirmed 2026-07 (ENG-1118301).
- **mf-cfw primary checkout had no `node_modules`** — symlink from primary fails if primary itself uninstalled. Run `yarn install --frozen-lockfile` directly in worktree (~46s). Don't use `npm install`; mf-cfw uses yarn.
- **mf-cfw uses `createHashRouter` — deep links are `http://localhost:<port>/#/<route>?q=…`.** `curl localhost:8214/settings/socks-proxy` returns 404 (only `/` and `/index.html` are served), which looks like a broken dev server but is just the hash router. Playwright/`page.goto` must use the `/#/` form. Confirmed 2026-09-16 (ENG-1266587 harness route).
- **Claude-in-Chrome extension cannot open `localhost`** — `navigate` returns "This site is blocked by your organization's policy". For local dev-server screenshots use Playwright instead. No Playwright package is installed in mf-cfw or globally (`npm root -g` only has `@playwright/cli`), but any webui2 worktree's `node_modules/@playwright/test` exports `chromium` and matches the cached browsers in `~/Library/Caches/ms-playwright`: `const { chromium } = require('/Users/lhsiao/ns/git/balken/<webui2-worktree>/node_modules/@playwright/test')`. Confirmed 2026-09-16.
- **`run_in_background` + a trailing `&` inside the command** makes the Bash task report "completed" immediately while the detached `yarn start` keeps running (find it with `lsof -i :<port> -sTCP:LISTEN`, kill by PID when done). Either drop the `&` and let `run_in_background` own the process, or expect to manage the PID yourself.
- **Playwright `page.route()` for mf-cfw standalone** must stub three endpoints before `page.goto()`: `/mf/rbac/remoteEntry.js` (return empty JS module), featureflag for `rbac_v3_feature_enabled` (return `false`), and `**/api/v2/ui/auth/authorize/pagepermissions**` (return permission fixture). Missing any causes `withAuthorization` HOC to hang on its loading state indefinitely.

## Run jest via `CI=true yarn -s test <path>`, not bare `npx jest` (2026-09-23; expanded 2026-10-05)

- `npx jest src/...` in mf-cfw fails every RTL suite with `ReferenceError: document is not defined` —
  the jsdom env + moduleNameMapper live in craco's jest config, not a standalone jest.config.
  Use `CI=true yarn -s test <path>` (`craco test --watchAll=false`).
- (2026-10-05, PR #561) `CI=true npx jest --watchAll=false` in mf-cfw produced 112/161 suites "failed to run" with `SyntaxError: Unexpected token 'export'` (ESM `@netskope-ui` component files parsed as CJS) — 943 cascading test failures in ~6s. Fresh `yarn install --frozen-lockfile` did NOT fix it (misdiagnosed as stale node_modules first).
- Root cause: `scripts.test` is `craco test --watchAll=false`; craco wires the CRA jest transform + `transformIgnorePatterns`. Bare `npx jest` uses package.json's jest block without the CRA/babel transform context and cannot parse the design-system ESM.
- Fix: `CI=true yarn test > $TMPDIR/x.log 2>&1` — 2284/2284 green. Also note the run exits 1 on "1 snapshot obsolete" even with 0 failing tests (NetworkLocationHome, pre-existing on the integration branch) — check the `Tests:` line, not the exit code.

## Cypress dns-resolver "Table Row Actions" flake: unstubbed admin-preferences API (2026-09-29)
- CI symptom: 2/46 fail in `dns-resolver.cy.ts` (row-actions menu items never found) on a PR that
  touched nothing in dnsResolver. Cause: `withAdminPreferences` (wrapping `DNSResolverTable` via
  `@netskope-ui/table`) fires GET `/api/v2/platform/admin/preferences?page=<page>` + initial
  per-feature saves on every mount; the spec never intercepted them, so they fell through to the
  dev-server proxy (`https://developer.vbox`, ENOTFOUND in CI) and failed slowly — the HOC's late
  state updates re-render the table and close an open Radix row-actions dropdown mid-test.
- Fix: stub in the spec's top-level beforeEach — GET `pathname: '**/api/v2/platform/admin/preferences'`
  → `[]`, and catch-all `pathname: '**/api/v2/platform/admin/preferences/**'` → `{}`. Any spec whose
  table uses withAdminPreferences needs the same stubs.
- **Local `cypress run` CANNOT reproduce CI for these specs**: locally the dev proxy resolves to a
  live tenant, so `featureflags/rbac_v3_feature_enabled` returns real values → RBAC v3 path
  (`/rbac/roles/me` + `/rbac/apigroups/pagemapping`) → 403 Not Authorized page; the spec's legacy
  `pagepermissions` intercept never matches and all tests die in before-each. In CI those calls
  ENOTFOUND → app falls back to the legacy path the mocks target. Validate spec changes on CI, or
  stub the rbac_v3 flag off locally first.

## `@netskope-ui/table` column order comes from `accessorKey`, not array order (2026-10-01)
- Display-only columns defined with just `id` (no `accessorKey`) rendered AFTER all keyed columns
  regardless of their position in `columns[]`: `getDefaultColumnOrder` maps `column.accessorKey`.
  Fix: give every column an `accessorKey` (a display-only key like `source_criteria` is fine).
- Sandbox gotcha: worktree under `~/ns/git/nplan6460/` is outside session cwd, so Bash writes there
  EPERM (Edit/Write tools work). Unsandboxed Bash gets a DIFFERENT `$TMPDIR` than sandboxed, so a
  script written to sandboxed `$TMPDIR` must be referenced by absolute path (`/tmp/claude-501/...`).

## @netskope-ui/dates is unusable in mf-cfw; icons shadow-decl additions needed per new icon (2026-10-16)
- `@netskope-ui/dates` 3.0 bundles a nested `@netskope-ui/core@8` whose `AngleRightIcon`/`XIcon`/etc. imports don't exist in icons 4.8 — webpack dev build fails with 7 "export not found" errors the moment anything from the package is imported. Jest passes (CJS build resolves differently), so run `yarn start:dev` (or build) before trusting a new @netskope-ui package. Workaround of record for Figma time ranges: a preset `@netskope-ui/select` ("Last 30 Days" etc.) feeding ISO `starttime`.
- Same session: new icons (`GoToPolicyIconIcon`, `ShieldIcon`) require adding to `src/react-app-env.d.ts`'s shadow declaration (known TS2305 trap); `@netskope-ui/dropdown` items only mount after the trigger opens — tests must click the kebab trigger before querying items.

## mf-cfw visual-check harness: `__preview__/` route + playwright-cli + MSW gotchas (2026-09-24)

- mf-cfw uses `createHashRouter` — dev preview routes are `http://localhost:PORT/#/<route>`, NOT path URLs. A path-only URL loads the SPA shell and sits on "Loading..." forever.
- Preview-harness precedent: `src/pages/policyAnalyzer/__preview__/PolicyGroupListPreview.tsx` + `APP_ROUTES.POLICY_ANALYZER_PREVIEW_PAGE` gated on `AppConfig.IS_DEV_ENV` in `AppRoutes.tsx` — committed to master (ee26b696), so keep new harnesses rather than reverting when the pattern matches.
- MSW in mf-cfw dev server: needs `REACT_APP_ENABLE_MSW=true` on the `craco start` env AND the browser session must register `mockServiceWorker.js` before `worker.start()` runs — on a fresh playwright-cli profile the first page load races SW activation, so `worker.start()` (not awaited in compiled bootstrap) never attaches and requests pass through to 404. Manual `navigator.serviceWorker.register('/mockServiceWorker.js')` + reload does NOT fix it (client handshake missing). RTL tests remain the reliable submit-path proof; browser run still validates render/checklist/add-remove and the error path (bottom-right toast on the 404).
- `src/react-app-env.d.ts` redeclares `@netskope-ui/core` (and several other @netskope-ui/* packages) with an explicit untyped export list — any component NOT listed there (e.g. `Checkbox`) fails TS2305 even though the real package exports it. Add the export to the shadow declaration when using a new component.
- jest.mock factories hoist above imports: `React.forwardRef` inside a factory throws `Cannot access '_react' before initialization` if `import React` sits below the mock (prettier/eslint import-order can move it). Fix: `const ReactLocal = jest.requireActual<typeof import('react')>('react')` inside the factory.
- jsdom in mf-cfw has no WebCrypto global — `crypto.randomUUID()` throws `ReferenceError: crypto is not defined`. Mirror `AnalyzeSidePanelWrapper.test.tsx`: `Object.defineProperty(globalThis, 'crypto', { value: { randomUUID: ... } })`.
- jsdom `fireEvent.click` on a `<button type="submit">` does not trigger RHF `handleSubmit`; use `fireEvent.submit(formElement)` instead.
- `@netskope-ui/select` real types: `onChange` is intersected with `FormEventHandler`, so a handler param typed `Array<string|number|object>` fails TS2322 — type the param `unknown` and cast inside.

## mf-cfw real-tenant validation via development-proxy (2026-09-25)

- Path: dev-proxy (`/Users/lhsiao/ns/git/development-proxy`, port 9797, fallbackServer.host = QA tenant) + mf-cfw craco devServer with a TEMP `devServer.proxy` entry mapping the API path to `http://localhost:9797` (same-origin from the page → no CORS). Setting `REACT_APP_API_BASE_URL=http://localhost:9797` instead FAILS: cross-origin XHR, preflight has no ACAO header.
- Login: playwright-cli against `http://localhost:9797/locallogin` with NS_TEST_USERNAME/PASSWORD; cookies land on domain `localhost` (port-agnostic) so the :3009 page session carries them.
- Webpack chunk cache trap: after restarting `craco start` with different env, `goto` to the same URL may keep stale chunks (dev chunk names aren't content-hashed); verify with a `fetch(chunk, {cache:'no-store'})` probe and hard-reset via `goto about:blank` first.
- Fullscreen overlay iframe (z-index 2147483647, likely MF shell/devtools artifact) swallows all clicks — `document.elementFromPoint` returns IFRAME; set `pointerEvents:none`/`display:none` on iframes wider than viewport before driving the page.
- REAL BUG FOUND: spec-documented bare paths `/simulate` and `/analyze` 404 on real tenants; the policyanalyzer family answers at `/api/policyanalyzer/*` (verified 2026-09-25 on nsclienttw-auto.qa.boomskope.com — POST returns RBAC "Permission denied" for the test user, i.e. endpoint live). mf-cfw api-url.ts analyze entries from PR #534 need the same prefix fix.
- **CORRECTED 2026-10-05 (PR #561)**: the claim above is itself wrong — the real family is `/api/v2/policyanalyzer/*` (all 4 endpoints answer 403 "Forbidden" = live on nsclienttw-auto; the unversioned `/api/policyanalyzer/*` 404s). Two successive tenant-probe claims were wrong; when a path claim is load-bearing, probe BOTH candidate families in the same session before writing a "tenant-verified" comment.
- playwright-cli has `cookie-list` / `cookie-get <name>` — export the session cookie and curl path variants through the proxy to map a tenant's real API surface fast.
- **CORRECTED 2026-11-24 — `playwright-cli` is GONE from this machine (`command not found`, no binary anywhere); and a browser-based login through the dev-proxy hangs.** Two consecutive playwright-core attempts (v1 `waitForLoadState('networkidle')`, v2 `waitForSelector('#username')` + fixed sleeps) sat on `/auth/login/local` for 100s+ with no POST ever leaving the browser. Do not spend a third attempt on the browser for a read-only GET probe — log in with curl instead:
  1. `npm run dev` in `/Users/lhsiao/ns/git/development-proxy` (port 9797; `src/config.ts` `fallbackServer.host` picks the tenant, no edit needed when it already points there).
  2. `GET /locallogin` with a cookie jar (answers 303 → `/auth/login/local`; the jar is what matters).
  3. `POST /api/v2/auth/login/password` with `Content-Type: application/json`, body `{"username":"…","password":"…"}` from `~/.claude/skills/mf-client-playwright/.env` (build the JSON in a file, never on the command line).
  4. GET any `/api/...` path with `-b jar` — the proxy rewrites `Set-Cookie` to `Domain=localhost` and drops `Secure`/`SameSite=None`, so plain curl works. `node` is NOT on the default PATH here: `export PATH="$HOME/.nvm/versions/node/v22.22.2/bin:$PATH"`.

## CRA (react-scripts) jest default `resetMocks: true` silently wipes `jest.fn(impl)` creation-time implementations (2026-10-01, mf-cfw PR 506)

- react-scripts' createJestConfig defaults include `resetMocks: true` (line ~68) and the repo's package.json `jest` block didn't override it. Every `jest.fn((fn) => (e) => ...)` whose implementation was set at mock CREATION returns `undefined` inside tests: component received `onClick={undefined}`, save clicks silently no-op'd, "Number of calls: 0". Tests setting `mockImplementation` INSIDE the test body keep working — only creation-time impls die.
- Diagnosis trick: render-probe `typeof onClick` inside the component-mock factory (ButtonV2 mock logging) — shows the prop actually delivered to the mocked component.
- Fix: re-arm implementations in `beforeEach` (`mock.mockImplementation(...)` after `jest.clearAllMocks()`).

## mf-cfw local jest: custom env `src/test-utils/jest-environment-jsdom-compat.js` fails to LOAD locally but works on CI (2026-10-01)

- Local: "TypeError: Class constructor JSDOMEnvironment cannot be invoked without 'new'" at a bogus line (transformed output), stack line > file length. Any suite whose docblock uses `<rootDir>/src/test-utils/jest-environment-jsdom-compat.js` cannot run locally; CI loads it fine (same lockfile, Node 20). Only NetworkLocationAddEdit.test.tsx uses it.
- Workaround for local verification: temp-swap docblock to `/** @jest-environment jsdom */` (default env loads fine locally — 54-test suites in same repo pass), run, then RESTORE the compat docblock before committing. Note CLI `--testEnvironment=jsdom` does NOT override a docblock (docblock wins).

## Deleting a component usage: grep other consumers before removing its jest.mock (2026-10-01)

- Removed the `@netskope-ui/select` mock from SimulateInputForm.test.tsx because the removed Scope select looked like its only user; `AttributeValueRow` enum fields also render `Select.Root`, so the enum-options test received `[]`. Fix: `grep -rn "@netskope-ui/select" <dir>` first; restored the mock.

## Real-tenant browser validation of a local mf-cfw build (2026-10-15)

- Recipe that worked: TEMP `devServer` function in `craco.config.ts` (proxy `/api` -> tenant, `changeOrigin`, header `x-npe-env`), tenant session cookies (`ci_session`, `auth_session`) injected as localhost cookies via `context.addCookies`, mock only the write (`page.route` POST) so no tenant data is added. Revert craco with `git checkout --` afterwards.
- Port 8014 is often taken by a sibling worktree: start with `PORT=8030 WDS_SOCKET_PORT=8030` (the `.env` pins WDS_SOCKET_PORT).
- `playwright-cli cookie-list` prints cookie VALUES in plain text; never let it reach the conversation (write to a file, parse in a script).
- playwright-cli login: after `open /locallogin` wait ~8s and `snapshot` before `fill`; filling immediately left the page on /auth/login. `page.route` handlers registered in one `run-code` call persisted into later calls and across `reload` in the same session -- `page.unroute` them before the "recovery" check.
- Forcing a real render error without code edits: mock the API with a field of the wrong type (e.g. `action` as an object); `traffic_patterns: [null]` did NOT throw.

## OpenAPI with no `required` list: type every field optional, or live tenants crash render (2026-10-21, mf-cfw PR #605)

- Spec v50 (Confluence 8036483474) lists NO `required` on any policyanalyzer schema. FE typed Simulate match fields required; live `POST /simulate` returned `{policy_order, policy_name, enabled, action}` only, and `MatchCardBody` `match.users.length` threw in render (per-tab boundary hid all results). I had also told the user "users/tags are required in spec" from reading the property list — wrong; parse the schema with PyYAML and check `required` explicitly before claiming it.

## dev-proxy pitfalls: full-host escape + hidden port map (2026-10-28, ENG-1341202)

- **Never `open http://localhost:9797/auth/login`** — `/auth/login` is NOT in the dev-URL list, so it falls to fallbackProxy and the tenant 303 chain escapes to `https://<tenant>/...`; from then on the page loads the DEPLOYED MFE, not your local build (symptom: toggle sends POST from old code). Login via `http://localhost:9797/ns` (exact-match dev URL) or `/locallogin`; after landing on the tenant host, recover by `open http://localhost:9797/ns` and re-login on localhost.
- **Proxy ports are hardcoded in `src/main.ts`, NOT 8014**: `/mf/cfw/*` → `localhost:8034`, `/mf/shell/*` → `localhost:3000`. Start craco with `PORT=8034 WDS_SOCKET_PORT=8034`. The boot-playwright mf-cfw recipe's "8014" applies to direct Cypress mode, not dev-proxy mode.
- Verify WHICH build served the page before asserting request-method changes: `document.querySelectorAll('script[src]')` — script src must be `localhost:9797/mf/cfw/remoteEntry.js`, not `https://<tenant>/mf/cfw/...`.
- XHR method monitor (axios uses XHR): wrap `XMLHttpRequest.prototype.open` via playwright-cli eval, collect `{method,url,status}` into `window.__reqs` on 'load', then `JSON.stringify(window.__reqs.filter(r=>r.url.includes('<path>')))`.
- playwright-cli `cookie-list` output includes prose wrappers (`### Result`, ```js fences```) — parse with regex `([a-z_]+)=([^ (]+) \(domain` and join as `name=value; name2=value2` single line for sweep-fit-check's probe_fit.py (newlines in the header value → ValueError: Invalid header value).
- Vite/webpack curl probe on localhost may 000 with `curl http://localhost:PORT` (IPv6 ::1 race) but 200 via `http://127.0.0.1:PORT` — probe 127.0.0.1 before concluding the server is down.
- yarn install inside the sandbox can exit 0 with an EMPTY node_modules (network retries swallowed); `craco: command not found` at test time is the symptom. Re-run `yarn install --frozen-lockfile` with sandbox disabled.
- login form selectors: `/auth/login` uses `role=textbox[name="Username or email address"]` + `role=button[name="Log in"]`; `#username`/`#btn-sign-in` belong to `/locallogin`. Filling immediately after `open` can land on the wrong page — snapshot first.
- playword-cli playwright-cli command output ECHOES `fill` values (password leak to transcript) — redirect fill/click stdout to /dev/null in scripted login blocks.
- Fix pattern: optional types (tsc then lists every reader), guard arrays at the ONE shared renderer, hide absent rows/pills rather than defaulting (absent `enabled` rendered "Disabled" = a lie).
- Also: `/tmp/claude/` got wiped between days — a page generator script and its input JSON vanished. Keep re-runnable generators next to the report (or edit the HTML directly) when a doc will be iterated over several days.

## `yarn test` in sandbox: "Failed to load native binding" (@swc/core) (2026-10-22)

- Worktree `node_modules` symlinks to another worktree; craco/ts-node loads `@swc/core` darwin-arm64 `.node` → sandbox blocks dlopen. `tsc`/`eslint` fine in sandbox; jest not. Rerun `yarn test <path>` with `dangerouslyDisableSandbox: true` — passes (21 suites/239 tests for trafficSimulator).
- Sandbox Bash also can't write to sibling worktrees or `~/.claude/knowledge` (`operation not permitted`); use Edit/Write tools for those.

## Side-panel fetch UI + lint/preview traps (ENG-1270527, 2026-10-22)

- `SidePanelV2` does not forward `data-testid` to the DOM — `getByTestId('…-panel')` fails even while open. Assert on an element inside the panel (e.g. the TopBar refresh button) instead.
- `t('key')` returns `DefaultTFuncReturn` (includes `null`): fine on `@netskope-ui` components, but a plain `<div aria-label={t(…)}>` fails tsc TS2322. Use `t(…) ?? undefined`.
- `npx eslint .` piped to `grep error` shows nothing (default formatter). Use `npx eslint . -f unix | grep "\[Error"` to list errors; `yarn lint` runs theme check + tsc first, so tsc errors mask eslint ones until fixed.
- `prefer-destructuring` fires on `const x = new AbortController().signal` and `mock.calls[0][0]` in tests: use `const { signal } = …` / `const [[url]] = mock.calls`.
- `mf-cfw-preview-harness` skill template assumes a clean worktree + throwaway route + revert. When the preview route is already committed and the worktree is intentionally dirty with the feature, tell the sub-agent explicitly: no dirty-stop, no route edit, no revert, `git status` must be unchanged.
- zsh: `npx prettier --write $files` with a newline-separated var does not split. Write the list to `$TMPDIR/files.txt` and use `xargs npx … < file`.

## `@netskope-ui/search-filter` live driving + policyanalyzer jql behavior (2026-10-23, PR #613)
- MULTI_SELECT chip: click the inner `button "Select"` (or its current-value label e.g. "Deny + 1 more"), not the "Matched Action:" text — that only focuses. `onQueryStringChangeCoarse` fires when the popover CLOSES via outside click; Escape does not close it. TEXT_SEARCH commits on Enter only (typing sends nothing).
- Real BE (`GET /simulate/history?jql=`) rejects bad jql with HTTP 400 `code 400002` "Request validation failed" (unsupported attribute; malformed IN). Lenient elsewhere: `action = ` (empty), unquoted `matched_rule ~ x`, trailing backslash all 200/total 0. Single value serializes as `=`, multi as `IN ("a", "b")`.
- QA tenant session times out during a long user pause (page shows "Session Timeout") — re-run `/locallogin` fill flow, then `location.hash` nav.
- Long multi-step `run-code` scripts: one bad locator burns 30s and returns only `TimeoutError` with no partial state — pass `{timeout:8000}` per click and keep scripts to one interaction phase.

## Local mf-cfw build inside the REAL tenant shell (mfe-shell-proxy on CRA/craco) (2026-10-28, analyze-export-csv)
- Worked: TEMP `devServer` fn in `craco.config.ts` (revert with `git checkout -- craco.config.ts`): `setupMiddlewares` unshift strips `/mf/cfw` prefix and sets `req.__local`; `proxy:[{context:(p,req)=>!req.__local, target: tenant, changeOrigin, secure:false, cookieDomainRewrite:'', onProxyRes}]`; `hot:false, liveReload:false, webSocketServer:false`. Run `PORT=8030 WDS_SOCKET_PORT=8030 BROWSER=none yarn start`. Inject `ci_session`/`auth_session` via `playwright-cli cookie-set <n> <v> --domain=localhost --path=/` (from a 0600 file, never print), open `http://localhost:8030/ns#/inline-policy-page`.
- CSP trap: shell `style-src` carries a `'nonce-…'`, which makes an appended `'unsafe-inline'` IGNORED -> inline `style=` blocked -> side panel mis-positioned (TopBar under shell header, clicks intercepted by "Open User Account Settings"). Strip `'nonce-…'` from `style-src*` when relaxing, then restart + reload. The mfe-shell-proxy skill's relax snippet does not do this.
- Capture a client-side download: `playwright-cli run-code` has no `require`; the `download` event never fired (blob-anchor). Patch `URL.createObjectURL` in-page, click, read `Blob.arrayBuffer()` and `return` the text from run-code. A failing run-code can kill the session ("browser not open") -> reopen + re-inject cookies.
- `playwright-cli cookie-list` prints cookie VALUES; also my `sed` redaction missed them. Pipe straight to a 0600 file in a script (see 2026-10-15 note).
- Button label text is CSS-uppercased: `innerText.includes('Analyze Policies')` is false; use case-insensitive match. Menu clicks right after reload race: wait a few seconds.
- lhsiao.qa `POST /analyze` is spec-shaped (`{data, success}`) as of 2026-10-28; the 2026-10-07 "flat shape" note in nplan6460/CLAUDE.md was stale.

## Jest baseline: 18 suites fail with raw i18n keys on the integration branch (2026-11-02)
- `scripts/i18n-merge.mjs` merges only 8 namespaces, so `traffic_simulator.*` / `policy_analyzer.*` are absent from `public/locales/en/translation.json`; tests render `traffic_simulator.results.pattern_title` instead of English (~118 failures, identical with changes stashed). `yarn i18n` does not fix it. Not caused by feature work — prove with `git stash -- src` baseline and note in the PR. Live shell-proxy builds show the same raw keys unless the proxy serves a merged `translation.json` (do it in the proxy script, not the repo).

## Simulate per-field array contract + real Select multi traps (2026-11-06, simulate-multi-value-criteria)
- lhsiao.qa `POST /simulate` is per-field: source `country`/`os_family`/`browser`/`access_method` + destination `application` accept ONLY `string[]` (scalar -> 400 `400002` "invalid request body"); source `user`/`user_confidence` + destination `country`/`protocol` accept ONLY scalar (array -> 400). Probe each field scalar-vs-array before assuming one shape for all — a single all-fields body just says 400 with no field hint.
- Real `@netskope-ui/select` Root forwards its `data-testid` onto the `Select.Trigger asChild` button (overrides the trigger's own testid). Click `value-row-<side>-<key>`, not `...-trigger`.
- Real Select `multiSelect`: `state.selected` only tracks values with a rendered `Select.Item`; stored values missing from options vanish from `onChange` keys on next pick -> carry orphans in the handler. Open multi menu needs an `IntersectionObserver` stub in jsdom.
- `@netskope-ui/icons` is hand-declared in `src/react-app-env.d.ts`; a real export (e.g. `CheckmarkIcon`) still fails tsc TS2305 until added there.
- Headless tenant login without leaking creds: standalone `playwright-core` script (from `@playwright/cli`'s node_modules) reads `.env`, fills `/auth/login`, saves `storageState` 0600 -> `playwright-cli -s=<s> state-load <file>`. playwright-cli fill/run-code echo the code (password) in output — never pass creds through it.
- Live-proxy alternative to craco devServer: tiny node `http-proxy` server serving `build/` at `/mf/cfw/*` (prod build already has merged i18n) + CSP style nonce strip + drop `Secure` from set-cookie. No repo edits to revert.
- **Contract moved 2026-11-10:** src `user` + dst `country` now array-only too (scalar → 400 "must be an array of string"; BE now names the field). Only `user_confidence`/`protocol` scalar-only. Re-probe before trusting this table.
- **Live-flow recipe that survived (2026-11-10, #665):** node proxy (`autoRewrite`+`hostRewrite localhost:PORT`, `protocolRewrite http`, rewrite `Location`, strip CSP/HSTS, strip `Secure`/`Domain` from set-cookie) + ONE standalone playwright-core script doing login (creds from .env) AND the whole flow, capturing POST via `page.on('requestfinished')`. playwright-cli `page.route` + `fulfill({path})` crashed the session on navigation; any `run-code` error also killed the session; split commands hit `session_expired`. Typeahead menu with focused search ignores Escape — click outside to close before hitting submit. zsh: `S="playwright-cli -s=x"; $S …` → "command not found" (no word-split) — use a shell function.

## ENG-1343810 typeahead live-validation traps (2026-11-06)
- **Dropdown.Trigger asChild + InputV2: the `data-testid` lands on the container div, not the input.** `[data-testid="x-input"]` matches a `div.flex.flex-col` with `aria-expanded`; fill/click/value must target `[data-testid="x-input"] input`. `playwright-cli fill` on the container "succeeds" while typing nothing.
- **Routing `roles/me` to 403 breaks the PAGE-level gates too** (`policy_simulator` also reads it → whole page bounces to `#/`). For a per-permission fallback test, route it 200 with a realistic apiGroups payload that omits just the one group (`network_location_profile`).
- **Sessions expire mid-validation** (`logout?reason=session_expired` after reloads/idle) — the XHR `__reqs` hook dies with the page; re-login, re-hook, then submit. Poll-loop scripts that re-assert after every navigation step survive this better than one-shot chains.

## Simulate live-flow script traps (2026-11-11, #666)
- **Source IP + Destination are default rows** on `#/traffic-simulator-page`; their Add Criteria items are disabled, so `click add-criteria-item-source:ip_egress` times out. Target `[data-testid="value-row-source-ip_egress-input"] input` (permitted typeahead path) or `value-row-source-ip_egress` (free-text) directly.
- **Unit-test InputV2 is mocked** in SimulateInputForm.test.tsx, so `<testid>-error` there doesn't prove what the real `InputV2` renders. Assert live by message text scoped to `criterion-row-<side>-<key>`.
- Reusable proxy/run scripts: copy `/tmp/claude-501/mvproxy/proxy.js` (arg2 = build dir, arg3 = port), run with `NODE_PATH=<worktree>/node_modules`; playwright-core lives at `$(npm root -g)/@playwright/cli/node_modules/playwright-core`.

## mf-cfw flaky tests + dep-bump traps (2026-11-17, ENG-1429242 filter 3.14.4 bump)
- **InheritanceGroupTable suite is flaky on master, independent of any change**: `should not delete the inheritance group with default type` (missing `inheritance-group-table-row-action-delete` after clicking `table-row-actions-0`) and `should render inheritance groups with new button disabled` (`expect(element).toBeDisabled()`) fail intermittently — identical failure pattern with and without the diff (5-run A/B matched). Likely table-v2 0.10.0 timing/act issue. Don't chase a bump regression before running the suite alone a few times AND stashing for a baseline A/B.
- **`yarn.lock` bump via `yarn install --mode update-lockfile` keeps stale sibling versions intentionally** — filter 3.14.4 pins first-order deps (core 12.2.4, combo-box 1.4.2, dates-v2 0.3.2, dropdown 2.5.2, icons 4.8.2, tabs 4.1.1) as new entries while old versions remain for other consumers; plus yarn purges orphaned entries (q@^1.1.2 vanished). Audit the diff with `git show HEAD:yarn.lock` before assuming churn is a mistake.
- **mf-cfw commitlint rejects `fix(ENG-...)`: subject form is plain `ENG-NNNN: ...`** (jira-rules plugin; `fix(ENG-1429242)` → `commitStatus must be uppercase case`). History on master confirms. Co-Authored-By trailer is fine.
- **Playwright history-flow harness**: use `#/traffic-simulator-history-preview` (dev-only, request-time axios adapters, no tenant/auth). `#/traffic-simulator` alone renders an empty root — the real route is `/traffic-simulator-page`. Native `playwright-cli click 'text=History'` switches the tab where JS `.click()` on the button did not (Radix Tabs).
- **Background Bash tasks run sandboxed** even when prior foreground calls needed `dangerouslyDisableSandbox` — a backgrounded `yarn start:dev` dies with `EPERM` writing `public/locales/**`. Launch long dev servers unsandboxed.

## Cypress screenshot capture for a flag-gated MFE (2026-11-19, PR #676)
- **When the feature sits behind a tenant flag that is off, do not flip it for screenshots** — run the standalone dev server (`PORT=8014 BROWSER=none yarn start`, no MSW) and stub everything with `cy.intercept`: flags via `GET **/api/v2/ui/platform/featureflags/**` replying `{var_name, var_value:'1'}` per-flag (parse the flag name off the URL tail; reply `'0'` for `nplan-5750-minisplash-sidebar-topbar` so the panel sits flush), control flags `{enabled:true}`, `roles/me` from the existing `get-rbac-roles-me-read-write-response.json` fixture, list fixtures, and a `POST` echo that hands the request body back. Write a throwaway spec under `cypress/e2e/zz-*.cy.ts`, `npx cypress run --spec … --config video=false`, then delete the spec AND `cypress/screenshots/` — never commit either.
- **`cy.screenshot(name)` in `cypress run` writes to `cypress/screenshots/<spec>/<name>.png`** regardless of pass/fail. Viewport 1440x900 captures at 2560x1440 (Retina 2x) — fine for PR embeds.
- **Radix `activationMode="manual"` tabs do NOT switch from `trigger('mousedown', {force:true})`** in Cypress; click the visible label (`cy.contains('DOMAIN BLOCK/ALLOW LIST').click({force:true})`). A screenshot taken after a silently-failed tab switch is byte-identical to the previous one — compare file sizes before believing it.
- **Never assert `be.visible` on the panel's own wrapper testid**: `dns-profile-form-panel` is `position:fixed` and covered by the vendor `.ns-drawer-content`, so it times out as "covered by another element" while the panel is actually open. Assert on a field inside it (`[data-testid="dns-profile-name-input"] input`).
- **`cy.task()` inside a `cy.intercept` route handler throws** "returned a promise from a command while also invoking cy commands" (the handler runs inside the click's promise chain). Capture the payload with `cy.wait('@alias').its('request.body').then(...)` instead.
- InputV2 puts the testid on the wrapper: select `[data-testid="x-input"] input`, not `[data-testid="x-input"]`.

## No `yarn` binary in this environment — use `corepack yarn` (2026-11-25)
- `yarn` is not installed anywhere on PATH (`which -a yarn` → nothing, `bash -lc` does not help, `~/.nvm/versions/node/*/bin` has only node/npm/npx/corepack/tsx). `corepack` IS present in every nvm bin dir, and `package.json` pins `"packageManager": "yarn@1.22.22+sha512..."`, so:
  `export PATH="$HOME/.nvm/versions/node/v22.22.2/bin:$PATH"; cd <worktree>; corepack yarn i18n` (or `corepack yarn -v` → `1.22.22`).
- Same shape for jest: `corepack yarn test <path>` (`CI=true` still needed for non-watch mode).

## `playwright-cli` has no bin symlink — invoke the package entry with node (2026-11-25)
- `playwright-cli` is NOT on PATH (`which` fails, `~/.local/bin` and every nvm bin dir lack it), but the package is installed globally: `@playwright/cli@0.1.9` declares `bin: {"playwright-cli": "playwright-cli.js"}` and the symlink was never created. Do not fall back to hand-rolled playwright-core scripts for that reason alone — run
  `node /Users/lhsiao/.nvm/versions/node/v20.19.2/lib/node_modules/@playwright/cli/playwright-cli.js <args>` (node v20 via nvm on PATH), and it behaves exactly like the documented `playwright-cli`.
- `list` still shows the old topic sessions (`cmp01`, `e1432948e3`), so reuse one instead of opening a new browser when the target stack matches.

## `craco start` exits 0 silently when `node` is not on PATH (2026-11-28)
- `node node_modules/.bin/craco start` (absolute node path, hub pane with no nvm on PATH) printed nothing, bound no port, and exited `0` in under a second. Same command under `timeout` also returned `0` — it looks like a clean no-op, not a failure.
- Cause: craco's CLI spawns the real script via `cross-spawn.sync('node', …)`, so it needs `node` resolvable **from PATH**, not just the absolute interpreter you invoked it with; the spawn fails and `child.status` is null → `process.exit(undefined)` = exit 0.
- Fix: prepend the nvm bin dir — `PATH=/Users/lhsiao/.nvm/versions/node/v20.19.2/bin:$PATH PORT=8016 … node node_modules/.bin/craco start`. Same rule for `craco test`.
- Also: starting it with `nohup … &` inside a Bash call dies with the wrapper (see process.md). Make the dev-server command the background task itself (`run_in_background: true`, no `&`).

## ENG-1474587 resizable Analyze panel — live-proxy + layout traps (2026-12-03)
- `playwright-cli` is back (`~/.nvm/versions/node/v20.19.2/bin`); playwright-core at `$(npm root -g)/@playwright/cli/node_modules/playwright-core` (node 20 global). Standalone login+flow scripts still the reliable path.
- Node proxy that worked (`http-proxy` from mf-cfw node_modules via `NODE_PATH`): serve `build/` at `/mf/cfw/*`, proxy rest to tenant with `autoRewrite`+`protocolRewrite:'http'` (NO fixed `hostRewrite`), rewrite `Location` to `http://${req.headers.host}`, delete CSP/HSTS, strip `Secure`/`Domain`/`SameSite=None`. Use `127.0.0.1` consistently — a hardcoded `localhost` rewrite splits cookies across hosts.
- Shell `nav.primary-nav` is `position:fixed; z-index:1000; width≈233px` — anything we dock (z-modal 200) left of ~233px is covered. Reserve 368px like SidePanelV2 `full` (`calc(100% - 368px)`).
- Panel width `transition` (150ms): read `getBoundingClientRect` after a ~300ms settle or assert `aria-valuenow`; reading immediately gave false FAILs.
- jsdom has no `PointerEvent` → `fireEvent.pointerDown({button,clientX})` drops fields; polyfill `class extends MouseEvent` in the test file.

## Live-flow without @playwright/cli (2026-12-03, ENG-1480514 #698)
- `@playwright/cli` global gone; no `playwright-core` anywhere. Recipe: `npm i playwright-core` in a scratch dir (`/tmp/ip-probe`, works), but newest core wants chromium rev 1255 (not cached) → `chromium.launch({executablePath: <~/Library/Caches/ms-playwright/chromium-1243/chrome-mac-arm64/*.app/Contents/MacOS/*>})`. Node proxy needs `NODE_PATH=<worktree>/node_modules` for `http-proxy`; build served at `/mf/cfw/*` (remoteEntry.js at build root). No CF cookie was needed on lhsiao.qa for `#/traffic-simulator-page` (2026-12-03).
- InputV2 puts `data-testid` on BOTH the container div and the `<input>` → use `input[data-testid=...]` (strict-mode violation otherwise). Add Criteria flyout hover: `hover(..., {force:true})` (html intercepts pointer events).
- Cookie login via curl direct to `https://lhsiao.qa.boomskope.com` (`-4`, `/locallogin` then `POST /api/v2/auth/login/password`) works without dev-proxy; delete login.json/jar after.
- lhsiao.qa BE: `source.ip` accepted (scalar or array) but NOT echoed/stored in `traffic_patterns`; `ip_egress` array-only. `GET /simulate/history` 503 `503001` again (history store).

## Local shell proxy hangs with `selfHandleResponse` + `responseInterceptor` (2026-12-09, ENG-1499449)
- `http-proxy-middleware@2.0.10` (mf-cfw's version) **never ends the response** when
  `selfHandleResponse: true` and `on.proxyRes: responseInterceptor(...)` are combined: the
  request enters (`--> GET /locallogin`), no error fires, no `finish` event, client times out
  with 0 bytes. A minimal proxy with the same target works, so it is the option combo, not
  the network or the tenant.
- Fix: drop `selfHandleResponse`/`responseInterceptor` and mutate headers in a plain
  `on.proxyRes(proxyRes, req)` — deleting CSP/HSTS and rewriting `set-cookie` / `location`
  works header-only and streams the body normally.
- Working script: `/tmp/mfcfw-shell-proxy/server.js` (express static at `/mf/cfw` +
  proxy rest to the tenant, `autoRewrite` + `protocolRewrite:'http'`, no fixed hostRewrite).

## lhsiao.qa: can't seed RTP repro policies via API (2026-12-29, ENG-1554403)
- RTP on lhsiao.qa is **IPO-backed**: PHP `POST /inline_policies/addPolicy` forwards to `/api/v2/policy/internetaccess/rules?interactive=true` (`Ipo_service.php`) and `Ipo_compatibility_model.php` has NO `destinationProfiles` mapping — forwarded body kept only `predefined_cloud_application_ids`. Dest-profile policies can't be reproduced there; Zoom-only would change the shadow shape.
- Writes blocked from a scripted session: `POST /api/v2/balkan/inline_policies/addPolicy` + `/inline_policy_groups/getPolicyGroups` → plain 403; PHP→IPO → `401 Authentication is required` (CSRF token `btoa(ns-csrf-hash + tenant host)` accepted). Reads work: `POST /api/v2/balkan/inline_policies/getPolicies` `{limit,offset}`, `.../getPendingChanges` (count).
- `POST /api/v2/profiles/destinations` (no `interactive`) → 201 `status:applied` works.
- Tenant has pending `POLICY_112` (ENG-1466573 Apply-crash repro) + edited `test_fb_block`; `deploy_all` would push both — ask first.
- Before seeding, check `GET /api/v2/policyanalyzer/analyze/last`: it usually already has the relation shape needed (refs carry per-edge `reason`).
