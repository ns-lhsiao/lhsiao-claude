# API Contracts & Jira

## v2 / API Contract Hygiene

- **Tenant edge does NOT publish OpenAPI specs**. All discovery paths return 404 (`/apidocs/swagger.json`, `/v2/api-docs`, etc.). Workaround: `gh pr diff <num> --repo netSkope/api-gateway-endpoints` returns the YAML directly.
- **v2 live probe is a partial sample, not a schema**. Fields absent from sampled rows aren't necessarily rejected. Cross-reference Confluence §4.x schema and legacy Angular payload before dropping a field. v2 explicitly rejects unknowns with 422 `"unexpected property"`. Failure: 422 on create after "fixing" a payload, or fields silently disappear on edit round-trip.
- **Hand-rolled fetchers + hand-rolled MSW = silent contract drift**. TS sees the hand-typed response, MSW serves the hand-built shape, vitest passes, bug appears live. Mirror a proven legacy fetcher's exact request envelope and `data`/`result` wrapper.
- **Verify wire unit before refactoring on field name**. `maxTimeoutSeconds` may carry minutes. Don't multiply by 60 everywhere on a name alone — probe a live config first. Failure: a value of `30` displays "30 seconds" in v2 but "30 minutes" in v1.
- **Form unit dropdowns don't auto-convert**. `min` ↔ `hr` toggles are cosmetic unless `onChange` multiplies by 60 and `value` divides by 60. Keep storage normalized to one unit; translate at the input boundary; adjust `min`/`max` per unit.
- **bulkdelete request shape** (`/clientconfiguration/client/config/bulkdelete`): `{ action: "delete", scope: "selective", ids, idempotencyToken }`. Missing any → 422. Cap 250 ids/req; rate limit 4 req/sec (vs 50/sec for per-item CRUD).
- **bulkdelete 202 response**: only `jobId` is load-bearing. **bulkstatus response**: `{ jobId, status, action, totalAffected (int64), message, createdAt, completedAt }` — NO `processed`/`total`/`errors[]`. Status enum has 5 values: `accepted | in_progress | completed | failed | cancelled`. A poll loop terminating only on `completed|failed` spins until timeout on `cancelled`.
- **Idempotency token belongs at the call site**, not inside the HTTP function. Generating in the fetcher creates a new token per retry, defeating the purpose. Generate in `mutationFn` or via `useRef`, pass as parameter.
- **`/api/v2/users/getgroups` SAML field semantics are inverted**. For `collectionId: 'default'`: `row.id` is BOTH the wire id AND the user-visible group name (the substring filter `id.co` matches against it; legacy mf-client `searchV2UG` maps both label and value from `row.id`). `row.displayName` is NOT used for this collection — preferring `row.displayName` over `row.id` paints a non-name string into the picker and submits it as the wire id, triggering a misleading "OU/Group already exists" on save. For `collectionId: 'jit_default'` (SAML): `row.scimId` = wire id, `row.id` = display name. Also: scimId batch lookup MUST include `collectionId: 'jit_default'` in the filter or rows render as raw UUIDs.
- **Angular `processMonthlyVersions`**: legacy v1 `specificversions` is a SUPERSET of `goldenversions`. The monthly dropdown = `specificversions.filter(v => !goldenSet.has(v))`. v2 `/client/versions` flips the schema — each release carries `golden` and `specific` independently; the v2-equivalent is `release.specific && !release.golden`. Aliasing `monthly = specific` lists golden majors as monthly hotfixes.

## Jira & CM API

- **`POST /rest/api/3/search` is removed** — use `/rest/api/3/search/jql` (same body).
- **`GET /rest/api/2/search?jql=...` now returns `410 Gone`** (seen 2026-11-29). The old GET search is retired along with the POST form. Use `GET /rest/api/3/search/jql?jql=...&fields=...&maxResults=...` — it accepts a GET with the JQL as a query param, and the response shape is the same (`issues[]`).
- **Jira `assignee` on create gets overridden** by component default assignee. Always follow create with `PUT /rest/api/3/issue/<KEY>/assignee -d '{"accountId":"..."}'` (HTTP 204).
- **QA Test Recommendations field** is `customfield_12503`, accepts ADF doc (not plain text). Discover field IDs with `GET /issue/<KEY>?expand=names`.
- **Root Cause Analysis field** is `customfield_11701` (ENG project). Schema says `textarea` but **rejects plain string** (`400 Operation value must be an Atlassian Document`) — send ADF `{"version":1,"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":...}]}]}`. Find it via `GET /issue/<KEY>/editmeta` grep `root|cause` in field names.
- **Fix Description field** is `customfield_12500` (ENG project). Same trap as RCA: editmeta reports `textarea`/`string` but live PUT rejects plain strings — send ADF. Confirmed 2026-11-03 on ENG-1397963 (first PUT 400'd, ADF retry → 204).
- **PUT `components` alone resets `fixVersions` to `NA`** (ENG project, seen 2026-11-25 on ENG-1244918). A `PUT {"fields":{"components":[...]}}` that omits `fixVersions` does not leave the field untouched — a post-function replaces it with the literal version `NA`. Always send `components` and `fixVersions` in the SAME PUT, then re-`GET` to verify.
- **CM `security` field** can't be set on create ("not on appropriate screen"). Omit it.
- **CM `customfield_16792` (Type of Change)** is a cascading select: `{"id":"PARENT","child":{"id":"CHILD"}}`. Software > Feature Flag = `13191` / `28422`.
- **Atlassian MCP fallback to curl**: tools may not be exposed even when `mcp.json` configures the server. Use `curl -s -u "USER:TOKEN" "https://SITE/rest/api/3/..."`. Env vars: `ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_SITE_URL` (NOT `ATLASSIAN_EMAIL`/`ATLASSIAN_SITE`).
- **Those `ATLASSIAN_*` vars are NOT exported into the shell** — they exist only inside `~/.claude/mcp.json` at `mcpServers.atlassian.env`. Symptom: `curl -u "$ATLASSIAN_USER_EMAIL:$ATLASSIAN_API_TOKEN"` returns non-JSON HTML → `json.decoder.JSONDecodeError: Expecting value: line 1 column 1`; `env | grep ATLASSIAN` returns nothing; `${!v}` gives zsh `bad substitution`. Fix: read the values inside a `python3 -c` one-liner (`json.load(open(os.path.expanduser('~/.claude/mcp.json')))['mcpServers']['atlassian']['env']`) and build the Basic auth header there. Never echo them.
- **Confluence page fetch by ID**: `GET /wiki/api/v2/pages/<id>?body-format=storage` with the Basic header above. The `/wiki/rest/api/content/<id>?expand=body.storage` v1 path also works.
- **`~/.claude/mcp.json` contains plaintext tokens** — never commit. The config repo's `.gitignore` excludes it.
- **`PAYLOAD=$(python3 -c '...json.dumps...'); echo "$PAYLOAD" > file.json` corrupts multi-line JSON in zsh.** zsh's builtin `echo` interprets backslash escapes by default (unlike bash) — every literal `\n` inside the JSON string gets turned into a *real* newline byte, producing invalid JSON (raw control char inside a string). Symptom here: `curl -X PUT` on a Jira `description` field returned `204` (looked successful) but the stored text had all newlines silently collapsed — lines ran together with no separator at all, because Jira's parser tolerated/dropped the bad control chars. Fix: never round-trip JSON through `echo` in this shell. Build the payload in one `python3 -c` that writes the file directly (`json.dump(payload, open(path,'w'))`), or use `printf '%s' "$PAYLOAD" > file.json` (printf does not do escape interpretation the way zsh `echo` does). Always sanity-check with `python3 -c "import json; json.load(open(path))"` before curling.

## Save Jira attachments with their real file extension BEFORE `Read` (2026-09-14)
- Downloading a ticket attachment via
  `curl -u "$EMAIL:$TOKEN" -L "<attachment content URL>" -o /tmp/x/5148232.img`
  and then `Read`-ing it made Read treat the JPEG/PNG as **text** and dump ~44k tokens of binary
  garbage into context (truncated mid-file). Read dispatches on **file extension**, not sniffed
  content type.
- Fix: derive the extension from the attachment's `filename` / `mimeType` in the issue JSON
  (`.fields.attachment[] | {filename, mimeType, content}`) and save as `.png`/`.jpg`/`.pdf`.
  If already saved wrong, `mv foo.img foo.png` then Read — no re-download needed.
- Ticket screenshots are often the decisive evidence (a DevTools network capture on ENG-1277661
  contained the exact API response body that confirmed root cause), so this path is worth getting
  right the first time rather than avoiding.

## mcp.json Atlassian env key names (2026-10-08)
- Guessing `JIRA_USERNAME`/`JIRA_API_TOKEN` read None → every `/rest/api/3/issue/*` returned 404 (anonymous, not 401). Real keys in `~/.claude/mcp.json` → `mcpServers.atlassian.env`: `ATLASSIAN_SITE_URL`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_API_TOKEN`.

## Confluence v2 page comments: read footer-comments with body-format=MARKDOWN (2026-09-30)
- Fetching a comment thread anchored on a modern Confluence page: `/wiki/rest/api/content/{pageId}/comment` returns 404 (v1 API doesn't see v2 pages); `/wiki/api/v2/pages/{id}/comments?commentId=...` returns an HTML error page (wrong/legacy shape); `/wiki/api/v2/comments/{id}` returns 400; `body-format=export_view` is rejected (`PrimaryBodyRepresentation is one of [STORAGE, ATLAS_DOC_FORMAT, MARKDOWN]`).
- Working recipe: `GET /wiki/api/v2/pages/{pageId}/footer-comments?limit=50&body-format=MARKDOWN` (Basic auth via mcp.json Atlassian creds) — returns markdown bodies incl. tables. A `focusedCommentId` URL param on a `#comment` link maps to one of these footer-comment ids; fetch the whole thread and read the replies for alignment decisions.

## Jira REST v3 GET issue 404s for some tickets; v2 works (2026-10-20)
- `GET /rest/api/3/issue/ENG-1369097` returned 404 "Issue does not exist or you do not have permission" with valid Basic auth (mcp.json `atlassian` env keys: `ATLASSIAN_USER_EMAIL` + a `*_TOKEN` — not `JIRA_EMAIL`). Same ticket via `/rest/api/2/issue/...` returned 200 with all fields. Don't conclude "ticket missing" from a v3 404 — retry v2.

## Creating ENG Deployment tickets via REST (2026-11-02)
- Issue type id `10940` (Deployment) enforces **ticket linking on create**: POST returns `{"errorMessages":["Link tickets that associated with this deployment ticket"]}` with no `errors`. Fix: include `"update": {"issuelinks": [{"add": {"type": {"name": "Relates"}, "outwardIssue": {"key": "ENG-..."}}}]}`. `issuelinks` under `fields` fails with `'SET' operation is not supported` — must go through `update.add`.
- `description` must be ADF. Wiki markup string (`h2.`, `{{code}}`) → `400 "not valid Atlassian Document Format"`. Example ticket's exact structure: h2 heading "Slack channel: *TBD*", code-marked version lines, `bulletList` of `inlineCard` nodes (`{"type":"inlineCard","attrs":{"url":"https://netskope.atlassian.net/browse/ENG-..."}}`).
- `customfield_20803` (Customer/Service Impact) needs array form: `[{"id":"22961"}]`, not `{"id":"22961"}`.
- Working field set: components `10003`, `customfield_15000` (subcomponent, array of option ids — can pass multiple), `customfield_23296=26378` (business hours NO), `customfield_17018=22978` (Scheduled), `customfield_20823` (release version string), `customfield_17653` (release date `YYYY-MM-DD`), `customfield_17280` (datacenters, `19387`=ALL MP), `customfield_20806/20807` datetime strings, labels `["auto-close-30d"]`.
- Pre-filled create URL (`CreateIssueDetails!init.jspa`) was NOT validated — went straight to REST after user confirm. Curl auth per the mcp.json note above.

## /api/v2/balkan/* mirrors v1 PHP option sources (2026-11-02)
- Bearer `api_token` works on `POST /api/v2/balkan/completions/{getAllCountries,getAllBrowsers,filterAllAppNames}` and `/api/v2/balkan/inline_policies/getAllUsers`: same body (`prefix`,`limit`,`hideDiscoveryOnly`,`pageName`) and same `{status,msg,data}` envelope/rows as v1. v1 paths 401 under Bearer (need `ci_session`+CSRF), so v1 vs v2 can't be diffed with curl. Browser cookie session needs no CSRF token on v2 (live-verified). webui2's `GET /balkan/applications`, `/balkan/users` use a different `{data,success}` shape — don't mix. Use `curl -4` for lhsiao.qa.

## Creating ENG Bug tickets via REST v3: hidden required fields (2026-11-04)
- POST `/rest/api/3/issue` (issuetype Bug id `1`) fails in stages beyond createmeta's `required` flags: first `versions` (Affects versions) + `customfield_16676` (Where Bug was found, option: Code Review/Functional Test/…), then `customfield_25830` (Found by automation, Yes/No) — the last one shows `required: false` in createmeta but a validator demands it anyway. Expect 2–3 retries; read each `errorMessages` round-trip.
- Affects version: `GET /rest/api/3/project/ENG/version` → newest unreleased non-archived (e.g. `23.127` id `39214`).
- Where Bug was found allowed options via `GET /rest/api/3/issue/createmeta/ENG/issuetypes/1` → `.fields[] | .allowedValues` (option values, e.g. Code Review `19278`).
- Self-assign: `GET /rest/api/3/myself` → accountId `712020:f420f5c3-...` (Louis), pass as `"assignee": {"id": ...}`.
- createmeta response shape: top-level `fields` array (no `.projects` wrapper) — jq `.values[]` fails; use `.fields[]`.

## Jira ADF description via REST: two pitfalls (2026-11-16)

- `content += helper(...)` where the helper returns a dict spreads it into `'type'`/`'attrs'`/`'content'` strings — Jira then 400s `INVALID_INPUT` with no detail. Helpers returning ADF nodes must be `append`ed (or return lists).
- listItem content must be a block (`paragraph`), never a bare `text` node.
- Bisecting a bad doc by PUT-ing prefixes: success returns **204 with empty body**, not 200 — compare against both.

## Jira v3 textarea custom fields need ADF; priority ids; editmeta (2026-11-17)

- `PUT /rest/api/3/issue/<KEY>` with a plain string for textarea custom field (e.g. `customfield_11701` Root Cause Analysis) → 400 `"Operation value must be an Atlassian Document"`. Wrap as `{version:1,type:"doc",content:[{type:"paragraph",content:[{type:"text",text:...}]}]}` (jq: `split("\n\n") | map(paragraph)`). Priority in same PUT: `{"priority":{"id":"4"}}` (ENG: 1 Blocker, 2 Critical, 3 Major, 4 Minor, 5 Trivial, 6 Service Outage, 10000 Lowest).
- Check `GET /issue/<KEY>/editmeta` for which fields exist on that issue type: `Escalation` type has no `customfield_12500` (Fix Description) — skip it, put fix suggestion in RCA.
- jq trap: `.a | {x: .b, y: .c} | map_values(. and {...})` yields booleans via `and`; use `map(select(. != null) | {name, schema})` to inspect field schema.

## mf-client Devices filter: OLD/NEW enum ids COLLIDE (2026-11-27, ENG-1426565)
- `LAST_EVENT_EVENT_OLD` and `LAST_EVENT_EVENT_NEW` (`src/pages/devices-page/helper/devicesFilterMapping.ts`) are two different numbering schemes for the same events, so the same numeric id means different events on each side: OLD `12`=Tunnel Down due to GRE vs NEW `12`=Disconnected By Uninstall; OLD `14`=Change in network vs NEW `14`=Disconnected Fail Closed; OLD `27`=Upgrade Failure vs NEW `27`=User Disabled By OTP; OLD `28`=Rollback Success vs NEW `28`=OTP Timer Expired Auto Enabled.
- Consequence: an "OLD map must not contain the new value" assertion is WRONG for most additions — it passes or fails for the wrong reason. Assert OLD **label pairs** (id → label) instead of value absence, and only claim absence when the id is genuinely unused in the OLD enum (e.g. NEW `38`).
- Same trap applies to the CH-side decision maps: a key listed as "missing" means missing *from the map being edited*, not unused elsewhere in the file.

## `/api/v2/profiles/networks` rejects `values` in `fields` (2026-11-26, ENG-1064313)
- `fields=id,values` → `400 {"err_code":"60101","message":"invalid format: incorrect fields in query parameters: values is not allowed in fields"}`. Default projection (no `fields`) DOES return `values[]` (+ `values_count`, `description`, …). A fail-open consumer sending `fields=...values` silently never sees addresses — unit tests with HttpTestingController won't catch it. Omit `fields` when you need `values`.
- **lhsiao.qa `api_token` → ALL `/api/v2/clientconfiguration/client/*` = Kong-generated 500** `{"message":"An unexpected error occurred"}` (only `X-Kong-Response-Latency`, no upstream latency → never left Kong), with both `Netskope-Api-Token` and `Authorization: Bearer` (2026-12-18). Unknown paths still 404 "no Route matched", so route matching is fine; the token-auth plugin step dies. Cookie login works: `GET /locallogin` (jar) → `POST /api/v2/auth/login/password` JSON from tenants.json `lhsiao-qa01` → same GETs return 200. Use cookie for clientconfiguration probes.

## Jira issueLink direction (Duplicate)
- `POST /rest/api/2/issueLink` with `type: Duplicate`: **inwardIssue = the duplicate, outwardIssue = the original**. `{"inwardIssue":"A","outwardIssue":"B"}` → A shows "duplicates B". I first sent it swapped and A showed "is duplicated by B". Always read back `issuelinks` and confirm the direction.
- CM ticket close-as-dup: transition `Cancel` (id 251) → Change Closed / Canceled, no fields needed.
