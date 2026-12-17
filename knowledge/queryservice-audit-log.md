# Queryservice: reading tenant audit logs (event_admin_audit_logs)

Compiled 2026-12-17 from Confluence + webui PHP source. No skill covers this
(checked local `~/.claude/skills`, wb plugin, `netSkope/webui-openskills`) —
`wb:audit-log` is the *write* side (ms-webui header emit), not a reader.

## Canonical call

```bash
curl -sG "http://queryservice/search/apiv1/search" \
  --data-urlencode "tenantid=2265" \
  --data-urlencode "starttime=1775292956" \
  --data-urlencode "endtime=1783068956" \
  --data-urlencode "sync=1" \
  --data-urlencode "collection=event_admin_audit_logs" \
  --data-urlencode "collsel=0" \
  --data-urlencode "sortby=-timestamp" \
  --data-urlencode "limit=100" \
  --data-urlencode "offset=0"
# optional: --data-urlencode "query=(audit_log_event eq 'Steering configuration ...')"
# optional: --data-urlencode "fields=timestamp,user,audit_log_event,supporting_data"
```

- **Host**: `http://queryservice:80` = in-cluster k8s Service DNS → run from inside an MP pod
  (webui pod). Hardcoded that way in `webui/src/webui/scripts/scan_tenant_notifications.php:35`
  (`QUERYSERVICE_URL`). Not reachable from laptop.
  - qa01 from devbox: `queryservice-int.qa01-mp-npe.nc1.iad0.nsscloud.net` (devbox-ui
    `web/scripts/nswebui_start.sh` pins it in `/etc/hosts` → `10.136.210.2`; split-DNS trap, see
    [devbox](devbox.md)).
- **Response envelope**: `{"ok": 1, "result": [ ...rows ]}` — use `.result[]`, not `.data[]`.
  (Confirmed by `scan_tenant_notifications.php:313` `$data['ok']==1 && isset($data['result'])`.)
  The `audit_log_walkback.sh` on Louis's Confluence page guesses `.data // .result // .records` —
  `.result` is the one that hits.

## Parameters (source: Confluence "Query language howto", AnD/380469421)

| Param | Meaning |
|---|---|
| `tenantid` | required |
| `starttime`/`endtime` | epoch seconds. PHP sends neither when value is `-1` |
| `sync=1` | blocking. `sync=0` returns handle, re-call until done |
| `collsel=0` | **required with explicit `collection=`** — collection selection is ON by default and would override it |
| `collection=event_admin_audit_logs` | Mongo `tenant_<tid>_v2.event_admin_audit_logs` |
| `sortby=-timestamp` | newest first (PHP default unless `$unsorted`) |
| `limit`/`offset` | PHP `events()` caps limit at **50000** |
| `query` | NS query lang, e.g. `(audit_log_event eq 'X')`. Substring match not in example — filter client-side |
| `fields` | projection, comma list |
| `usecache` | `r`/`w`/`rw`(default)/`ro`. **Raw query + `sync=1` never cached** → every call hits Mongo |
| `pgncache=1` | pagination cache (ENG-94908), used by PHP `events($usePaginationCache=true)` |

## Perf rules (Confluence "REST API / Query Service Improvements", ENG/987695203)

- Deep `offset` is slow → page with small time windows instead (walkback 7d steps), not offset 10k+.
- Don't combine `starttime/endtime` with `_insertion_epoch_time` inside `query` — scans huge range.
  Use `insertionstarttime`/`insertionendtime` instead.

## Row gotchas

- `supporting_data.data_values` (single-element array) and `details` may be **json-compress-base64**
  encoded. PHP decodes via `isJsonCompressBase64`/`unJsonCompressBase64`
  (`Rest_model.php:167`). Raw curl output shows the encoded blob — decode before grepping.
- Fields seen in use: `timestamp`, `user`, `audit_log_event` (human desc, not PHP event key),
  `severity_level` (1 Alert/2 Critical/4 Warning/6 Info), `supporting_data.{data_type,data_values}`.
- `Service_model::constructURL` skips access-method query injection for this collection.

## Where PHP calls it

- `Query_service_model::events('audit', ...)` → `event_admin_audit_logs` (`Query_service_model.php:1391`), `sync=1`, `sortby=-timestamp`.
- `scripts/scan_tenant_notifications.php` — standalone cross-tenant scan (ENG-776534), good template.

## Retention / history

- UI Audit Log page caps at 90 days; Mongo collection itself goes back further — Louis's
  walkback ran 2024-10-10 → 2022-09-08 successfully (Confluence personal page "Audit Logs",
  8231486205, has `audit_log_walkback.sh`).
- Sumo has only 14/60/90 days → use queryservice for anything older ([sumo](sumo.md)).

## Pipeline + migration

- Write path: producer → GEF `:50051` → eventservice → Kafka `event_mongo_others` →
  db-ingestion-service → Mongo `tenant_<tid>_v2.event_admin_audit_logs` → read by queryservice
  `searchapiv1` (MTP/8844279907, MTP/8845099050).
- **Migrating to StarRocks** (ENG/7665680427, NPLAN-4100, ENG-996965): table `audit_logs`, view
  `v_audit_logs_deduped`, served by `starrocks-query-service` at
  `GET /api/v2/events/datasearch/auditlog`. Dual-write during transition; Mongo path deprecated
  after cutover. Re-check which store is authoritative before trusting a "not found" from Mongo.
