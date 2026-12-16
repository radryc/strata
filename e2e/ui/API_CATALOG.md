# Strata API Catalog

**Purpose:** companion to `UI_ELEMENTS_CATALOG.md`. Single inventory of every HTTP
(and WebSocket) API surface across the Strata products, for E2E contract tests,
fixtures/seeding, negative-permission tests, and API-backed user journeys
(create/fire alert → verify UI, deployments/rollouts, injection/ingestion, SLOs,
on-call, telemetry, dashboards, collaboration, and every other domain).

**Date:** 2026-12-16  
**Conventions used in this file:**
- IDs are stable and grouped: `API-GRD-*` (Guardian), `API-FRG-*` (Forge),
  `API-DOC-*` (Doctor query/gateway), `API-SEN-*` (Sentinel/alerting/ruler/incident),
  `API-AGT-*` (Agent), `API-NW-*` (Nightwatch), `API-MFS-*` (MonoFS),
  `API-KES-*` (Kestrel), `API-LBE-*` (LB Edge), `API-ATL-*` (Atlas/Atlas Gateway),
  `API-HUB-*` (Hub contact). Journey IDs: `JRN-API-*`.
- Unless noted, JSON request (`Content-Type: application/json`) and JSON response.
- `tenant` / `partition` are normally query parameters on Doctor routes
  (`?tenant=<t>&partition=<p>`); UI defaults are `default` and the configured
  default partition. Kestrel scopes by project key / item ref in the path.
- Time values are RFC3339 unless noted; Doctor accepts unix seconds in some
  endpoints. Lists described as “envelope” are `{ "<name>": [...], ... }`.

---

## 1. Entry points, auth, and error conventions

### 1.1 App base URLs

| App | Base URL (local ingress) | API prefix | Source |
|---|---|---|---|
| Guardian | `http://guardian.strata.local` | `/api/*`, `/health`, `/auth/*` (SSO) | `guardian/internal/ui` |
| Forge | `http://127.0.0.1:<port>` (`forge ui`) | `/api/*` (token auth) | `guardian/internal/forge/api` |
| Doctor | `http://doctor.strata.local` | `/v1/*`, `/api/v1/*`, `/loki/api/v1/*`, `/api/*` (Tempo, Kestrel-style), `/healthz` | `doctor/internal/query`, `doctor/internal/{alerting,ruler,incident,ingest}`, `doctor/cmd/*` |
| Agent | `http://agent.strata.local` | `/api/*`, `/ws/chat`, `/metrics`; Nightwatch direct `/v1/*`, `/healthz`, `/ready` | `agent/backend/app` |
| MonoFS | `http://monofs.strata.local` (also prefix `/monofs`) | `/api/*`, `/health`, `/metrics`, `/debug/pprof/*`, SPA | `monofs/internal/router` |
| Kestrel | `http://kestrel.strata.local` | `/api/v1/*`, `/auth/*`, `/healthz` | `kestrel/internal/api` |
| LB Edge | `http://lb-edge...` (registry port) | `/api/*`, `/services`, `/healthz`, `/auth/*`, `/` UI | `lb/pkg/registry`, `lb/internal/auth` |
| Atlas | `http://atlas.strata.local` (`atlasd`) | `/v1/*`, `/healthz`, `/readyz`; gRPC `AtlasControl` | `atlas/internal/api`, `atlas/pkg/proto/atlas/v1/control.proto` |
| Atlas Gateway | `http://atlas-gateway.strata.local` | `/healthz`, `/readyz`, catch-all model API | `atlas/internal/gateway/proxy.go` |
| Hub contact | `https://<hub-site>` (Cloudflare Pages Function → Worker) | `POST /api/contact` | `hub/functions/api/contact.js`, `hub/contact-worker/src/index.js` |

### 1.2 Authentication / authorization matrix

| Product | Human auth | Machine/API auth | Authorization model |
|---|---|---|---|
| Guardian | SSO cookie/OIDC (`/api/me` shows principal); auth required for `/api/*` unless dev loopback/disabled | `Authorization: Bearer <token>` or internal token (`X-Guardian-Internal-Token`); M2M endpoints `/api/m2m/*`; break-glass/service tokens | Repo-managed access policy: reads filtered/404 for invisible partitions; mutations fail-closed and require admin/maintainer on target partition (except internal runbook/supply-chain token routes); cross-origin mutation check (Origin/Referer for cookie auth) |
| Forge | none (local loopback) | `X-Forge-Token` header or `?token=`; optional proxy identity header on loopback; `/api/health` open | Token gate on all `/api/*` except health; mutation Origin must be loopback/localhost or configured `AllowedOrigins` |
| Doctor query | OIDC browser session (`doctor_session` cookie) or Bearer JWT | `DOCTOR_BREAK_GLASS_TOKEN` / internal identity; metrics scrape token (`Authorization: Bearer` or `X-Doctor-Metrics-Token`) | `operationalAuthMiddleware`: anonymous blocked unless unrestricted; telemetry read requires telemetry grant; mutations + Atlas require operator/admin; audit routes audit/admin; sentinel proxy derives `X-Doctor-User/Groups/Admin/Partition-Access` + HMAC signature; Sentinel caps authoritative |
| Doctor Sentinel/alerting | proxied from Doctor | direct service token / HMAC-signed identity headers; FCB callback secret | Capabilities `alerts.read/ack/silence/silence.partition`, `alerts.rules.read/write`, `alerts.sources.read/write`, `alerts.receivers.read/write`, `alerts.delivery.read/retry`, `alerts.subspace.read/write/silence`, `slos.read/write`; admin/partition-scoped roles |
| Doctor Ingest | n/a | collector bearer token (`DOCTOR_INGEST_AUTH_TOKEN`) / optional mTLS | Tenant header `X-Doctor-Tenant`; ingest writes only |
| Doctor Ruler | n/a | service token + HMAC identity (`X-Doctor-Identity-Sig`) | Partition-scoped read/modify via authorizer |
| Agent | OIDC SSO session cookie `lagent_sso` (browser login `/api/auth/login`), or `agent_auth_required=false` | Bearer `<AGENT_API_TOKEN>` (or device-flow token); WS accepts `?token=`, Bearer header, or `lagent_sso` cookie | `require_api_auth` on all `/api/*` except health/info/auth status/login/callback; admin-only mutations (`PUT/DELETE /api/settings`, skill write/delete/reload, Steve harness reset) via `require_admin_auth` |
| Agent → Nightwatch | Agent derives user partition scope and sends `X-Nightwatch-Partition-Access` | `X-Nightwatch-Token` matches `NIGHTWATCH_PROXY_TOKEN` | Partition-scope filtering on overview/brief/assignments/incidents/activity; `__none__` means empty scope; `*` = machine identity |
| MonoFS | SSO/OIDC (`/auth/login`, `/auth/logout`, `/api/auth/me`) | Bearer token / internal authz | Admin-only API paths when OIDC enabled (`/api/ingest*` also allowed with access policy grants); per-repository/partition access filtering; whitelist for ingestion |
| Kestrel | `dev` mode trusts `X-Kestrel-Principal`; `token` mode Bearer token; `oidc` mode browser cookie `/auth/login`/`/auth/callback`/`/auth/logout` or Bearer ID token | Optional `KESTREL_API_TOKEN` bearer + `X-Kestrel-Principal` (admin) | Projects have owner/maintainer/viewer roles + configured admins; unauthorized reads/writes return 403/404 per handler; `401` in UI redirects to `/auth/login` |
| LB Edge | OIDC web login (`/auth/login`, `/auth/callback`, `/auth/logout`), public UI shell exempt | Service token (`LB_REGISTRY_TOKEN`, `Authorization: Bearer`); control requires configured groups (`LB_CONTROL_GROUPS`) or service identity | Public: `/`, `/ui`, `/fonts`, `/healthz`, `/ready`, `/metrics`; `/api/*` auth required; control paths `/api/routes/*/drain|restore` and `/api/drains*` require control group; non-HTML unauth returns 401 JSON, HTML redirects `/auth/login` |
| Atlas | OIDC bearer JWT claims (`atlas_scopes`/roles, `atlas_tenant`, `atlas_partitions`) or static token; dev `ATLAS_AUTH_DISABLED=true` | Bearer token (static or JWT) | Scopes `atlas.read`, `atlas.operate`, `atlas.admin`; tenant/partition allow-list; `If-Match`/`versionId` CAS on PUT/DELETE |
| Atlas Gateway | n/a | `Authorization: Bearer <virtual-key>` on catch-all | Virtual key model/poolSets/limits/budget/concurrency; pool cooldowns/failover; 429/401/403/503 errors |
| Hub contact | public form | none (honeypot + min fill-time `elapsedMs >= 1500`) | Validation + email rate limits; Cloudflare binding |

### 1.3 Error envelopes

| Product | Shape | Notes |
|---|---|---|
| Guardian | `{"error": "message"}` | Methods return 405; not-found 404; auth 401 `{"error":"authentication is required"}`; policy denial 403; conflict 409 |
| Forge | `{"error": "message"}` | `401 invalid forge token`; `403 cross-origin request rejected`; `409` alert write conflict; submit can return 200 `{result, error}` |
| Doctor query | `{"error": "message"}` (some handlers plain text `http.Error`, standard Prom/Loki/Tempo JSON) | 400/403/404/405/409/422/502/503; query cache headers `X-Doctor-Cache`, `X-Doctor-Partial`, `X-Doctor-Federation-*` |
| Doctor Sentinel/alerting | `{"status":"error","error":"message"}` | 404 used intentionally to hide inaccessible partition; 403 partition-wide silence forbidden |
| Doctor Ruler | `{"error": "message"}` | 403 authz; 404; 422 limits; 400 YAML/parse |
| Agent | FastAPI default `{"detail": "..."}` | 400/401/403/404/422/503/504 |
| Nightwatch direct | FastAPI default `{"detail": "..."}` | 400/401/403/404/503/504 |
| MonoFS | `{"success":false,"message":"..."}` or `{"error":"..."}` | 400/401/403/404/405/409/503; 404 JSON on unknown API under `/api/` |
| Kestrel | `{"error":{"code":"not_found|bad_request|forbidden|conflict|internal","message":"..."}}` | 201/204 used for create/delete; 409 for conflict/validation state |
| LB Edge | `{"error": "message"}` | 400/401/403/404/405/503; control error codes in body |
| Atlas | `{"error": "message"}` | 400/401/403/404/409 (CAS/stale epoch) |
| Atlas Gateway | `{"error":{"type":"<code>","code":"<code>","message":"..."}}` | codes: `missing_api_key`, `invalid_api_key`, `model_not_allowed`, `rate_limit_exceeded`, `budget_exceeded`, `concurrency_limit_exceeded`, `no_capacity_pool`, `upstream_unavailable`, `bad_request` |
| Hub contact | `{"ok":false,"error":"<code>"}` / success `{"ok":true,"id":"..."}` | error codes below |

### 1.4 Health/readiness/public endpoints (smoke tests)

| Product | Endpoint | Expected |
|---|---|---|
| Guardian | `GET /health` | 200 (JSON) |
| Forge | `GET /api/health` | 200 `{ok:true}` |
| Doctor query | `GET /healthz`, `GET /ready`, `GET /metrics` | 200; `/metrics` needs scrape token/admin |
| Doctor Sentinel | `GET /healthz`, `GET /ready` | 200 |
| Doctor Ruler | `GET /healthz` | 200 |
| Doctor Ingest | `GET /healthz` | 200 |
| Agent | `GET /api/health` (liveness), `GET /api/ready` (200/503), `GET /api/agent`, `GET /metrics` | health always 200 (`status:"ok"`), ready 200 only if LLM reachable |
| Nightwatch | `GET /healthz`, `GET /ready`, `GET /v1/health` | 200 |
| MonoFS | `GET /health`, `GET /metrics` | 200; `/health` returns `{status:"healthy",service:"monofs-router"}` (ingress may expose `/healthz` separately) |
| Kestrel | `GET /healthz` | 200 |
| LB Edge | `GET /healthz`, `GET /ready`, `GET /metrics` | 200; `/services` public? (under publicPath `/services` not exempt — check ingress; `/services` handler itself has no auth in registry mux) |
| Atlas | `GET /healthz`, `GET /readyz` | 200/503 |
| Atlas Gateway | `GET /healthz`, `GET /readyz` | 200 |
| Platform/SSO | Authentik discovery/login endpoints | 302/200 |

---

## 2. Guardian API (`API-GRD-*`)

Source: `guardian/internal/ui/server.go` route table plus feature handlers
(`registry.go`, `sets.go`, `rollouts.go`, `flags.go`, `traffic.go`, `scan.go`,
`runbooks.go`, `supplychain.go`, `display.go`, `probes.go`, `registry.go`,
`pushers_m2m.go`, `data.go`). Auth per §1.2; errors `{error}` unless noted.

### 2.1 Core/UI identity/catalog

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-01 | `GET /health` | public | — | 200 health payload |
| API-GRD-02 | `GET /api/me` | public/identity | — | `{authenticated, subject, email, groups, client_id, display}` |
| API-GRD-03 | `GET /api/v1/status/buildinfo` | public | — | `{status:"success", data:{...}}` |
| API-GRD-04 | `GET /api/client-config` | loopback or discovery token | — | MonoFS router config `{monofs:{...}}`; 403/404 |
| API-GRD-05 | `GET /api/access/policy` | internal token, admin, or loopback | — | Compiled JSON policy + `ETag`, `Cache-Control: no-store`; 503 if disabled |
| API-GRD-06 | `GET /api/access/explain` | admin | `?user=<id>&groups=a,b` | Access explanation; 400 missing user, 403 non-admin |
| API-GRD-07 | `GET /api/overview` | auth + partition visibility | — | Overview summary, partitions health, generatedAt |
| API-GRD-08 | `GET /api/catalog` | auth | — | Asset type catalog / metadata |
| API-GRD-09 | `GET /api/display-profiles` | auth | — | `{profiles:[...]}` |
| API-GRD-10 | `POST /api/display-profiles` | auth | Profile JSON | 201 created |
| API-GRD-11 | `GET /api/display-profiles/effective` | auth | — | `{profile, subject}` |
| API-GRD-12 | `PUT /api/display-profiles/effective` | auth | `{profile:"<id>"}` | 200 `{profile}` |
| API-GRD-13 | `GET/PATCH/PUT/DELETE /api/display-profiles/{id}` | auth/admin rules | Profile JSON | GET 200; PATCH/PUT 200; DELETE 204 |
| API-GRD-14 | `GET /api/display-profiles/bundle` | service token or admin | — | Bundle + `ETag`/version header; 403 otherwise |

### 2.2 Partitions, topology, history, rollouts, bundles

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-15 | `GET /api/partitions` | auth + visibility | — | Partition summaries |
| API-GRD-16 | `GET /api/partitions/{name}` | auth + visibility | — | Enriched partition detail; 404 invisible/unknown |
| API-GRD-17 | `DELETE /api/partitions/{name}` | maintainer/admin | — | `{success, partition, deletedPaths, deletionInProgress}`; 404/500 |
| API-GRD-18 | `GET /api/partitions/{name}/topology` | auth + visibility | — | Topology graph `{nodes, edges,...}` |
| API-GRD-19 | `GET /api/partitions/{name}/rollouts` | auth + visibility | `?since=&until=&limit=` (RFC3339, positive int) | Rollouts (default window 24h/limit); 400 bad time/limit |
| API-GRD-20 | `GET /api/partitions/{name}/history` | auth + visibility | `?since=&until=&limit=` | Deployment + event history |
| API-GRD-21 | `PUT /api/partitions/{name}/bundle` | maintainer/admin | `SaveBundleRequest`: `partition`, `partitionExpectedVersionID?`, `intents[{manifest,expectedVersionID?}]`, `removeMissingIntents?` | `SaveBundleResponse` `{success,batchRevisionID,partitionVersionID,intentVersionIDs,removedIntents}`; 400 validation |
| API-GRD-22 | `POST /api/partitions/{name}/validate` | maintainer/admin? | Same as bundle | Validation report (`issues`) |
| API-GRD-23 | `POST /api/partitions/{name}/reconcile` | maintainer/admin | `?forceApply=true` optional | `{success,partition,forceApply}`; 404/500 |
| API-GRD-24 | `GET /api/partitions/{name}/intents/{intent}/activity` | auth + visibility | — | Intent activity (task/log/drift info) |
| API-GRD-25 | `GET /api/rollouts` | auth + visibility | `?partition=&intent=&active=false|all=true` | `{rollouts:[...]}` |
| API-GRD-26 | `GET /api/rollouts/{id}` | auth + visibility | — | Rollout execution; 404/403 visibility |
| API-GRD-27 | `DELETE /api/rollouts/{id}` | maintainer/admin | — | `{deleted,id}`; 409 if active |
| API-GRD-28 | `POST /api/rollouts/{id}/{approve|abort|pause|resume}` | maintainer/admin | `{actor?, reason?}` | Updated execution; 404 unknown action/403/409 |

### 2.3 Sets (virtual groups of partitions)

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-29 | `GET /api/sets` | auth + visibility | — | `{sets:[{...set, partitionCount, childCount}], ungrouped}` |
| API-GRD-30 | `POST /api/sets` | maintainer/admin on ≥1 partition | `{name,description,parentId,labels,pinned?}` | Created set; 409 parent/cycle |
| API-GRD-31 | `GET /api/sets/{id}` | auth + visibility | — | Set view; 404 invisible |
| API-GRD-32 | `PATCH /api/sets/{id}` | admin (metadata) | Same fields | Updated set |
| API-GRD-33 | `DELETE /api/sets/{id}` | admin | — | `{status:"deleted",id}`; 409 not empty |
| API-GRD-34 | `POST /api/sets/{id}/move` | admin | `{parentId}` | Moved set; 409 cycle/parent |
| API-GRD-35 | `POST /api/sets/{id}/partitions` | maintainer/admin on every named partition | `{add:[], remove:[], primary?:bool}` | Updated set; 400 missing partition; 409 rules |

### 2.4 Flags, traffic, probes, observability

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-36 | `GET /api/flags` | auth + partition visible | `?tenant=&partition=` | `{configured,enabled,tenant,partition,flags[],version,generatedAt,warning?}`; 400 missing partition; 502 upstream |
| API-GRD-37 | `GET /api/flags/evaluate` | auth + partition visible | `?flagKey=&partition=&tenant=&context=<json>&defaultValue=` | Flag evaluation result; disabled/unreachable returns default + warning |
| API-GRD-38 | `GET /api/traffic/loadbalancers` | auth + visibility | `?provider=&source=&partition=&q=` (repeatable provider/source/partition) | `{records,...}` inventory; unauthenticated lb-edge records hidden unless dev |
| API-GRD-39 | `POST /api/traffic/actions` | maintainer/admin? (mutation guard) | `{provider:"lb-edge",action:"drain|restore",port,backendIP?,backendPort?,reason?,ttl?}` | 200 `{provider,action,port,result}`; 501 cloud providers; 409 lb-edge not configured; 502 upstream |
| API-GRD-40 | `GET /api/probes` | auth + visibility | `?pusher=&cluster=&partition=&service=&status=` | `{probes:[...]}` with ETag |
| API-GRD-41 | `GET /api/probes/{id}` | auth + visibility | — | Single probe result; 404 |
| API-GRD-42 | `GET /api/observability/identities` | auth + visibility | — | `{identities:[...]}` with ETag |

### 2.5 Registry (pushers/repos)

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-43 | `GET /api/pushers` | auth + visibility | `?summary_only=true` or filters `provider,region,account,cluster,status,version,q,updated_since,outliers=1,limit,cursor,summary=1` | `{pushers,total,matched,nextCursor,hasMore,summary?}` or fleet summary |
| API-GRD-44 | `POST /api/pushers` | admin/maintainer | `Pusher` JSON (`name,provider,account,region,cluster,observedApiUrl,token?,tokenEnv?,capabilities?,...`) | Saved pusher |
| API-GRD-45 | `GET /api/pushers/summary` | auth | — | Fleet summary |
| API-GRD-46 | `GET /api/pushers/{name}` | auth | — | Pusher detail (token redacted unless allowed) |
| API-GRD-47 | `GET /api/pushers/{name}` (also `/metadata` suffix) or `DELETE /api/pushers/{name}` | auth; delete mutation auth | — | GET 200 (token redacted unless allowed); DELETE `{status:"deleted",name}`; unknown action 404 |
| API-GRD-48 | `GET /api/repos` | auth | — | `{repos:[...]}` (includes synthetic native repo) |
| API-GRD-49 | `POST /api/repos` | admin/maintainer | `Repo` JSON (`name,pusher,source,sourceType,branch,assemblySubdir,bindings?`) | Saved repo |
| API-GRD-50 | `GET /api/repos/{name}` | auth | — | Repo or 404 (native repo supported) |
| API-GRD-51 | `DELETE /api/repos/{name}` | admin | — | `{status:"deleted",name}`; 400 native repo |
| API-GRD-52 | `PUT /api/repos/{name}/bindings` | admin/maintainer | `{bindings:[RepoBinding]?, pusher?}` | Updated repo; bindings contain `partition,path,partitionPath,sourcePath,selector,account,region,display` |
| API-GRD-53 | `POST /api/repos/{name}/ingest` | admin/maintainer | — | `{repo,partitions,intents}`; 400/404 |
| API-GRD-54 | `POST /api/repos/{name}/notify` | readable access policy/internal token for CI | `{commit?,...}` | Records CI merge notification / regenerates observed intents |

### 2.6 Scans and unmanaged stacks

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-55 | `GET /api/scans` | auth | — | List scans (visibility-filtered) |
| API-GRD-56 | `POST /api/scans` | admin/maintainer | `{pusher, account?, regions?[], includeResourceTypes?[], excludeResourceTypes?[], inventory?, inventoryDetail?}` | 202/200 scan queued `{scanID,pusher,account,status}` |
| API-GRD-57 | `GET /api/scans/{id}` | auth + visibility | — | Scan result or `{status:"queued|running"}`; 404 |
| API-GRD-58 | `GET /api/scans/{id}/bundle` | auth + target partition visible | `?partition=<p>&grouping=&pusher=&types=a,b` | Generated bundle response; 400 missing partition |
| API-GRD-59 | `GET /api/aws/unmanaged` | auth | — | Unmanaged/missing-repo stack inventory |
| API-GRD-60 | `POST /api/aws/unmanaged/{stack}/associate` | admin/maintainer | `{repoName,repoUrl,branch,partition,path,pusher,account,region,template,interval}` | Association result; 400 |

### 2.7 Runbooks and supply chain

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-GRD-61 | `GET /api/runbooks` | auth (or internal token) | — | `{generatedAt, runbooks:[...], runs:[...]}` (5s cache, filtered) |
| API-GRD-62 | `GET /api/runbooks/match` | auth | `?partition=&alert=<repeat>` | Matching runbooks for partition/alerts |
| API-GRD-63 | `GET /api/runbooks/{id}` | auth | — | Runbook; 404/visibility |
| API-GRD-64 | `POST /api/runbooks/{id}/run` | maintainer/admin or internal token | `{tenant?, partition?, parameters?:{k:v}}` (empty body allowed → defaults) | Queued run; 403 scope mismatch |
| API-GRD-65 | `GET /api/runbooks/runs/{runId}` | auth | — | Run state |
| API-GRD-66 | `POST /api/runbooks/runs/{runId}/approve` | maintainer/admin/internal | `{approver?}` | Approval queued; 400 missing approver if unresolved |
| API-GRD-67 | `POST /api/runbooks/runs/{runId}/deny` or `/cancel` | maintainer/admin/internal | `{actor?}` | Updated run |
| API-GRD-68 | `GET /api/supplychain/attestations` | auth | `?tenant=&repo=&digest=` | Raw attestation JSON; 400 missing params; 404 |
| API-GRD-69 | `POST /api/supplychain/attestations` | internal token only | `sc.Attestation` (`tenant,repo,digest,...`) | 201 `{path}`; 403 |
| API-GRD-70 | `GET /api/supplychain/policy` | auth | — | Current policy (default if absent) |
| API-GRD-71 | `GET /api/supplychain/waivers` | auth | — | Same as policy |
| API-GRD-72 | `POST /api/supplychain/waivers` | maintainer/admin/internal | `{cve, reason, approvedBy, expires?}` | 201 waiver; replaces matching CVE; 400 missing fields |

### 2.8 Machine-to-machine (`/api/m2m/*`)

| ID | Method + Path | Auth | Notes |
|---|---|---|---|
| API-GRD-73 | `GET /api/m2m/overview` | M2M token | Same overview for machine callers (no user partition filter) |
| API-GRD-74 | `GET /api/m2m/partitions` | M2M token | Full partition list |
| API-GRD-75 | `GET /api/m2m/partitions/{name}` | M2M token | Partition detail |
| API-GRD-76 | `GET /api/m2m/pushers` | M2M token | Paginated pusher list; redacted tokens; `includeTokens=1` reveals only with internal token |
| API-GRD-77 | `GET /api/m2m/pushers/{name}` | M2M token | Single pusher |
| API-GRD-78 | `GET /api/m2m/federation/partitions` | M2M token | Federation partition list |

### 2.9 Guardian flags service (standalone `strata-flags`)

Source: `guardian/flags/service/service.go`.

| ID | Method + Path | Params / body |
|---|---|---|
| API-GRD-79 | `GET /v1/flags` | list flags for tenant/partition (per service API) |
| API-GRD-80 | `GET /v1/flags/stream` | SSE flag update stream |
| API-GRD-81 | `GET /v1/flags/{key}` | flag definition |
| API-GRD-82 | `PUT /v1/flags/{key}` | update flag definition |
| API-GRD-83 | `POST /v1/flags/{key}/kill` | kill switch |
| API-GRD-84 | `POST /v1/evaluate` | evaluate flag |

---

## 3. Forge API (`API-FRG-*`)

Source: `guardian/internal/forge/api/server.go`. All routes except `GET /api/health`
require `X-Forge-Token` (or `?token=`); mutations reject cross-origin requests unless
allowed. JSON body/response; errors `{error}`.

| ID | Method + Path | Params / body | Success / notes |
|---|---|---|---|
| API-FRG-01 | `GET /api/health` | — | 200 `{ok:true}` (no auth) |
| API-FRG-02 | `GET /api/overview` | — | Repo root, display keys, partitions, validation summary |
| API-FRG-03 | `GET /api/catalog` | — | `{assetTypes, quotaProfiles}` |
| API-FRG-04 | `GET /api/partition` | `?name=<partition>` | Partition detail: config YAML, intents, alerts, quota, values, access template/exists, quotaProfiles; 404 |
| API-FRG-05 | `POST /api/partition` | `{name,repo?,source?,branch?,deletionPolicy?,interval?,force?}` | 201 `{name,configPath,repoConfigPath}`; 400 |
| API-FRG-06 | `POST /api/intent` | `{partition,name,pusher?,cluster?,namespace?,force?}` | 201 `{name,path}`; 404 partition |
| API-FRG-07 | `POST /api/quota` | `{partition, quota?:<policy.Quota>, clear?:bool}` | 200 `{path,quota,cleared}`; 400 validation or neither quota/clear |
| API-FRG-08 | `POST /api/access` | `{partition, yaml}` | 200 `{path}`; validates partition access YAML; 400 |
| API-FRG-09 | `POST /api/values` | `{partition,intent?,asset?,values?,clear?}` | 200 `{path,cleared}`; precedence partition < intent < asset |
| API-FRG-10 | `POST /api/validate` | (no body) | Validation result `{partitionsChecked,errors,warnings,diagnostics[]}` |
| API-FRG-11 | `POST /api/asset` | `{partition,intent,type,name,image?,replicas?,port?,properties?}` | 200 `{path}`; type-specific validation (Compute image required, Secret secretRef) |
| API-FRG-12 | `POST /api/asset/connect` | `{partition,intent,from,to}` | 200 `{path}` (dependsOn edge) |
| API-FRG-13 | `POST /api/probe` | `{partition,intent,asset,name?,path?,port?}` | 200 `{path}` (adds Probe asset) |
| API-FRG-14 | `POST /api/secret` | `{partition,intent,asset,env,ref}` | 200 `{path}` (attaches secret ref) |
| API-FRG-15 | `POST /api/alert/suggest` | `{partition, overwrite?}` | 200 `{yaml}` generated starter alert group |
| API-FRG-16 | `POST /api/alert/write` | `{partition, overwrite?}` | 200 `{path}` writes `alerts/suggested-health.yaml`; 409 if exists without overwrite |
| API-FRG-17 | `POST /api/submit` | `{partition,message,title?,body?,all?,dryRun?,confirm?}` | 200 `{result}` (or `{result,error}` on submit error); 400 confirm required for real; 501 submit not configured |
| API-FRG-18 | `GET /api/status` | — | `{proposals:[...]}` from local proposal cache |
| API-FRG-19 | `GET /api/display` | — | `{keys:{...}}` display alias map |

---

## 4. Doctor API (`API-DOC-*`)

Doctor is a composition of services: **doctor-query** is the public gateway (UI +
Prometheus/Loki/Tempo + SQL + dashboards/etc.) and proxies to sentinel, ruler,
oncall, ingest, guardian, atlas. Direct service endpoints are listed separately
because UI calls go through the query gateway.

### 4.1 Doctor query: UI config/health and operational endpoints (`API-DOC-*`)

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-DOC-01 | `GET /healthz` | public | — | 200 |
| API-DOC-02 | `GET /ready` | public | — | Loki readiness alias; 200/503 |
| API-DOC-03 | `GET /metrics` | scrape token/admin | — | Prometheus metrics; unauth 401, non-admin 403 |
| API-DOC-04 | `GET /v1/ui/config` | public (identity-aware) | — | `{default_tenant, guardian_url, default_partition, accessible_partitions?}` |
| API-DOC-05 | `GET /v1/ui/user` | public (identity-aware) | — | Identity claim subset |
| API-DOC-06 | `GET /api/v1/status/buildinfo` | public | — | Prometheus buildinfo envelope |
| API-DOC-07 | `GET /v1/access/metrics/preview` | public/identity | — | `{subject,enforced,restricted,unrestricted,partitions[]}` metrics ACL state |
| API-DOC-08 | `GET /v1/access/metrics/rejected` | operator/telemetry read | `?tenant=&limit=` | Rejected/accepted metric writes proxied from ingest; 503 if ingest URL unset |
| API-DOC-09 | `GET /v1/quota` | operator/telemetry | `?partition=&limit=` | Quota dashboard `{enabled,policyReady,mode,defaults,subject[],partitions[],ingest?,truncated?}` |
| API-DOC-10 | `GET /v1/cache/stats` | operator/telemetry | `?tenant=` | Metric cache stats |
| API-DOC-11 | `GET /v1/prefetch/candidates` | operator/telemetry | query supported by handler | Prefetch candidates |
| API-DOC-12 | `GET /v1/audit/events`, `GET /v1/audit/status` | audit/admin scope | query | Audit events/status; 403 without audit/admin |
| API-DOC-13 | `GET /v1/display-profiles`, `GET /v1/display-profiles/effective` | auth | — | Display profiles/effective mapping |
| API-DOC-14 | `POST/PUT/DELETE /v1/display-profiles*` | operator (`CanOperateAny`) | Profile JSON | Mutations require operator scope (handled by operational auth middleware; display profile store) |

### 4.2 Telemetry query — logs, traces, metrics, SQL, services, federation

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-DOC-15 | `GET /v1/logs/services` | telemetry logs grant | `?tenant=&partition=&include=traces,aws` | `{tenant,services[],partitions[],identities[],log_groups[]}`; 3s discovery cache; header `X-Doctor-Cache` |
| API-DOC-16 | `GET /v1/logs/search` | telemetry logs grant | `?tenant=&partition=&intent=&asset=&service=&q=&logGroup=|log_group=&from=&to=&limit=` (limit 1–1000, default 100/1h) | `{service,query,partition,intent,asset,returned,results[]}`; 422 broad AWS scope; 403 access denied |
| API-DOC-17 | `GET /v1/logs/count` | telemetry logs grant | same scope params | Log count result |
| API-DOC-18 | `POST /v1/sql/query` | authenticated; read-only query (no operator mutation needed) | `{dataset:"logs|metrics|traces", query, from?, to?, limit?}` (query ≤32KiB, range ≤7d, max rows capped) | `{dataset,nodes:[{node_id,address,result:{columns,rows,row_count,duration_ms,truncated?},error?}],restricted,visible_partitions}`; `Cache-Control: no-store`; 400/403/422 |
| API-DOC-19 | `GET /v1/metrics/range` | telemetry metrics grant | `?tenant=&metric=<name>&from=&to=` | `{metric,points[]}`; 400 missing metric; 422 too broad |
| API-DOC-20 | `GET /api/v1/label/__name__/values` | telemetry metrics grant | `?tenant=&partition=&source=&q=&limit=` etc. | Metric name catalog with `X-Doctor-Metric-Total`, `X-Doctor-Metric-Truncated`, `X-Doctor-Partial` |
| API-DOC-21 | `GET /api/v1/label/{label}/values` | telemetry metrics grant | `?tenant=&...` | Prometheus label values |
| API-DOC-22 | `GET /api/v1/labels` | telemetry metrics grant | `?tenant=&...` | `{status,data:[]}` |
| API-DOC-23 | `GET /api/v1/metadata` | telemetry metrics grant | `?metric=` | Metric metadata map |
| API-DOC-24 | `GET /api/v1/query` | telemetry metrics grant | Prometheus `query`, `time`, `tenant`, `partition` | Prometheus query envelope; headers `X-Strata-Cache`, `X-Strata-Cache-Tier` on UI calls |
| API-DOC-25 | `GET /api/v1/query_range` | telemetry metrics grant | `query`, `start`, `end`, `step`, `tenant`, `partition` | Prometheus range envelope |
| API-DOC-26 | `GET /api/v1/series`, `GET /api/v1/query_exemplars`, `GET /api/v1/rules` | telemetry metrics grant | Prometheus params | Prometheus-compatible series/exemplars/rules |
| API-DOC-27 | `GET /v1/traces/recent` | telemetry traces grant | `?tenant=&service=&from=&to=&limit=&cursor=` (limit ≤500, default 100/1h) | `{returned,traces[],has_more,next_cursor,page_size}`; 400 bad cursor |
| API-DOC-28 | `GET /v1/traces/{traceId}` | telemetry traces grant | `?tenant=` | Trace spans/waterfall; 404 not found; resolves recent IDs over 24h |
| API-DOC-29 | `GET /v1/traces/count` | telemetry traces grant | scope params | Trace count |
| API-DOC-30 | `GET /v1/spans/search` | telemetry traces grant | TraceQL/span search params | Span search result |
| API-DOC-31 | `GET /api/search` | telemetry traces grant | Tempo search params (`q`, `start`, `end`, `limit`, `tags`, `service`, etc.) | Tempo search response |
| API-DOC-32 | `GET /api/traces/{id}`, `GET /api/v2/traces/{id}` | telemetry traces grant | — | Tempo trace by ID |
| API-DOC-33 | `GET /api/search/tags`, `GET /api/search/tag/{tag}/values`, `/api/v2/search/tags`, `/api/v2/search/tag/{tag}/values` | telemetry traces grant | Tempo tag params | Tag discovery |
| API-DOC-34 | `GET /api/metrics/query_range`, `GET /api/metrics/query` | telemetry metrics grant | Tempo metrics query params | TraceQL metrics query |
| API-DOC-35 | `GET /api/echo` | public | — | Echo test |
| API-DOC-36 | `GET /api/status/buildinfo` | public | — | Tempo buildinfo |
| API-DOC-37 | `GET /loki/api/v1/query_range`, `/query`, `/labels`, `/label/{name}/values`, `/series`, `/index/stats`, `/index/volume`, `/index/volume_range`, `/patterns`, `/detected_fields`, `/detected_labels`, `/status/buildinfo` | telemetry logs grant | Standard Loki params (`query`, `start`, `end`, `limit`, `step`, `tenant`, `partition`, etc.) | Loki-compatible responses; unknown subroutes 404 JSON for API clients (never SPA HTML) |
| API-DOC-38 | `GET /v1/services/discover` | telemetry read | `?tenant=&from=&to=&partition=&service=` | Service catalog discovery `{services,...}` |
| API-DOC-39 | `GET /v1/services/suggest` | telemetry read | `?q=` etc. | `{suggestions:[]}` |
| API-DOC-40 | `GET /v1/federation/status` | operator/telemetry | — | Federation status |
| API-DOC-41 | `GET /v1/federation/targets` | operator/telemetry | `?limit=&account=&region=&partition=&q=&cursor=` | `{targets[],...nextCursor/hasMore}`; UI also calls `/v1/proxy/endpoints?limit=200` |
| API-DOC-42 | `GET /v1/federation/plan` | operator/telemetry | query/body per federated plan | Federation query plan |
| API-DOC-43 | `GET /v1/proxy/endpoints` | operator/telemetry | `?limit=` | Proxy endpoint catalog |
| API-DOC-44 | `GET /v1/guardian/overview` | auth | — | Guardian overview (proxied) |
| API-DOC-45 | `GET /v1/guardian/health` | auth | query | Guardian health |
| API-DOC-46 | `GET /v1/guardian/topology` | auth | `?partition=&tenant=` | Doctor topology view built from Guardian data |
| API-DOC-47 | `GET /v1/guardian/events` | auth | query | Guardian event history |
| API-DOC-48 | `GET /v1/guardian/probes` | auth + partition filtering | forwards query to Guardian `/api/probes` | `{probes[],pusherSummary}`; 503 if Guardian URL unset |
| API-DOC-49 | `GET /v1/dashboards`, `GET /v1/dashboards/{tenant}/{id}`, `PUT`, `DELETE` | auth; mutations operator | list `?tenant=&...`; doc JSON | Dashboard CRUD; PUT supports `If-Match`; UI download `?format=json|yaml&download=1` |
| API-DOC-50 | `GET /v1/dashboards/{tenant}/{id}/versions` | auth | — | `{versions:[]}` |
| API-DOC-51 | `POST /v1/dashboards/import`, `GET /v1/dashboards/export` | operator | JSON/YAML body / export params | `{imported}` / export file; UI imports via multipart/JSON text |
| API-DOC-52 | `GET /v1/errors`, `GET /v1/errors/{id}`, `POST /v1/errors/{id}/status` | auth + partition visible | `?tenant=&partition=&service=&status=`; body `{status:"open|resolved|ignored",assignee?,release?}` | Error issue list/detail/status; 400 invalid status; 403 partition denied |
| API-DOC-53 | `GET /v1/profiles/services`, `/v1/profiles/summary`, `/v1/profiles/query`, `/v1/profiles/flamegraph` | auth + partition scope | `?partition=&service=&type=&from=&to=`; flamegraph `?id=&diff=&format=&top=` | Profile services/summary/query/flamegraph; raw pprof via same link without JSON params |
| API-DOC-54 | `GET /v1/backup/catalog` | auth | — | `{catalog:[{component,rpo,rto,method,cadence}],restoreOrder[]}` |
| API-DOC-55 | `GET /v1/cost`, `GET /v1/cost/...` | operator/telemetry | query | Cost analytics dashboard/cost router |
| API-DOC-56 | `GET /v1/rum/summary` | auth | `?tenant=&from=&to=` | RUM summary with vitals/topPages |
| API-DOC-57 | `POST /v1/rum/ingest` | public (collector) | RUM batch `{tenant, events:[...]}` | 202/200; ingest adds partition redaction |
| API-DOC-58 | `GET /rum.js` | public | — | RUM browser SDK JS |
| API-DOC-59 | `GET /v1/atlas/*` | operator | path suffix proxied to Atlas `/v1/*` (pools, poolsets, workloads, plans, decisions, keys, events, simulate, drain, restore, freeze, unfreeze) | See `API-ATL-*`; 503 if `DOCTOR_ATLAS_URL` unset; `/v1/atlas/events` is local timeline not proxied |

### 4.3 Sentinel alerting API (via Doctor gateway; direct sentinel same paths)

Source: `doctor/internal/alerting/api.go`, `service.go` (`handleSentinelProxy`),
`subspace.go`, `slo_api.go`. Common query `?tenant=&partition=`; JSON envelopes;
error `{status:"error", error:"..."}`. Capabilities per §1.2.

| ID | Method + Path | Capability / auth | Params / body | Success / notes |
|---|---|---|---|---|
| API-SEN-01 | `GET /v1/alerts` | `alerts.read` or `alerts.subspace.read` for `scope=subspace` | `?tenant=&partition=&status=&severity=&source=` (or `scope=subspace`) | `{alerts:[...],returned}`; statuses firing/pending/silenced/resolved/no_data; decorated with silences/acks |
| API-SEN-02 | `GET /v1/alerts/{fingerprint}` | `alerts.read` | `?tenant=&partition=` | Alert detail; 404 invisible |
| API-SEN-03 | `POST /v1/alerts/{fingerprint}/ack` | `alerts.ack` | `?tenant=&partition=` | Ack alert, returns Alert; DELETE = unack |
| API-SEN-04 | `DELETE /v1/alerts/{fingerprint}/ack` | `alerts.ack` | same | Unack alert |
| API-SEN-05 | `GET /v1/alerts/silences` | `alerts.read` | `?tenant=&partition=` | `{silences:[]}` |
| API-SEN-06 | `POST /v1/alerts/silences` | `alerts.silence` (+ `alerts.silence.partition` for scope=partition) | `Silence` JSON (`scope:instance|rule|service|partition`, `matchers[{name,operator,value}]`, `endsAt`/duration, `comment`, `createdBy?`, `tenant?`, `partition?`) | 201 created silence; 403 elevated needed for partition scope; 400 validation |
| API-SEN-07 | `DELETE /v1/alerts/silences/{tenant}/{partition}/{id}` | `alerts.silence` | path params | `{status:"success"}`; 404 |
| API-SEN-08 | `POST /v1/alerts/subspace` | `alerts.subspace.write` or service token | `SubspaceRequest`: `tenant?, source?, sourcePartition?, severity?, labels?, annotations?{summary,...}, audience{type,partitions?,groups?}, dedupeKey, startsAt?, expiresAt?` | 202 `{status:"accepted",alert}`; 400 validation; 403 |
| API-SEN-09 | `POST /v1/alerts/subspace/preview` | auth | SubspaceRequest | Audience preview `{audienceType,partitions,groups,channels,note}` |
| API-SEN-10 | `POST /v1/alerts/subspace/{idOrDedupeKey}/resolve` | `alerts.subspace.write` / service token | `?tenant=` | Resolved Alert; 404 |
| API-SEN-11 | `GET /v1/alerts/capabilities` | auth | `?tenant=&partition=` | `{capabilities:[...]}` used for UI gating (`alerts.ack`, `alerts.silence`, `alerts.subspace.write`, `alerts.rules.write`, `alerts.sources.write`, `alerts.receivers.write`, etc.) |
| API-SEN-12 | `GET /v1/alerts/summary` | auth + visible | `?tenant=` | Tenant alert summary per partition |
| API-SEN-13 | `GET /v1/alerts/sources` | `alerts.sources.read` | `?tenant=&partition=` | `{sources:[{name,mode,status,...}]}` |
| API-SEN-14 | `GET /v1/alerts/sources/aws/policy` | `alerts.sources.read` | `?tenant=&partition=` | `AWSPolicy` |
| API-SEN-15 | `PUT /v1/alerts/sources/aws/policy` | `alerts.sources.write` | `AWSPolicy` body | `{status,policy}` |
| API-SEN-16 | `GET/PUT /v1/alerts/sources/gcp/policy` | `alerts.sources.read/write` | `GCPPolicy` body | policy |
| API-SEN-17 | `GET/PUT /v1/alerts/sources/guardian/policy` | `alerts.sources.read/write` | `GuardianPolicy`: `attentionFor, errorFor, unavailableFor, alertOnLocked` (validation/config) | policy |
| API-SEN-18 | `GET /v1/alerts/sources/aws/excluded` | `alerts.sources.read` | query | Excluded AWS alarms |
| API-SEN-19 | `GET /v1/alerts/receivers` | `alerts.receivers.read` | `?tenant=&partition=` (no partition = legacy tenant config) | Partition routing `{receivers[],routes[],alertRoutes[],partitionReceiver,defaultReceiver}` or tenant config |
| API-SEN-20 | `PUT /v1/alerts/receivers` | `alerts.receivers.write` (tenant-wide requires admin) | `PartitionRouting` / `ReceiverConfig` JSON: `receivers[{name,type,description,target,url,urlEnv,secretEnv,severities[]}]`, `routes[{name,match[{name,operator,value}],receivers[]}]`, `alertRoutes[{source,alert,receiver}]`, `partitionReceiver`, `defaultReceiver` | `{status:"success"}`; reconciles currently firing alerts |
| API-SEN-22 | `GET /v1/alerts/routing/overview` | admin/allow-all | `?tenant=` | Tenant receiver/route overview |
| API-SEN-23 | `GET /v1/alerts/delivery` | `alerts.delivery.read` | `?tenant=&partition=` | `{delivery:[{id,fingerprint,channel,status,attempts,lastError,updatedAt}]}` (UI type `DeliveryRecord`) |
| API-SEN-24 | `GET /v1/alerts/inventory` | `alerts.rules.read` / read | `?tenant=&partition=` | Inventory of definitions: Sentinel rules, Guardian built-ins, AWS/GCP/other sources, unmanaged alerts, instances counts, firing/pending counts |
| API-SEN-25 | `GET /v1/alerts/rules` | `alerts.rules.read` | `?tenant=&partition=` | `{groups:[{tenant,partition,group,interval,rules,alerts:[{alert,kind,mode,signal,severity,notify,summary}]}]}` |
| API-SEN-26 | `GET /v1/alerts/rules/{tenant}/{partition}/{group}` | `alerts.rules.read` | — | Rule file JSON if `Accept: application/json`, else YAML; 404 |
| API-SEN-27 | `PUT /v1/alerts/rules/{tenant}/{partition}/{group}` | `alerts.rules.write` | YAML or JSON rule file (`AlertRuleFile`: groups with rules guided/PromQL/log/trace) | 200 `{status:"success",tenant,partition,group}`; 400 parse/validate |
| API-SEN-28 | `DELETE /v1/alerts/rules/{tenant}/{partition}/{group}` | `alerts.rules.write` | — | `{status:"success"}` |
| API-SEN-29 | `POST /v1/alerts/rules/preview` | `alerts.rules.read` | `?tenant=&partition=`; body `{kind?, spec?:AlertSpec, expr?, log?:LogRuleSpec, trace?:TraceRuleSpec}` | `{kind?, expr, value?, wouldFire, instances?, data?}`; log/trace require count backend (503 if absent); 400 invalid spec/expr; 502 query error |
| API-SEN-30 | `POST /v1/alerts/rules/compile` | `alerts.rules.read` | `?tenant=&partition=`; `{spec:AlertSpec}` | `{expr}` compiled PromQL; 400 |
| API-SEN-31 | `POST /v1/alerts/rules/test` | `alerts.rules.read` | `?tenant=&partition=&group=` | `{results:[RuleEvalResult]}` evaluating stored group immediately |
| API-SEN-32 | `GET /v1/alerts/rules/cost` | `alerts.rules.read` | `?tenant=` | `{groups[],estimatedMonthlyUsd,unitUsd}` rule cost estimate |
| API-SEN-33 | `POST /v1/alerts/intake/guardian` | service/internal token | Guardian alert event JSON | Intake alert (guardian source); 405/403 etc. |
| API-SEN-34 | `POST /v1/alerts/intake/{source}` / `POST /v1/alerts/intake/preview/{source}` | source/service auth | source-specific alert event / preview | Generic source intake / validation preview |
| API-SEN-35 | `POST /v1/alerts/intake/fcb/ack` | FCB callback secret | `FCBAckPayload`: `schemaVersion,pageId,alertId,kind?,tenant?,partition?,title?,action,status?,deviceId?,deviceName?,owner?,targetId?,note?,respondedAt?` | Ack callback; disabled when secret empty unless AllowAll |
| API-SEN-36 | `GET /v1/slos` | `slos.read` | `?tenant=&partition=` | `{slos:[...views],returned}` |
| API-SEN-37 | `POST /v1/slos` | `slos.write` | `SLO` JSON (`tenant?,partition?,id?,name,service,kind,sli/probe,threshold,objective,window,notify[]`) | 201 created SLO; 400; 403 |
| API-SEN-38 | `GET /v1/slos/{id}` | `slos.read` | `?tenant=&partition=` | SLO view; 404 |
| API-SEN-39 | `PUT /v1/slos/{id}` | `slos.write` | SLO JSON (id forced path) | 200 updated; 400/403 |
| API-SEN-40 | `DELETE /v1/slos/{id}` | `slos.write` | — | `{status:"deleted",id}`; 404 |
| API-SEN-41 | `GET /v1/slos/{id}/series` | `slos.read` | `?tenant=&partition=&from=&to=&step=` (`from/to` RFC3339 or unix seconds; range ≤90d; step ≥30s) | Series buckets; 400 invalid time/step/range |
| API-SEN-42 | `GET /v1/slos/suggestions` | `slos.read` | `?tenant=&partition=` | `{suggestions:[],returned}` |
| API-SEN-43 | `POST /v1/slos/suggestions/dismiss` | `slos.write` | body `{key, tenant?, partition?}` | `{status:"dismissed",key}`; 400 key missing |

### 4.4 Incidents, alert sets, policy, postmortems (`API-INC-*`)

Source: `doctor/internal/incident/api.go`. Proxied via Doctor `/v1/incidents*`,
`/v1/alert-sets*`, `/v1/incident-policy`, `/v1/postmortem-engines`.
All take `tenant`/`partition` query unless noted. Capability: read via
`canRead` (alerts/slos/read), mutations via `canAck` (`alerts.ack` / rules write).

| ID | Method + Path | Params / body | Success / notes |
|---|---|---|---|
| API-INC-01 | `GET /v1/incidents` | `?tenant=&partition=&state=&set=&severity=` | `{incidents:[...],returned}` newest first; visibility-filtered when partition omitted |
| API-INC-02 | `GET /v1/incidents/{id}` | `?tenant=&partition=` | Incident detail; 404/500 |
| API-INC-03 | `POST /v1/incidents/{id}/ack` | `?tenant=&partition=` | Incident; requires ack capability |
| API-INC-04 | `POST /v1/incidents/{id}/unack` | same | Incident |
| API-INC-05 | `POST /v1/incidents/{id}/mitigate` | body `{note?, override?:bool}` | Incident; 409 `ErrAlertsFiring` when alerts still firing without override |
| API-INC-06 | `POST /v1/incidents/{id}/resolve` | body `{resolution}` | Incident; 409 invalid transition / resolve from open |
| API-INC-07 | `POST /v1/incidents/{id}/reopen` | — | Incident; 409 invalid transition |
| API-INC-08 | `POST /v1/incidents/{id}/notes` | body `{message}` | Incident with appended timeline note |
| API-INC-09 | `GET /v1/incidents/{id}/postmortem` | `?tenant=&partition=` | Postmortem doc; 404 |
| API-INC-10 | `PUT /v1/incidents/{id}/postmortem` | body `{markdown}` | Updated postmortem |
| API-INC-11 | `POST /v1/incidents/{id}/postmortem/analyze` | — | Analysis result; 503/errors as configured |
| API-INC-12 | `POST /v1/incidents/{id}/postmortem/publish` | — | Published doc with URL |
| API-INC-13 | `GET /v1/alert-sets` | `?tenant=&partition=` | `{sets:[...]}` |
| API-INC-14 | `POST /v1/alert-sets` | `AlertSet` JSON (`name,description?,severityFloor,matchers[{name,operator,value}],groupBy[],respectSilences?,respectAcks?,notify{receivers[],updateInterval?},postmortem{analysisProvider,engine,autoPublish?}`) | Created set |
| API-INC-15 | `PUT /v1/alert-sets/{name}` | same | Updated set |
| API-INC-16 | `DELETE /v1/alert-sets/{name}` | — | `{status:...}` |
| API-INC-17 | `POST /v1/alert-sets/preview` | AlertSet body | `{matchedAlerts,groups:[...]}` preview grouping |
| API-INC-18 | `GET /v1/incident-policy` | `?tenant=&partition=` | Policy (`mitigateDelay, autoResolveDelay, autoMitigate, autoResolve, resumeWindow, reopenWindow, maxUpdatesPerHour, analysisProvider, postmortemEngine, autoPublish`) |
| API-INC-19 | `PUT /v1/incident-policy` | Policy JSON | Updated policy |
| API-INC-20 | `GET /v1/postmortem-engines` | — | `{engines:[{name,...}]}` |

### 4.5 On-call (`API-ONC-*`) — proxied by Doctor query to doctor-oncall

Frontend paths; query gateway forwards `/v1/oncall/*` and requires maintainer/admin
for mutations, partition visibility for reads. Each accepts `?tenant=&partition=`.

| ID | Method + Path | Params / body | Success / notes |
|---|---|---|---|
| API-ONC-01 | `GET /v1/oncall/resolve` | `?tenant=&partition=` | Current on-call resolution |
| API-ONC-02 | `GET /v1/oncall/schedules` | `?tenant=&partition=` | `{schedules:[...]}` |
| API-ONC-03 | `PUT /v1/oncall/schedules/{id}` | `OnCallSchedule` JSON (`id,name,timezone,rotations[]`) | Saved schedule |
| API-ONC-04 | `DELETE /v1/oncall/schedules/{id}` | `?tenant=&partition=` | `{ok,id}` |
| API-ONC-05 | `POST /v1/oncall/import` | `{provider:"pagerduty|goalert|fcb", baseUrl?, token?, dryRun?}` | `{provider,dryRun,imported:[{id,name,created}],skipped?,schedules[]}`; 503 if service unconfigured |
| API-ONC-06 | `GET /v1/oncall/overrides` | `?tenant=&partition=` | `{overrides:[...]}` |
| API-ONC-07 | `POST /v1/oncall/overrides` | `OnCallOverride` JSON (`schedule,user,from,to,reason`) | Created override |
| API-ONC-08 | `DELETE /v1/oncall/overrides/{id}` | `?tenant=&partition=` | `{ok,id}` |
| API-ONC-09 | `GET /v1/oncall/escalations` | `?tenant=&partition=` | `{escalations:[...]}` |
| API-ONC-10 | `PUT /v1/oncall/escalations/{id}` | `OnCallEscalation` JSON (steps/JSON) | Saved escalation policy |
| API-ONC-11 | `DELETE /v1/oncall/escalations/{id}` | `?tenant=&partition=` | `{ok,id}` |

### 4.6 Doctor Ingest service (`API-ING-*`)

Source: `doctor/internal/ingest/service.go`. Usually internal service (collector/OTLP
gateway pushes); tenant header `X-Doctor-Tenant` / query.

| ID | Method + Path | Auth | Params / body | Success / notes |
|---|---|---|---|---|
| API-ING-01 | `GET /healthz` | public | — | 200 |
| API-ING-02 | `GET /api/v1/status/buildinfo` | public | — | buildinfo |
| API-ING-03 | `POST /v1/traces` | ingest token/mTLS | OTLP/JSON/protobuf traces body | accepted; generates rejected metrics etc. |
| API-ING-04 | `POST /v1/logs` | ingest auth | OTLP logs body | accepted |
| API-ING-05 | `POST /v1/metrics` | ingest auth | OTLP metrics body | accepted; rejected metrics accounted |
| API-ING-06 | `POST /v1/guardian/events` | ingest/internal auth | Guardian event payload | accepted/forwarded |
| API-ING-07 | `POST /v1/quota/usage` | ingest/internal auth | Quota usage payload | accepted |
| API-ING-08 | `GET /v1/ingest/metrics/rejected` | ingest/internal auth | `?tenant=&limit=` | Rejected/accepted metric writes (proxied by query API-DOC-08) |

### 4.7 Doctor Ruler / recording rules (`API-RUL-*`)

Source: `doctor/internal/ruler/api.go`. Direct service auth via service token +
signed identity; Doctor query proxies GET/POST `/v1/rules*` and PUT/DELETE with
partition authorization. Content types: GET group returns YAML; PUT accepts YAML.

| ID | Method + Path | Auth | Params / body | Success / notes |
|---|---|---|---|---|
| API-RUL-01 | `GET /v1/rules` | authz read | — | `{groups:[{partition,group,interval,rules}]}` filtered by partition access |
| API-RUL-02 | `GET /v1/rules/status` | auth | — | `{enabled,rulerId,leader,lease?,scheduler?}` |
| API-RUL-03 | `GET /v1/rules` status path; `POST /v1/rules/evaluate` | modify auth | `?partition=&group=` | `{results:[EvalResult]}` evaluates stored group; 400 missing params/403 |
| API-RUL-04 | `POST /v1/rules/backfill` | modify auth | query/body per handler | Replay rule group over explicit range (deterministic chunk IDs, idempotent) |
| API-RUL-05 | `GET /v1/rules/{partition}/{group}` | read auth | — | Rule group YAML; 403/404 |
| API-RUL-06 | `PUT /v1/rules/{partition}/{group}` | modify auth | YAML body (`ParseFile`), max 4MiB | `{status:"success",partition,group}`; 422 limits; 400 parse |
| API-RUL-07 | `DELETE /v1/rules/{partition}/{group}` | modify auth | — | `{status:"success",partition,group}` |

### 4.8 Doctor Alertmanager v2 compatibility (`API-AM-*`)

Proxied via Doctor query to Sentinel (`/api/v2/*`):

| ID | Method + Path | Notes |
|---|---|---|
| API-AM-01 | `GET /api/v2/status` | Alertmanager status envelope for Grafana data source |
| API-AM-02 | `GET /api/v2/alerts` | Alerts in Alertmanager shape |
| API-AM-03 | `GET /api/v2/alerts/groups` | Grouped alerts |
| API-AM-04 | `GET/POST /api/v2/silences` | List/create silences |
| API-AM-05 | `GET/DELETE /api/v2/silence/{id}` | Get/delete silence |

---

## 5. Agent API (`API-AGT-*`) and Nightwatch direct (`API-NW-*`)

Source: `agent/backend/app/api/*.py`, `agent/backend/app/nightwatch/api.py`,
`agent/backend/app/models/schemas.py`. FastAPI error shape `{detail}` unless noted.
Auth: `require_api_auth` on all `/api/*` routes below unless marked public; admin
routes noted. `/api/auth/*` routes are excluded from auth dependency; health/info
public.

### 5.1 Health, identity, auth, settings

| ID | Method + Path | Auth | Body / params | Success / notes |
|---|---|---|---|---|
| API-AGT-01 | `GET /api/health` | public | — | `{status:"ok", llm:"connected|unknown", version:"0.1.0"}` (never blocks on remote LLM) |
| API-AGT-02 | `GET /api/ready` | public | — | 200 `{status:"ready",llm:"connected"}` or 503 degraded/unreachable |
| API-AGT-03 | `GET /api/agent` | public | — | `{name, system_prompt, model, llm_mode}` |
| API-AGT-04 | `GET /metrics` | public | — | Prometheus metrics text |
| API-AGT-05 | `GET /api/auth/status` | public | — | `AuthStatus`: `configured, authenticated, authenticated_as_user?, source, subject, expires_at, error, device_flow_available, browser_login_available?, token_url, issuer, public_base_url?` |
| API-AGT-06 | `GET /api/auth/login` | public | `?next=<path>` | 302 to IdP authorization URL; 400 OIDC error |
| API-AGT-07 | `GET /api/auth/callback` | public | `?code=&state=&error=&error_description=` | 302 redirect to `next`/`/`; sets `lagent_sso` cookie; errors redirect `/?sso_error=...` |
| API-AGT-08 | `POST /api/auth/device/start` | public | empty | Device flow `{user_code, verification_uri, verification_uri_complete, expires_in, interval}`; 400 error |
| API-AGT-09 | `POST /api/auth/device/poll` | public | `{device_code?}` | `{status:"authorization_pending|slow_down|authorized|expired|denied", interval?, subject?, expires_at?}` |
| API-AGT-10 | `POST /api/auth/logout` | public | empty | `{status:"ok"}` clears cookie |
| API-AGT-11 | `GET /api/settings` | auth | — | Full `AgentSettings` (LLM, Steve harness, workspace, Gemini, OpenCode, OIDC) with secrets masked / `*_set` booleans |
| API-AGT-12 | `PUT /api/settings` | admin or API token | Partial `AgentSettings` JSON | Validated settings; 422 on validation error; returns masked settings. Masks secrets when empty |
| API-AGT-13 | `GET /api/agent/status` | auth | — | Personas, engines, workspace snapshot (`mount/overlay/router/mounted/socket/writable`), flags, public URLs, legacy agents, active |
| API-AGT-14 | `GET /api/agent/models` | auth | — | Models/profiles/local/opencode/hybrid/known_providers |
| API-AGT-15 | `GET /api/agent/steve/harness` | auth | — | `{harness, sim, runtime_telemetry}` |
| API-AGT-16 | `POST /api/agent/steve/harness/reset` | admin | empty | `{ok:true, harness, sim}` reset to seed-v1, preserves SIM history |
| API-AGT-17 | `GET /api/guardian/overview` | auth (proxies Guardian M2M/legacy) | — | Guardian overview passthrough; 502 if unreachable |
| API-AGT-18 | `GET /api/guardian/partitions` | auth | — | Guardian partitions passthrough |
| API-AGT-19 | `GET /api/guardian/partitions/{name}` | auth | — | Guardian partition detail passthrough |
| API-AGT-20 | `GET /api/media/generated/{filename}` | auth | — | File response from `/data/generated`; 400 invalid path/filename; 404 |

### 5.2 Sessions and chat

| ID | Method + Path | Auth | Body / params | Success / notes |
|---|---|---|---|---|
| API-AGT-21 | `GET /api/sessions` | auth | — | `[{id,title,created_at,updated_at,active_persona?}]` |
| API-AGT-22 | `POST /api/sessions` | auth | empty | `{id,title}` new session (default title `New Chat`) |
| API-AGT-23 | `GET /api/sessions/{id}` | auth | — | Session with `messages[]` (`id,role,content,persona?,metadata?,created_at`); 404 |
| API-AGT-24 | `DELETE /api/sessions/{id}` | auth | — | `{ok:true}`; clears drafts/approvals; 404 |
| API-AGT-25 | `PATCH /api/sessions/{id}` | auth | `{title}` | Updated `{id,title}`; 404; empty title validation by service |
| API-AGT-26 | `POST /api/chat` | auth | `ChatRequest`: `{message, session_id?, persona?}` (persona: auto/assistant/otto/steve) | `{session_id, persona, engine, message:{role:"assistant",content}, verdict?, approval_required?}` synchronous turn |
| API-AGT-27 | `WS /ws/chat` | API token `?token=`, Authorization Bearer, or `lagent_sso` cookie | JSON frames (see §5.3) | Bidirectional stream |

**WS `/ws/chat` protocol**

Client → server frames:
- `{type:"ping"}` → `{type:"pong"}`
- `{type:"message", data:"<text>", session_id?:id, persona?:"auto|assistant|otto|steve", agent?:"local|opencode"}` (legacy agent mapping: opencode→steve, local→otto)
- `{type:"approval", id:"<approvalId>", approved:bool, session_id?:id}` → emits `session?`, `token`, `done`
- `{type:"terminal_start", session_id?}` → `session`; requires terminal enabled (else `terminal_error`)
- `{type:"terminal_input", data:"..."}`; `{type:"terminal_resize", cols, rows}`; `{type:"terminal_signal", signal:"SIGINT"}`; `{type:"terminal_history", command}`
- `{type:"exec", data:"<command>", session_id?}` → session + streamed command messages; errors as `error`
- Unknown types ignored; invalid JSON → `{type:"error",data:"Invalid JSON"}`; empty message → `{type:"error",data:"Empty message"}`

Server → client frames:
- `{type:"session", session_id}` created/confirmed session
- `{type:"persona", data:"otto|assistant|steve", name, role, avatar, accent, engine, engine_label, reason, session_id}`
- `{type:"token", data:"<chunk>", session_id}`
- `{type:"verdict", verdict:{...}}`, `{type:"approval_required", ...}` (emitted by agent flow)
- `{type:"turn_stats", stats:{...}, session_id}`
- `{type:"done", session_id}`
- `{type:"error", data:"...", session_id?}`; `{type:"terminal_error", data:"..."}`; terminal output frames from terminal manager

### 5.3 Nightwatch via Agent proxy (`API-AGT-*` / Nightwatch direct `API-NW-*`)

Agent proxy adds partition scope `X-Nightwatch-Partition-Access` derived from OIDC
user/Doctor `/v1/ui/config` accessible partitions. If `NIGHTWATCH_URL` unset,
returns `{available:false,...}` stub with 200 (except `/chat` which returns 503).
Direct Nightwatch routes require `X-Nightwatch-Token` (if configured) and accept
`X-Nightwatch-Partition-Access` header (`*` unrestricted; `__none__` empty scope;
comma list partitions).

| ID | Method + Path (Agent proxy) | Direct Nightwatch path | Params / body | Success / notes |
|---|---|---|---|---|
| API-AGT-28 | `GET /api/nightwatch/overview` | `GET /v1/overview` | — | `{available,mode,enabled,assignments,open_incidents,investigating,handed_off,escalated,resolved,last_poll_at,last_error}` |
| API-AGT-29 | `GET /api/nightwatch/brief` | `GET /v1/brief` | `?since=<ISO>&user=` | `{available,generated_at,since,counts{incidents,resolved,handed_off,escalated,failed,recommendations},partitions[],incidents[],notable_events[]}`; 400 invalid since |
| API-AGT-30 | `GET /api/nightwatch/assignments` | `GET /v1/assignments` | — | `{available,assignments[]}` |
| API-AGT-31 | `GET /api/nightwatch/incidents` | `GET /v1/incidents` | `?status=&partition=&limit=1..200 (default 50)` | `{available?,incidents[]}` scoped |
| API-AGT-32 | `GET /api/nightwatch/incidents/{id}` | `GET /v1/incidents/{id}` | — | Incident detail; 404 |
| API-AGT-33 | `POST /api/nightwatch/incidents/{id}/reinvestigate` | `POST /v1/incidents/{id}/reinvestigate` | — | Updated detail; 404; 503 investigator not initialized |
| API-AGT-34 | `GET /api/nightwatch/activity` | `GET /v1/activity` | `?since=&partition=&limit=1..500` | `{activity[]}` |
| API-AGT-35 | `POST /api/nightwatch/incidents/{id}/chat` | (agent-local, uses direct GET incident) | — | `{session_id,title,prompt}` creates Chat session; 404 incident; 503 not configured |
| API-AGT-36 | — | `POST /v1/investigations` | body `{incident:{partition,...}, alerts:[...], deadlineSeconds?}` + partition header | Investigate on demand; 400/403/503/504 |
| API-AGT-37 | — | `POST /v1/incidents/{id}/improvements/{improvementId}/session` | `{session_id}` | Marks improvement handoff; 400 missing session_id; 404 |
| API-AGT-38 | `POST /api/agent/proposal` | — | `{incident_id, incident_title?, partition?, severity?, summary?, alertname?, labels?, improvement:{id?,title,category?,rationale?,proposed_change,target?,confidence?}}` | `{session_id,status:"started"}`; 400 missing title/proposed_change or >8000 chars; spawns background Steve turn and marks handoff |
| API-AGT-39 | — | Nightwatch health `GET /healthz`, `/ready`, `/v1/health` | — | `{status,mode,enabled,started_at,last_poll_at,last_error,iterations,store_ready}` |

### 5.4 Skills (`API-AGT-40..`)

Source: `agent/backend/app/api/skills.py`.

| ID | Method + Path | Auth | Params / body | Success / notes |
|---|---|---|---|---|
| API-AGT-40 | `GET /api/skills` | auth | — | `{skills:[{name,description,mode,llm_profile,model,temperature,max_rounds,tools,mutating,allow_spawn,source_dir,readonly}]}` |
| API-AGT-41 | `GET /api/skills/catalog/tools` | auth | — | `{categories:{<cat>:[{name,description,mutating}]}}` |
| API-AGT-42 | `GET /api/skills/{name}` | auth | — | Full skill incl. `body`, `raw`, `readonly`; 404 |
| API-AGT-43 | `POST /api/skills/validate` | auth | `{content:"<SKILL.md>"}` | `{valid,errors[],warnings[],parsed?}` |
| API-AGT-44 | `POST /api/skills/generate` | auth | `{goal, mode?, llm_profile?, model?, include_tools?[]}` | `{content, validation:{valid,errors,warnings}}`; 422 goal required |
| API-AGT-45 | `PUT /api/skills/{name}` | admin | `{content:"<SKILL.md>"}` | `{name,raw,readonly,...metadata}`; 403 readonly; 422 invalid |
| API-AGT-46 | `DELETE /api/skills/{name}` | admin | — | `{deleted:true,name}`; 403 readonly; 404 |
| API-AGT-47 | `POST /api/skills/{name}/test` | auth | `{prompt, llm_profile?, model?, max_rounds?}` | `{agent_id,profile?,model?,summary?,allowed_tools?,errors?,error?}`; 404/422 |
| API-AGT-48 | `POST /api/agent/skills/reload` | admin | empty | Reload skills from disk |

---

## 6. MonoFS Router API (`API-MFS-*`)

Source: `monofs/internal/router/ui.go` `apiRoutes()` table + handler files
(`whitelist.go`, `access_policy.go`, `authz_ui.go`, `mergerequest_api.go`,
`pipeline_ui_handler.go`, `workspace_sync_ui.go`, `autorefresh_ui.go`,
`bazel_ui.go`, `guardian_partitions.go`, `mergerequest_api.go`). Mounted at `/`
and under `/monofs/` prefix (path stripped). JSON responses; errors
`{success:false,message}` or `{error}`. Admin-only when OIDC enabled: `/api/ingest`,
`/api/ingest/file`, `/api/repositories/refresh`, `/api/workers/auto-refresh`,
`/api/rebalance`, `/api/confirm-fetcher-key`, `/api/whitelist`,
`/api/whitelist/toggle`, `/api/pprof/collect`, `/api/search/rebuild`,
`/api/guardian/inject`, `/api/access/enforce/toggle`, `/api/fs/ls` (with access
policy grants for ingest).

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-MFS-01 | `GET /health` | public | — | `{status:"healthy",service:"monofs-router"}` |
| API-MFS-02 | `GET /api/auth/me` | auth identity | — | `{authenticated,subject,email,groups,client_id,display}` |
| API-MFS-03 | `GET /api/status` | auth | — | `StatusData` cluster/router status (2s cache); 503 if internal UI request fails |
| API-MFS-05 | `GET/POST /api/ingest` | whitelist + admin/policy grant | form: `source`, `ref`, `source_id?`, `ingestion_type=git|file`, `fetch_type`, `replicate_data=true`, `client_id` (or `X-Client-ID`) | Git/file ingest queued; 400 missing source/disabled local/guardian-not-allowed; 403 whitelist denied |
| API-MFS-06 | `POST /api/ingest/file` | whitelist + admin/policy grant + local ingest enabled | multipart form: files + `source_id`, `ref`, `client_id` | Folder/file upload ingest; 400 parse/no files; 403 whitelist |
| API-MFS-07 | `GET /api/workspace-sync/jobs` | auth visibility | — | List jobs (limit 100) filtered by repo access |
| API-MFS-08 | `GET /api/workspace-sync/jobs/{id}` | auth visibility | — | Job detail; 404 hidden/not found |
| API-MFS-09 | `POST /api/workspace-sync/jobs/{id}/cancel` | auth | — | Cancelled job; 500 error |
| API-MFS-10 | `GET /api/repositories` | auth visibility | — | `RepositoriesData` merged peers, cached 3s; `X-MonoFS-Peer-Merge:1` internal |
| API-MFS-11 | `POST /api/repositories/refresh` | admin | query/form? | Refresh repositories |
| API-MFS-12 | `GET/POST /api/workers/auto-refresh` | GET auth, POST admin | worker auto-refresh status/control | GET view / POST control |
| API-MFS-13 | `GET /api/routers` | auth | — | Routers data, nodes, metrics, statuses |
| API-MFS-14 | `POST /api/rebalance` | admin | form: `storage_id` | Rebalance result; 400 storage_id required |
| API-MFS-15 | `GET /api/clients` | auth | — | FUSE clients list/ops |
| API-MFS-16 | `GET /api/local-clients`, `GET /api/guardian/clients`, `GET /api/guardian/local-clients` | auth | — | Local/guardian client inventories |
| API-MFS-17 | `GET /api/fetchers` | auth | — | Fetcher cluster stats |
| API-MFS-18 | `GET /api/fetchers/storage-objects` | auth | — | `{fetchers[],total_objects,healthy,generated_at}` |
| API-MFS-19 | `GET /api/fetchers/observability` | auth | — | Per-fetcher observability + replication stats |
| API-MFS-20 | `GET /api/fetcher-key-status` | auth | — | Key status |
| API-MFS-21 | `POST /api/confirm-fetcher-key` | admin | empty | Confirms key; returns result |
| API-MFS-22 | `GET /api/logengine`, `GET /api/span-engine` | auth | — | Log/span engine status data |
| API-MFS-23 | `GET /api/fs/ls` | admin/access | `?path=/dir` | `{path,entries[{name,isDir}],error?}`; non-admin 403; missing dir returns 200 with `error` field |
| API-MFS-24 | `GET /api/access/policy` | serve token (`Authorization: Bearer` or `X-Monofs-Access-Token`) if configured | — | Policy JSON + `ETag`, `X-Policy-Version`, `304` on `If-None-Match`; 404 disabled; 401 token mismatch |
| API-MFS-25 | `GET/POST/DELETE /api/whitelist` | admin | GET none; POST/DELETE JSON `{client_id,label?}` | `{enabled,clients[]}` / `{success,message}`; DELETE 404 not found; 400 missing id |
| API-MFS-26 | `POST /api/whitelist/toggle` | admin | `{enabled:bool}` | `{success,message,enabled?}` |
| API-MFS-27 | `GET /api/access/enforce` | admin | — | `{configured,enforce}` (method GET) |
| API-MFS-28 | `POST /api/access/enforce/toggle` | admin | `{enforce:bool}` | `{success,message}` |
| API-MFS-29 | `GET /api/merge-requests` | auth | `?partition=&status=` | `{proposals:[]}` (501 if ownership gate not configured) |
| API-MFS-30 | `POST /api/merge-requests` | auth identity | `{partition|workspace, paths[], title, description}` | 201 Proposal; 400/401 |
| API-MFS-31 | `GET /api/merge-requests/{id}` | auth | — | Proposal; 404 |
| API-MFS-32 | `POST /api/merge-requests/{id}/{approve|merge|reject}` | auth identity | — | Updated proposal; 400/401/404 |
| API-MFS-33 | `GET /api/predictor` | auth | — | Prefetch predictor stats |
| API-MFS-34 | `POST /api/pprof/collect` | admin | body/query per handler | Collect profile result |
| API-MFS-35 | `GET /api/bazel/status` | auth | — | Bazel adoption/repo migration status |
| API-MFS-36 | `POST /api/search` | auth (+ access filter forwarded) | `{query, storage_id?, case_sensitive?, regex?, max_results? (default 100), file_patterns?[]}` | Search results proto/JSON; 405 wrong method; 503 search not configured; 500 search failure |
| API-MFS-37 | `GET /api/search/indexes` | auth | — | Search indexes; 503/500 with error |
| API-MFS-38 | `POST /api/search/rebuild` | admin | `{storage_id?, all?, force?}` | Rebuild result; timeout 60s (all 120s); 405/503 |
| API-MFS-39 | `GET /api/search/stats` | auth | — | Search stats |
| API-MFS-40 | `POST /api/file/content` | auth + repo read access | `{storage_id, file_path}` | File content; 400 missing fields; 403 access denied; 404 repo/file; 503 node unavailable |
| API-MFS-41 | `GET /api/guardian/partitions` | auth | — | Guardian partitions list |
| API-MFS-42 | `GET /api/guardian/partitions/{name}` | auth/visibility | — | Partition detail |
| API-MFS-43 | `POST /api/guardian/inject` | admin | injection request (source, ref, partition name, token) | Inject guardian partition; validation errors |
| API-MFS-44 | `GET /api/registry/stats` | auth | — | Container registry stats |
| API-MFS-45 | `GET /api/registry/repos` | auth | `?q=&offset=&limit=` | Registry repos list |
| API-MFS-46 | `GET /api/registry/repos/{repo}` | auth | — | Repo detail/tags |
| API-MFS-47 | `GET /api/dependencies` | auth | — | Dependency distribution data |
| API-MFS-48 | `GET /api/pipelines` and subroutes `/api/pipelines/{name}`, `/{name}/run`, `/{name}/runs`, `/runs/{runId}`, `/runs/{runId}/cancel`, `/stats`, `/workers`, `/help` | auth; run/delete likely admin | GET list/stats/workers/help; POST `/api/pipelines/{name}/run` trigger; POST `/api/pipelines/runs/{id}/cancel`; DELETE `/api/pipelines/{name}` unregister | JSON; not-found/method errors; `{pipelines:[]}` if orchestrator nil |
| API-MFS-49 | `POST /api/webhooks/github`, `POST /api/webhooks/gitlab` | webhook auth/signature | provider payload | Trigger pipeline events |
| API-MFS-50 | `GET /metrics` | public/internal? | — | Prometheus metrics |
| API-MFS-51 | `GET /debug/pprof/*` | internal | standard pprof | Profiling endpoints |

---

## 7. Kestrel API (`API-KES-*`)

Source: `kestrel/internal/api/server.go`, `handlers.go`, `domain/domain.go`,
`responses.go`. Base `/api/v1`; auth by `X-Kestrel-Principal` in dev, Bearer token
in token mode, OIDC cookie/Bearer in oidc mode. Errors
`{"error":{"code","message"}}`; 401 causes UI redirect to `/auth/login`;
`GET /api/v1/me` returns `{principal,authMode}`.

| ID | Method + Path | Auth / role | Params / body | Success / notes |
|---|---|---|---|---|
| API-KES-01 | `GET /healthz` | public | — | 200 |
| API-KES-02 | `GET /auth/login`, `/auth/callback`, `/auth/logout` | public | OIDC flow | Browser session cookie |
| API-KES-03 | `GET /api/v1/me` | auth | — | `{principal, authMode:"dev|token|oidc"}` |
| API-KES-04 | `GET /api/v1/meta` | auth | — | `{name,version,commit,builtAt,authMode,publicURL,capabilities[]}` |
| API-KES-05 | `GET /api/v1/projects` | auth (project visibility filtered) | — | `[Project]` visible to principal/admin |
| API-KES-06 | `POST /api/v1/projects` | auth | `CreateProjectInput`: `{key,name,description?}` (key lowercase 2–16 chars) | 201 Project; 400 validation; 409 conflict |
| API-KES-07 | `GET /api/v1/projects/{key}` | project read (member/admin) | — | Project; 403/404 |
| API-KES-08 | `GET /api/v1/projects/{key}/members` | project read | — | `[ProjectMember]` |
| API-KES-09 | `POST /api/v1/projects/{key}/members` | project owner/admin | `AddProjectMemberInput`: `{principal,role:"owner|maintainer|viewer"}` | 201 member; 403 |
| API-KES-10 | `DELETE /api/v1/projects/{key}/members/{principal}` | project owner/admin | — | 204; 403 |
| API-KES-11 | `GET /api/v1/projects/{key}/issues` | project read | `?state=open,...&assignee=&limit=1..500` (default 100) | `[WorkItem]`; 400 invalid state |
| API-KES-12 | `POST /api/v1/projects/{key}/issues` | project write (maintainer+) | `CreateWorkItemInput`: `{title, body?, priority?, assignee?, labels?, issueType?}` | 201 WorkItem; 400 validation; 403 |
| API-KES-13 | `GET /api/v1/projects/{key}/reviews` | project read | `?state=&assignee=&limit=&reviewKind=code|deploy|incident|design` | `[WorkItem]`; 400 invalid reviewKind |
| API-KES-14 | `POST /api/v1/projects/{key}/reviews` | project write | `CreateWorkItemInput` plus `reviewKind`, `subjectRef`, `risk?` | 201 WorkItem; 400/403 |
| API-KES-15 | `GET /api/v1/issues/{id}` | project read (kind issue) | — | `Detail {item,comments,links,events}`; 404 wrong kind/not found; 403 |
| API-KES-16 | `PATCH /api/v1/issues/{id}` | project write | Partial `UpdateWorkItemInput`: `{title?,body?,state?,priority?,assignee?,labels?,issueType?}` | Updated WorkItem; 400/403/404 |
| API-KES-17 | `GET/POST /api/v1/issues/{id}/comments` | read/write | POST `{body, anchor?}` | GET `[Comment]`; POST 201 Comment |
| API-KES-18 | `GET/POST /api/v1/issues/{id}/links` | read/write | POST `{kind:"monofs|guardian|deploy|trace|incident|repo|doc|url", ref, label?}` | GET `[Link]`; POST 201 Link |
| API-KES-19 | `GET /api/v1/issues/{id}/events` | read | — | `[Event]`; 404 wrong kind |
| API-KES-20 | `GET /api/v1/reviews/{id}` | project read | — | Detail; 404/403 |
| API-KES-21 | `PATCH /api/v1/reviews/{id}` | project write | Partial update (`state,priority,assignee,labels,title,body`) | Updated WorkItem |
| API-KES-22 | `POST /api/v1/reviews/{id}/decision` | project write | `{decision:"approve|reject|request_changes", comment}` | Updated WorkItem; 400 invalid decision; 409? |
| API-KES-23 | `GET/POST /api/v1/reviews/{id}/comments` | read/write | POST `{body, anchor?}` | `[Comment]` / 201 Comment |
| API-KES-24 | `GET/POST /api/v1/reviews/{id}/links` | read/write | POST `{kind,ref,label?}` | `[Link]` / 201 Link |
| API-KES-25 | `GET /api/v1/reviews/{id}/events` | read | — | `[Event]` |
| API-KES-26 | `GET /api/v1/reviews/{id}/checks` | read | — | `[Check]` |
| API-KES-27 | `POST /api/v1/reviews/{id}/checks` | write | `UpsertCheckInput`: `{name,status:"pending|passing|failing|neutral",detail?}` | 200 Check |
| API-KES-28 | `GET /api/v1/reviews/{id}/votes` | read | — | `[Vote]` |
| API-KES-29 | `GET /api/v1/inbox` | auth | — | `{principal,assigned[],reviewQueue[],failingChecks[],recentActivity[]}` filtered by project access |
| API-KES-30 | `GET /api/v1/events` | auth | `?limit=1..500 (default 50)` | `[Event]` recent visible events |
| API-KES-31 | `GET /api/v1/oncall` | auth | — | `{configured:false}` or `{configured:true,assignee,source}`; 502 upstream error with `{configured:true,assignee:"",error}` |
| API-KES-32 | `POST /api/v1/oncall/sync` | auth | — | `{assignee,source,considered,updated,updatedRefs?}`; 400 not configured; 502 upstream |

---

## 8. LB Edge API (`API-LBE-*`)

Source: `lb/pkg/registry/server.go`, `api.go`, `lb/internal/auth/auth.go`.

| ID | Method + Path | Auth / scope | Params / body | Success / notes |
|---|---|---|---|---|
| API-LBE-01 | `GET /healthz` | public | — | 200 `ok` (plain text) |
| API-LBE-02 | `GET /ready`, `GET /metrics` | public/exempt | — | registry/telemetry handlers (per server wiring) |
| API-LBE-03 | `GET /services` | public in registry mux (auth wrapper exempts only `/`, `/ui`, `/fonts`, health; verify deployment) | — | `state.Snapshot()` services list |
| API-LBE-04 | `GET /api/me` | auth | — | `{authenticated,principal,email,groups,auth}` or `{authenticated:false}` |
| API-LBE-05 | `GET /api/overview` | auth | — | Overview KPIs, routes, upstreams, connections, stats |
| API-LBE-06 | `GET /api/routes` | auth | — | `{routes:[...]}` |
| API-LBE-07 | `GET /api/routes/{port}` | auth | port int | Route detail; 400 bad port; 404 route not found |
| API-LBE-08 | `POST /api/routes/{port}/{action}` | control group/service identity (mutation) | `action=drain|restore`; body optional `{reason?, ttl?}` (`ttl:"0"|"never"` indefinite; default 24h) | 200 `{status:"ok",route,action,persisted,store,actor,expires_at}`; 503 data plane not attached; 404 unknown action/route; 403 control denied |
| API-LBE-09 | `POST /api/routes/{port}/backends/{ip}/{backendPort}/{action}` | control group/service | `action=drain|restore`; body `{reason?,ttl?}` | 200 with `backend:"ip:port"`; 400 port errors; 404; 503 |
| API-LBE-10 | `GET /api/drains` | auth (control path? auth allows read) | — | `{drains:[DrainRecord],persisted}`; 503 drain store error |
| API-LBE-11 | `DELETE /api/drains/{id}` | control group/service | — | `{status:"ok",deleted:id}` and restores route/backend traffic; 404; 503 |
| API-LBE-12 | `GET/POST /auth/login`, `GET /auth/callback`, `GET/POST /auth/logout` | public | OIDC web flow | sets `lb_session` cookie; `/auth/*` redirects to `/` if OIDC not configured |
| API-LBE-13 | `GET /auth/login` when token-only | public | — | service-token mode login page/redirect behavior |
| API-LBE-14 | Catch-all `/api/*` | auth | — | 404 JSON `{"error":"not found"}` |

---

## 9. Atlas API (`API-ATL-*`) and Atlas Gateway (`API-ATLGW-*`)

### 9.1 Atlas control-plane HTTP (`atlasd` `/v1/*`)

Auth: Bearer token/OIDC; scopes `atlas.read` (GET/read), `atlas.operate`
(drain/restore/freeze/unfreeze/workload put/delete/keys), `atlas.admin`
(pool/poolset/rate/commitment PUT/DELETE, global freeze/unfreeze). Optional
`If-Match` header or `?versionId=` for CAS on PUT/DELETE. Responses include
`X-Atlas-VersionId` on GET single resources; errors `{"error":"..."}` with
400/401/403/404/409/500. Doctor `/v1/atlas/*` proxies these routes (`API-DOC-59`).

| ID | Method + Path | Params / body | Success / notes |
|---|---|---|---|
| API-ATL-01 | `GET /healthz` | — | `{status:"ok",service:"atlasd",version}` |
| API-ATL-02 | `GET /readyz` | — | 200/503 store check |
| API-ATL-03 | `GET /v1/pools` | — | `[CapacityPool]` (visibility filtered) |
| API-ATL-04 | `GET /v1/pools/{name}` | — | CapacityPool + `X-Atlas-VersionId`; 404 |
| API-ATL-05 | `PUT /v1/pools/{name}` | YAML/JSON CapacityPool; metadata.name must match path | 200 CapacityPool; 400/409 CAS |
| API-ATL-06 | `DELETE /v1/pools/{name}` | optional version | Deleted; CAS conflict 409 |
| API-ATL-07 | `POST /v1/pools/{name}/drain` | `{reason, ttl?}` (reason required; ttl Go duration) | 200 DrainRecord; 400 invalid/missing |
| API-ATL-08 | `POST /v1/pools/{name}/restore` | — | `{pool,drained:false}` |
| API-ATL-09 | `GET/PUT/DELETE /v1/poolsets[/{name}]` | CapacityPoolSet YAML/JSON | list/get/put/CAS delete; PUT admin |
| API-ATL-10 | `GET/PUT/DELETE /v1/rates[/{pool}]` | PoolRate YAML/JSON (`spec.pool` required unless path) | list/get/put/delete; admin |
| API-ATL-11 | `GET/PUT/DELETE /v1/commitments[/{name}]` | Commitment YAML/JSON | list/get/put/delete; admin |
| API-ATL-12 | `GET /v1/workloads` | — | `[WorkloadCapacity]` visible |
| API-ATL-13 | `GET/PUT/DELETE /v1/workloads/{tenant}/{partition}/{service}` | WorkloadCapacity YAML/JSON; identity must match path | read/operate scoped; CAS delete |
| API-ATL-14 | `GET /v1/plans/{tenant}/{partition}/{service}` | — | PlacementPlan |
| API-ATL-15 | `GET /v1/decisions/{tenant}/{partition}/{service}` | `?epoch=<positive int>` | DecisionTrace; 400 invalid epoch |
| API-ATL-16 | `POST /v1/simulate` | `{tenant,partition,service,failPools?[],replicas?,freeze?}` | Simulated PlacementPlan; 400 required fields |
| API-ATL-17 | `POST /v1/freeze` | `{reason, partition?| partitions?[]}` | FreezeState; reason required; global needs admin; partition needs operate scope |
| API-ATL-18 | `POST /v1/unfreeze` | `{partition?}` | `{frozen:false}` or FreezeState; global needs admin |
| API-ATL-19 | `GET /v1/keys` | — | `[VirtualKey]` visible to principal |
| API-ATL-20 | `POST /v1/keys` | VirtualKey JSON + optional `rawKey` (hashed/returned once) | 201 VirtualKey; 400 validate; 403 scope |
| API-ATL-21 | `GET/DELETE /v1/keys/{tenant}/{keyId}` or `/v1/keys/{keyId}` | — | Get key (read scope) or revoke (operate); 404/403; CAS delete |
| API-ATL-22 | `POST/GET /v1/atlas/events` (Doctor local timeline; Atlas emits POST to Doctor, UI/list GET with `?workloadKey=&trigger=`) | event JSON / query filters | Recorded decision timeline; 405/400 on bad method/body |
| API-ATL-23 | gRPC `AtlasControl` (`ReportSupply` bidirectional stream, `ReportGatewayUsage` stream, `AckPlan`) | proto in `atlas/pkg/proto/atlas/v1/control.proto` | Placement plans / APIPoolPlan / acks |

### 9.2 Atlas Gateway (`API-ATLGW-*`)

Source: `atlas/internal/gateway/proxy.go`.

| ID | Method + Path | Auth | Notes |
|---|---|---|---|
| API-ATLGW-01 | `GET /healthz`, `GET /readyz` | public | 200 `{status:"ok",service:"atlas-gateway"}` |
| API-ATLGW-02 | Any `/<path>` (model API proxy, catch-all) | `Authorization: Bearer <virtual-key>` | Resolves key; reads body (max 32MiB); model extracted from body; enforces model allowlist, poolSets, RPM/TPM/concurrency/budget limits; picks compatible pool; streams SSE responses; records usage; failover/cooldown; error envelope codes `missing_api_key`, `invalid_api_key`, `model_not_allowed`, `rate_limit_exceeded`, `budget_exceeded`, `concurrency_limit_exceeded`, `no_capacity_pool`, `upstream_unavailable` |

---

## 10. Hub API (`API-HUB-*`)

| ID | Method + Path | Auth | Body / params | Success / notes |
|---|---|---|---|---|
| API-HUB-01 | `POST /api/contact` | public; same-origin Pages Function forwards to private `stratasre-contact` worker via `CONTACT` service binding | JSON or form-derived payload: `{name, email, subject, message, website (honeypot), elapsedMs}`; body ≤20,000 bytes | 200 `{ok:true,id}`; 400 `{ok:false,error}` for `name_required|email_invalid|subject_required|message_too_short|rejected` (spam/too_fast); 405 method_not_allowed; 413 too_large; 502 send_failed; 503 email_not_configured; 429 upstream if email rate limit. Note `elapsedMs` must be ≥1500; hidden `website` must be empty |
| API-HUB-02 | `GET /` and static site routes | public | — | Static HTML/JS/CSS; no API |
| API-HUB-03 | `POST https://stratasre-contact.internal/send` (worker internal endpoint) | service binding only | Same payload + `x-contact-ip/country/city/ua` headers | Worker validates limits (name 100/email 254/subject 200/message 5000), sends email via `EMAIL`; returns `{ok:true,id}` or `{ok:false,error}` |

---

## 11. Alert/API lifecycle journeys (API-backed, verify in UI)

Use these as contract/seed helpers for the UI journeys in
`UI_ELEMENTS_CATALOG.md §5` (`JRN-ALERT-*`). Replace `{base}` with app base URL
and include session cookies/Bearer token as required by the test harness.

### JRN-API-ALERT-01 — Create/fire alert rule and verify UI

1. Ensure auth session for Doctor (`ctx.open("doctor","/")` or Bearer token).
2. `POST /v1/alerts/rules/preview?tenant=default&partition=<p>` with
   `{"expr":"vector(1) > 0"}` (or Guided `spec`). Assert 200 and
   `wouldFire === true` (or expected `instances`) — this proves PromQL evaluates
   before saving.
3. `PUT /v1/alerts/rules/default/<p>/e2e-alerts` with rule file YAML/JSON:
   alert `E2EAlwaysFiring`, expr `vector(1) > 0`, severity critical/labels/notify.
   Assert 200 `{status:"success"}`.
4. `POST /v1/alerts/rules/test?tenant=default&partition=<p>&group=e2e-alerts` —
   expect `{results:[...]}` with firing/ok evaluation.
5. Poll `GET /v1/alerts?tenant=default&partition=<p>` (status/severity/source
   filters optional) until an alert with label `alertname=E2EAlwaysFiring`
   appears with `status:"firing"` (rule evaluation interval / Sentinel poll).
6. Verify UI `/#/alerts` shows row (severity/state/ack flags), detail timeline and
   metadata; verify `/#/alerts/inventory` shows defined rule and counters.
7. Teardown: `DELETE /v1/alerts/rules/default/<p>/e2e-alerts`; assert 200 and
   eventually alert resolved/absent.

### JRN-API-ALERT-02 — Alert triage actions (Ack / Silence / Resolve)

1. Given firing alert fingerprint from `GET /v1/alerts`.
2. `POST /v1/alerts/{fingerprint}/ack?tenant=&partition=` → 200 Alert `acked:true`
   (UI `ack` chip + Ack→Unack). `DELETE .../ack` → unacked.
3. `POST /v1/alerts/silences` body
   `{"scope":"instance","matchers":[{"name":"alertname","operator":"=","value":"E2EAlwaysFiring"}],"endsAt":"<future>","comment":"e2e"}`
   → 201; UI Silences tab shows row; alert decorated `silenced`.
4. `DELETE /v1/alerts/silences/{tenant}/{partition}/{id}` → `{status:"success"}`;
   alert chip clears; UI row removed.
5. Negative: partition-scope silence without `alerts.silence.partition` → 403.

### JRN-API-ALERT-03 — Subspace broadcast and resolve

1. `POST /v1/alerts/subspace/preview` with audience body → 200 preview.
2. `POST /v1/alerts/subspace?tenant=default` with
   `{"severity":"warning","labels":{"alertname":"E2EBroadcast"},"annotations":{"summary":"..."},"audience":{"type":"all"},"dedupeKey":"e2e-broadcast-<ts>","expiresAt":"..."}`
   → 202 `{status:"accepted",alert}`.
3. `GET /v1/alerts?scope=subspace&tenant=default` includes it; UI Subspace tab
   renders row.
4. `POST /v1/alerts/subspace/{dedupeKey}/resolve?tenant=default` → 200 Alert;
   UI state resolved.
5. Negative: non-admin caller → 403.

### JRN-API-ALERT-04 — Destination/routing config

1. `GET /v1/alerts/receivers?tenant=&partition=` → baseline config.
2. `PUT /v1/alerts/receivers?tenant=&partition=` with `PartitionRouting`
   (add destination `e2e-webhook` type `webhook`, urlEnv/secretEnv, routes/alertRoutes,
   defaultReceiver/partitionReceiver) → 200 `{status:"success"}`.
3. `GET /v1/alerts/receivers` returns saved config; UI Routing tab shows card/tags.
4. Invalid body → 400; missing capability → 404 (capability gate hides).

### JRN-API-ALERT-05 — Sources/policies and delivery

1. `GET/PUT /v1/alerts/sources/aws/policy`, `/gcp/policy`,
   `/guardian/policy` with matching bodies; verify GET round-trip.
2. `GET /v1/alerts/delivery?tenant=&partition=` → rows with status/attempts/error
   (seed a failing receiver to assert failed status/error in UI Delivery tab).

### JRN-API-ALERT-06 — Incident lifecycle from alert set

1. `POST /v1/alert-sets?tenant=&partition=` with matchers (e.g. severity=critical)
   → set; `POST /v1/alert-sets/preview` → matchedAlerts/groups.
2. Fire matching alert (JRN-API-ALERT-01) and poll `GET /v1/incidents?tenant=&partition=`
   until incident created for set.
3. `POST /v1/incidents/{id}/ack` → acknowledged; `/mitigate` with note/override
   (409 if alerts firing and override false); `/resolve` `{resolution}` (409 from
   open state without mitigation); `/reopen`; `/notes` `{message}`.
4. `GET/PUT /v1/incidents/{id}/postmortem`, `/postmortem/analyze`,
   `/postmortem/publish`; verify UI detail tabs/timeline/postmortem.
5. `GET/PUT /v1/incident-policy` round-trip; `GET /v1/postmortem-engines`.

### JRN-API-ALERT-07 — SLO and on-call

1. `POST /v1/slos?tenant=&partition=` → 201; `GET /v1/slos`, `GET /v1/slos/{id}`,
   `GET /v1/slos/{id}/series?from=&to=&step=`, `GET /v1/slos/suggestions`,
   `POST /v1/slos/suggestions/dismiss {"key":...}`, `DELETE /v1/slos/{id}`.
2. On-call: `GET /v1/oncall/resolve`, `GET /v1/oncall/schedules`,
   `PUT /v1/oncall/schedules/{id}`, `GET/POST/DELETE /v1/oncall/overrides`,
   `GET/PUT/DELETE /v1/oncall/escalations`, `POST /v1/oncall/import` (dryRun).

### JRN-API-ALERT-08 — Guardian/Forge/Agent alert surfaces

- Guardian: `POST /api/partitions/{name}/reconcile` → 200 then poll
  `GET /api/overview`, `GET /api/partitions/{name}` (health/badges), `GET /api/rollouts`,
  `GET /api/flags?partition=`; verify UI badges/diagnostics/toasts.
- Forge: `POST /api/alert/suggest {"partition":"<p>"}` → `yaml`; `POST /api/alert/write`
  → `path` (or 409 if exists without `overwrite:true`); verify UI Alerts preview/toast.
- Agent: `GET /api/nightwatch/overview|brief|assignments|incidents` then
  `POST /api/nightwatch/incidents/{id}/reinvestigate|chat`; direct
  `POST /v1/investigations`; `POST /api/agent/proposal`; verify UI Nightwatch/chat.
- Kestrel receiver creates issues via Sentinel outbox: verify `GET /api/v1/projects/{key}/issues`
  and UI Inbox/Track rows after routing alert to Kestrel destination.
- LB Edge: `POST /api/routes/{port}/drain` with `{reason,ttl}` → 200; `GET /api/drains`;
  `DELETE /api/drains/{id}` → traffic restored; verify UI modal/flash/table.
- MonoFS: `GET /api/status`, `/api/repositories`, `/api/routers`, `/api/fetchers`,
  `/api/search/stats`; write actions `POST /api/rebalance`, `POST /api/whitelist`,
  `POST /api/repositories/refresh`, `POST /api/search/rebuild` → toast/state.
- Atlas: `POST /v1/freeze`/`unfreeze`, `POST /v1/pools/{pool}/drain|restore`,
  `POST /v1/keys`, `DELETE /v1/keys/{tenant}/{id}`, `POST /v1/simulate`; verify Doctor Atlas page.
- Hub: submit contact payload after ≥1500ms with empty honeypot → expect success or
  graceful `ensure` error; verify `#contactStatus` text.

---

## 12. Cross-product API contract & negative test matrix

| ID | Contract / scenario | Calls | Assertions |
|---|---|---|---|
| JRN-API-NAV-01 | Anonymous access rejected | Guardian `/api/overview`, Doctor `/api/v1/query`, MonoFS `/api/repositories`, Kestrel `/api/v1/me`, LB `/api/overview`, Atlas `/v1/pools`, Agent `/api/settings` | 401/403/302 (no data leak); UI redirects to SSO |
| JRN-API-NAV-02 | Health/readiness smoke | §1.4 endpoints | Expected 200/503 readiness semantics |
| JRN-API-NAV-03 | Auth identity contract | `/api/me` (Guardian, MonoFS, LB), `/api/v1/me` (Kestrel), `/v1/ui/user` (Doctor), `/api/auth/status` (Agent) | `authenticated:true` / principal matches logged-in user; authMode correct |
| JRN-API-NAV-04 | Guardian partition CRUD/validation | `GET /api/partitions`, `PUT /api/partitions/{p}/bundle`, `POST /api/partitions/{p}/validate`, `POST /api/partitions/{p}/reconcile`, `PUT /api/repos/{r}/bindings`, `POST /api/repos/{r}/ingest` | 200 + subsequent GET reflects state; 400 invalid; 404 invisible; 403 role-denied |
| JRN-API-NAV-05 | Guardian Forge authoring round-trip | `GET /api/partition?name=`, `POST /api/partition`, `POST /api/intent`, `POST /api/asset`, `POST /api/asset/connect`, `POST /api/probe`, `POST /api/secret`, `POST /api/quota`, `POST /api/access`, `POST /api/values`, `POST /api/validate`, `POST /api/submit` (dryRun then confirm) | Each returns path/result; validation error 400; token missing 401; Origin rejected 403 |
| JRN-API-NAV-06 | Doctor telemetry queries | `/api/v1/query`, `/api/v1/query_range`, `/v1/logs/search`, `/v1/traces/recent`, `/v1/sql/query`, `/v1/services/discover`, `/v1/metrics/range` | 200 shapes; invalid query 400/422; missing auth 403; access-denied partition 403/404; cache headers present |
| JRN-API-NAV-07 | Doctor dashboards CRUD/import/export | `GET/POST /v1/dashboards`, `GET/PUT/DELETE /v1/dashboards/{tenant}/{id}`, `/versions`, `/import`, `/export` | 200/201; `If-Match` conflict 409/412 as implemented; import invalid 400; export download content-type |
| JRN-API-NAV-08 | Doctor errors/profiles/RUM/backups | `/v1/errors*`, `/v1/profiles/*`, `/v1/rum/summary`, `/v1/rum/ingest`, `/v1/backup/catalog` | 200 arrays; status update; 400 invalid status; 404 missing |
| JRN-API-NAV-09 | Agent chat + sessions | `POST /api/sessions`, `POST /api/chat`, WS `message` turn, `GET/PATCH/DELETE /api/sessions/{id}` | Session/message persistence; WS `session/persona/token/done`; invalid WS JSON returns `error`; unauthorized WS closes 1008 |
| JRN-API-NAV-10 | Agent settings/skills admin gates | `GET/PUT /api/settings`, `PUT/DELETE /api/skills/{name}`, `POST /api/agent/skills/reload`, harness reset | Admin token succeeds; ordinary user 403; validation 422; readonly 403 |
| JRN-API-NAV-11 | MonoFS operator actions | `GET /api/status|/api/repositories|/api/routers|/api/fetchers`, `GET/POST/DELETE /api/whitelist`, `POST /api/whitelist/toggle`, `POST /api/rebalance`, `POST /api/search/rebuild`, `GET /api/fs/ls` | Admin-only 403 for non-admin; validation 400; success payload + state change; unknown API 404 JSON |
| JRN-API-NAV-12 | Kestrel project/item/review lifecycle | `POST /api/v1/projects`, create issue/review, `PATCH`, comment, link, check upsert, decision, inbox/events, `POST /api/v1/oncall/sync` | 201/200/204; 400 invalid enums; 403 non-member/wrong role; 404 wrong kind; 409 conflicts; error envelope shape |
| JRN-API-NAV-13 | LB Edge operator control | `GET /api/overview|/api/routes|/api/drains`, `POST /api/routes/{port}/drain|restore`, backend drain/restore, `DELETE /api/drains/{id}` | 200 + persisted/drain store fields; 503 no data plane; 404 route/action; 403 non-control group |
| JRN-API-NAV-14 | Atlas capacity control | `GET /v1/pools`, `PUT/DELETE` with `If-Match`, drain/restore/freeze/unfreeze, simulate, keys create/revoke, plans/decisions | 200/201/409 CAS; 403 missing scope/tenant; 400 validation; `X-Atlas-VersionId` present |
| JRN-API-NAV-15 | Atlas Gateway virtual-key limits | `/healthz`, authenticated model request with valid/invalid key, model not allowed, rate/budget exceeded | 401 missing/invalid key; 403 model_not_allowed; 429 limit codes; 503 no_capacity_pool/upstream_unavailable; SSE passthrough |
| JRN-API-NAV-16 | Hub contact validation | `POST /api/contact` valid (elapsedMs≥1500, honeypot empty), missing fields, too fast, honeypot filled, wrong method | 200/`{ok:true}` or 400/`{ok:false,error}` codes; 405; UI live status matches |

---


---

## 13. Full product-domain API coverage (deployments, injection, SLOs, and all other domains)

Alerts are one domain; every other capability must also have API-backed journeys
and negative/contract tests. This section is the domain index mapping UI surfaces
(§7 of `UI_ELEMENTS_CATALOG.md`) to APIs and required flows.

### 13.1 Domain → API / journey coverage matrix

| Domain | Primary API endpoints (see earlier tables) | UI that reflects the result | Required journeys |
|---|---|---|---|
| **Deployments / rollouts / reconcile** | `API-GRD-15..28`, `API-GRD-52..54`, `API-FRG-04..17`, `API-RUL-*`, `API-AGT-26..27`, `API-AGT-38`, `API-MFS-48..49`, `API-ATL-14..21`, `API-KES-20..28` | Guardian Overview/Rollouts/History/Builder, Forge Validate/Submit/Status, MonoFS Pipelines/CI-CD, Doctor Fleet, Agent approvals/chat, Atlas page, Kestrel reviews | `JRN-API-DEP-01..05` |
| **Injection / ingestion / authoring** | `API-MFS-05..06`, `API-MFS-43..46`, `API-MFS-24..26`, `API-GRD-55..60`, `API-GRD-43..54`, `API-FRG-04..14`, `API-ING-03..07`, `API-AGT-26..27` | MonoFS Ingest/Repositories/Clients; Guardian Scan/Adopt/Connections/Builder; Forge authoring; Doctor Logs/Metrics/Traces/Services | `JRN-API-INJ-01..05` |
| **SLOs / error budgets** | `API-SEN-36..43`, `API-DOC-01..06`, `API-DOC-12..14`, `API-DOC-47`, `API-INC-01` | Doctor `/#/slos`, `/#/slos/:id`, SLOObjectiveModal, incident links | `JRN-API-SLO-01..04` |
| **On-call / escalation** | `API-ONC-01..11`, `API-KES-31..32` | Doctor `/#/oncall`, Kestrel on-call card, Agent incident context | `JRN-API-ONC-01..02` |
| **Incidents / postmortems** | `API-INC-01..20`, `API-SEN-01..07`, `API-DOC-07..09` (auth/telemetry context) | Doctor `/#/incidents`, detail, Dashboard ActiveIncidentsPanel | `JRN-API-INC-01..03` |
| **Telemetry** | `API-DOC-15..48`, `API-ING-01..08`, `API-DOC-49..58`, `API-DOC-37` (Loki), `API-DOC-24..25` (Prom), `API-DOC-31..34` (Tempo) | Doctor Logs/Traces/Metrics/SQL/Services/Errors/Profiles/RUM/Backups/Quota/Cache/Federation/Probes/Classic Query UI | `JRN-API-TEL-01..05` |
| **Dashboards** | `API-DOC-49..51`, `API-DOC-13..14`, `API-DOC-19..20` | Doctor Dashboards list/view/widget/import/export; legacy explorer promotion | `JRN-API-DASH-01..03` |
| **Fleet / topology / partitions / flags / sets / traffic** | `API-GRD-07..42`, `API-ATL-03..18`, `API-MFS-03/13`, `API-DOC-44..48` | Guardian panels/tiles, Doctor Fleet/Partition pages/Atlas/Federation, MonoFS Dashboard/Cluster/Replication | `JRN-API-DEP-01`, `JRN-API-TEL-05` |
| **Security / supply chain / runbooks / registry** | `API-GRD-43..72`, `API-GRD-73..78`, `API-GRD-79..84`, `API-LBE-*`, `API-ATL-*` | Guardian Connections/Traffic/Runbooks/Supply chain/Adopt, LB Edge views, Atlas page | `JRN-API-SEC-01..03`, `JRN-API-LBE-01`, `JRN-API-ATL-01..02` |
| **Collaboration (Kestrel)** | `API-KES-05..30` | Kestrel onboarding, Inbox, Track, Review, Issue/Review detail, Evidence, Activity, palette | `JRN-API-COL-01..03` |
| **Agent workspace** | `API-AGT-01..48`, `API-NW-*` | Landing, Dashboard, Chat, Nightwatch, Incidents, Sessions, Skills, Settings, Embed | `JRN-API-AGT-01..05` |
| **MonoFS operator console** | `API-MFS-01..51` | All 16 MonoFS routes | `JRN-API-MFS-01..04` |
| **Forge workbench** | `API-FRG-01..19` | All 8 Forge tabs | `JRN-API-FRG-01..03` |
| **LB Edge** | `API-LBE-01..14` | LB Edge 4 views, drain modal, flash/notice/error | `JRN-API-LBE-01..02` |
| **Atlas / Gateway** | `API-ATL-01..23`, `API-ATLGW-01..02` | Doctor Atlas page; gateway API-only | `JRN-API-ATL-01..03` |
| **Hub** | `API-HUB-01..03` | Landing contact form, demos | `JRN-API-HUB-01` |

### 13.2 Deployments / rollouts / injection API highlights

**Guardian deployment pipeline**

1. Author/update desired state:
   - `PUT /api/partitions/{name}/bundle` with `{partition, partitionExpectedVersionID?,
     intents:[{manifest, expectedVersionID?}], removeMissingIntents?}` → returns
     `{success,batchRevisionID,partitionVersionID,intentVersionIDs,removedIntents}`.
   - `POST /api/partitions/{name}/validate` same body → validation issues.
   - Builder/Forge static files are not directly edited; Forge mutates the same
     manifests through `API-FRG-*` and returns file paths, then uses `POST /api/submit`
     to open the reviewed PR/MR (dry-run vs confirm).
2. Reconcile / apply:
   - `POST /api/partitions/{name}/reconcile` (optional `?forceApply=true`) → 200
     `{success,partition,forceApply}`; trigger via Guardian sidebar Reconcile now.
   - `GET /api/partitions/{name}` reflects next state; `GET /api/partitions/{name}/history`
     and `/rollouts` reflect deployment/event/rollout archive; `GET /api/rollouts?all=true&partition=`
     lists automatic rollout executions.
   - Rollout operator actions exist API-only: `POST /api/rollouts/{id}/{approve|abort|pause|resume}`
     with `{actor?,reason?}`; `DELETE /api/rollouts/{id}` (409 active), `GET /api/rollouts/{id}`.
3. Forge proposal flow:
   - `POST /api/validate` → diagnostics; `POST /api/submit` (dryRun true or
     confirm true) → `{result}` / `{result,error}`; `GET /api/status` → proposals
     with `jobId`/`targetBranch`/`pullRequestUrl`; `GET /api/partition?name=` shows
     refreshed config/intents/alerts/quota/values/access.
4. MonoFS build/deploy pipeline:
   - `POST /api/pipelines/{name}/run` → trigger; `GET /api/pipelines`,
     `/api/pipelines/stats`, `/api/pipelines/workers`, `/api/pipelines/{name}/runs`,
     `/api/pipelines/runs/{runId}`, `POST /api/pipelines/runs/{runId}/cancel`,
     `DELETE /api/pipelines/{name}`, `POST /api/webhooks/{github,gitlab}`.
   - `POST /api/merge-requests` (partition/workspace/paths/title/description) →
     201 proposal; `POST /api/merge-requests/{id}/{approve|merge|reject}`;
     `GET /api/merge-requests?partition=&status=`; `GET /api/merge-requests/{id}`.
5. Atlas placement/deployment controls: `GET /v1/plans|/decisions|/simulate`,
   `POST /v1/pools/{name}/drain|restore`, `POST /v1/freeze|unfreeze`, `PUT/DELETE`
   workloads/pools/poolsets/rates/commitments with CAS `If-Match`; gateway applies
   `APIPoolPlan` via gRPC/stream and fails over pools.
6. Kestrel deploy/review actions: create review (`POST /api/v1/projects/{key}/reviews`
   with `reviewKind=deploy|code|...`, `subjectRef`, `risk`), add checks
   (`POST /api/v1/reviews/{id}/checks`), decide
   (`POST /api/v1/reviews/{id}/decision` `approve|request_changes|reject`), links of
   kind `deploy|guardian|monofs|trace|incident|repo|doc|url`.
7. Agent deployment approvals: `POST /api/chat` or WS `message` may emit
   `approval_required` for tools (`guardian_reconcile`, `guardian_deploy_partition`,
   `workspace_apply_draft`, `workspace_commit`, `workspace_push`); resolve via WS
   `{type:"approval",id,approved,session_id?}`; proposals via
   `POST /api/agent/proposal` → returns `session_id` and marks Nightwatch improvement
   handoff.

**Injection / ingestion API**

- MonoFS:
  - `POST /api/ingest` (form: `source, ref?, source_id?, ingestion_type=git|file,
    fetch_type?, replicate_data?, client_id?` or `X-Client-ID`) — git/file path.
  - `POST /api/ingest/file` (multipart files + `source_id`, `ref`, `client_id`) —
    folder upload; requires `AllowLocalIngest` and whitelist if enabled.
  - `POST /api/guardian/inject` (admin) — inject Guardian partition bundle/files
    into MonoFS (source/ref/partition name + token); `GET /api/guardian/partitions`
    and `/api/guardian/partitions/{name}` for resulting state.
  - `GET/POST/DELETE /api/whitelist`, `POST /api/whitelist/toggle` — control who may
    ingest (`client_id`, `label`, `enabled`).
  - `GET /api/repositories`, `POST /api/repositories/refresh`, `POST /api/rebalance`,
    `GET /api/fs/ls?path=`, `POST /api/file/content`, `POST /api/search`,
    `POST /api/search/rebuild`, `GET /api/search/indexes|stats`.
  - Doctor ingest (`API-ING-03..07`): `POST /v1/traces|logs|metrics`,
    `POST /v1/guardian/events`, `POST /v1/quota/usage`, rejected metric read.
- Guardian injection/adoption:
  - Scan: `POST /api/scans` body `{pusher,account?,regions[]?,includeResourceTypes[]?,
    excludeResourceTypes[]?,inventory?,inventoryDetail?}` → scanID; poll
    `GET /api/scans/{id}`; generate `GET /api/scans/{id}/bundle?partition=&grouping=&pusher=&types=`.
  - Unmanaged adoption: `GET /api/aws/unmanaged`, `POST /api/aws/unmanaged/{stack}/associate`
    `{repoName,repoUrl,branch,partition,path,pusher,account,region,template,interval}`.
  - Registry: `POST /api/pushers`, `POST /api/repos`, `PUT /api/repos/{name}/bindings`,
    `POST /api/repos/{name}/ingest`, `POST /api/repos/{name}/notify`.
  - Builder save: `PUT /api/partitions/{name}/bundle`.
- Forge authoring:
  - `POST /api/partition` `{name,repo?,source?,branch?,deletionPolicy?,interval?,force?}`;
    `POST /api/intent`; `POST /api/asset` (`Compute` requires image, `Secret` secretRef);
    `POST /api/asset/connect`; `POST /api/probe`; `POST /api/secret`;
    `POST /api/values` partition/intent/asset overrides; `POST /api/quota`;
    `POST /api/access` YAML; `POST /api/validate`; `POST /api/submit`.
- Agent workspace injection:
  - Chat/WS tool approvals gate `workspace_apply_draft|workspace_commit|workspace_push`;
    skills PUT/DELETE create/replace SKILL.md (`API-AGT-45/46`), reload (`API-AGT-48`);
    `POST /api/agent/proposal` stages a Steve diff proposal in a Chat session;
    embedded `EmbedPage` (`/embed/ask`) auto-sends view-context prompt (API-AGT-26/27).
- Hub contains no ingestion API; contact form only.

### 13.3 SLO API & journey detail

Endpoints: `API-SEN-36..43` (plus `GET /v1/incidents` for overlapping incidents on
detail page; `GET /v1/slos/{id}/series` takes `tenant,partition,from,to,step` with
90-day max range and ≥30s step; `GET /v1/slos/suggestions`; `POST /v1/slos/suggestions/dismiss`
body `{key,tenant?,partition?}`; write requires `slos.write`/admin or rule editor,
403 otherwise).

SLO object shape used by UI (`SLO`): `id, tenant, partition, name, service,
sli{kind:"probe_availability|http_errors|http_latency", service?, probe?,
threshold?, ...}, objective (50–99.999), window ("168h|672h|720h"), notify[]`.
`SLOView` adds computed `status{state:"healthy|slow_burn|fast_burn|exhausted|no_data",
sli, budgetRemaining, burnFast, burnSlow, evaluatedAt, error?, partial?}`.

| Journey ID | Steps | Assertions |
|---|---|---|
| **JRN-API-SLO-01** | `POST /v1/slos?tenant=&partition=` with probe_availability (and again http_errors/http_latency threshold) → 201; `GET /v1/slos`; `GET /v1/slos/{id}`; refresh UI `/#/slos` | 201 returned id; list includes SLO; UI row shows objective/window, state chip, edit/delete actions; error strip on invalid create (400) |
| **JRN-API-SLO-02** | `GET /v1/slos/suggestions?tenant=&partition=` → optional `POST /v1/slos` from suggestion fields → `POST /v1/slos/suggestions/dismiss` `{key}` | Use/Dismiss UI matches suggestions; after dismiss reload suggestion absent |
| **JRN-API-SLO-03** | `PUT /v1/slos/{id}?tenant=&partition=` changing objective/window → 200; `GET /v1/slos/{id}/series?from=&to=&step=24h` etc. | UI modal Save updates row + notice; detail cards/charts/timeline reflect series; invalid window/series bounds → 400/403 |
| **JRN-API-SLO-04** | `DELETE /v1/slos/{id}` → `{status:"deleted",id}`; negative no-write role 403; no-read partition 404 | UI row disappears + `Deleted <id>` notice; error strip on failure |

### 13.4 Domain journey catalog (non-alert)

| Journey ID | Domain | Concrete API steps + UI verification |
|---|---|---|
| **JRN-API-DEP-01** | Guardian bundle save + reconcile + rollout history | `PUT /api/partitions/{p}/bundle` (validate via `POST /validate`) → 200; `POST /api/partitions/{p}/reconcile` → 200; poll `GET /api/partitions/{p}`, `/history`, `/rollouts`; UI select partition → Reconcile toast → Rollouts/History panels render configs/executions/archived timeline; negative invalid bundle 400/403 |
| **JRN-API-DEP-02** | Rollout operator controls | Seed/obtain rollout id from `GET /api/rollouts?all=true&partition=`; `GET /api/rollouts/{id}`; try `POST /api/rollouts/{id}/{pause|resume|approve|abort}` with `{actor,reason}`; `DELETE` active 409 / terminal 200; verify UI phase/gate badges update after polling |
| **JRN-API-DEP-03** | Forge proposal dry-run/real | `POST /api/validate` → diagnostics; `POST /api/submit` `{dryRun:true}` → result ops; `POST /api/submit` without confirm → 400; with confirm → result/PR link; `GET /api/status` → proposals; UI Status/Submit reflect; missing token 401 |
| **JRN-API-DEP-04** | MonoFS pipeline/merge request | `POST /api/pipelines/{name}/run`; poll runs/cancel; `POST /api/merge-requests` → 201; approve/merge/reject; UI Pipelines states and MonoFS UI refresh; invalid/forbidden errors |
| **JRN-API-DEP-05** | Atlas plan/drain/freeze | `GET /v1/plans|decisions`; `POST /v1/simulate`; `POST /v1/pools/{p}/drain` `{reason,ttl}` → `restore`; `POST /v1/freeze`/`unfreeze`; CAS conflict via stale `If-Match` → 409; UI Atlas page matches state/errors |
| **JRN-API-INJ-01** | MonoFS git/file ingest | `POST /api/ingest` form source/ref/type → success message/display_path; poll `GET /api/repositories` until repo appears; UI Ingest result toast + Repositories entry; negative missing source/disabled local/whitelist 403 |
| **JRN-API-INJ-02** | MonoFS upload + fs browse + whitelist | `GET /api/fs/ls?path=/`; `POST /api/ingest/file` multipart; `POST /api/whitelist` add then `POST /api/whitelist/toggle`/`DELETE`; UI DirBrowser/whitelist rows/toasts; 400/404 paths |
| **JRN-API-INJ-03** | Guardian scan → bundle → save | `POST /api/scans` → poll `GET /api/scans/{id}` → `GET /api/scans/{id}/bundle?partition=&grouping=`; then `PUT /api/partitions/{p}/bundle` save; UI scan list/detail/summary/preview/Save only vs Save & reconcile; toasts/errors |
| **JRN-API-INJ-04** | Guardian unmanaged associate + registry | `GET /api/aws/unmanaged`; `POST /api/aws/unmanaged/{stack}/associate`; `POST /api/pushers`; `POST /api/repos`; `PUT /api/repos/{r}/bindings`; `POST /api/repos/{r}/ingest`; UI Adopt/Connections lists/progress/toast |
| **JRN-API-INJ-05** | Forge authoring + Doctor ingest seeding | `POST /api/partition|intent|asset|asset/connect|probe|secret|values|quota|access`; verify `GET /api/partition`; Doctor `POST /v1/logs|metrics|traces` (ingest service) then query endpoints/UI Pages show records |
| **JRN-API-ONC-01** | On-call schedules/overrides/escalations/import | `GET /v1/oncall/resolve|schedules|overrides|escalations`; `PUT schedule`, `POST import` dryRun/real, `POST/DELETE override`, `PUT/DELETE escalation`; UI On-call forms/lists; Kestrel `GET /api/v1/oncall`, `POST /api/v1/oncall/sync`; 403/404/503 errors |
| **JRN-API-ONC-02** | On-call negative/auth | mutation without maintainer/admin 403; partition invisible 404; import with missing provider URL 400/503; UI displays error strip |
| **JRN-API-INC-01** | Alert-set CRUD & preview | `GET/POST/PUT/DELETE /v1/alert-sets*`, `POST /v1/alert-sets/preview`; UI Incidents alert sets editor/preview/delete confirm; invalid matcher/set 400 |
| **JRN-API-INC-02** | Incident lifecycle + policy | `GET /v1/incidents` + detail; ack/unack; mitigate (409 without override when alerts firing, override true succeeds); resolve (409 invalid); reopen/notes; `GET/PUT /v1/incident-policy`; `GET /v1/postmortem-engines`; UI tabs/states/timeline |
| **JRN-API-INC-03** | Postmortem workflow | `GET/PUT /v1/incidents/{id}/postmortem` markdown; `POST .../analyze`, `POST .../publish`; UI draft Save/Analyze/Publish/Open document link; errors/disabled states |
| **JRN-API-TEL-01** | Logs + traces + metrics contracts | `GET /v1/logs/services|search|count`, `/v1/traces/recent|{id}|count`, `/v1/spans/search`, `/api/v1/query|query_range|labels|metadata|series`, `/v1/metrics/range`, Loki/Tempo aliases; SQL `POST /v1/sql/query`; verify shapes/limits/errors and corresponding Doctor UI pages |
| **JRN-API-TEL-02** | Services/federation/guardian telemetry | `GET /v1/services/discover|suggest`; `GET /v1/federation/status|targets|plan`, `/v1/proxy/endpoints`; `GET /v1/guardian/overview|health|topology|events|probes`; UI Services/Federation/Probes/Classic Query |
| **JRN-API-TEL-03** | Errors/profiles/RUM/backups/quota/cache | `/v1/errors*`, `/v1/profiles/*`, `/v1/rum/ingest|summary`, `/rum.js`, `/v1/backup/catalog`, `/v1/quota`, `/v1/cache/stats`, `/v1/access/metrics/preview|rejected`, `/v1/audit/events|status`; UI pages/empty/error states |
| **JRN-API-TEL-04** | Recording rules service | `GET /v1/rules`, `/v1/rules/status`, `PUT/GET/DELETE /v1/rules/{partition}/{group}`, `POST /v1/rules/evaluate`, `POST /v1/rules/backfill`; UI `/#/rules` editor/evaluate/table; YAML parse 400, limits 422, 403 authz |
| **JRN-API-TEL-05** | Fleet/topology/partitions/checks | `GET /v1/guardian/overview|topology|health`; Guardian `GET /api/overview|catalog|partitions|partitions/{p}|rollouts|flags|flags/evaluate|traffic/loadbalancers|probes|observability/identities`; UI Fleet/Partition/Guardian panels |
| **JRN-API-DASH-01** | Dashboard CRUD | `GET /v1/dashboards`, `GET/PUT/DELETE /v1/dashboards/{tenant}/{id}` (If-Match conflict), `GET .../versions`; UI list/new/edit/save/delete/refresh |
| **JRN-API-DASH-02** | Dashboard import/export/download | `POST /v1/dashboards/import` JSON/YAML/invalid; `GET /v1/dashboards/export`, download URL `?format=json|yaml&download=1`; UI Import modal/error + Export downloads |
| **JRN-API-DASH-03** | Display profiles | `GET/POST /v1/display-profiles`, `GET/PUT /effective`, `GET/PATCH/PUT/DELETE /{id}`, `GET /bundle`; Guardian equivalents `API-GRD-09..14`; UI selectors change labels, bundle auth 403/ETag |
| **JRN-API-SEC-01** | Supply chain | Guardian `GET/POST /api/supplychain/attestations`, `GET /api/supplychain/policy`, `GET/POST /api/supplychain/waivers`; UI lookup result/error, waiver form/list; internal-token 403, validation 400 |
| **JRN-API-SEC-02** | Runbooks | `GET /api/runbooks`, `/match`, `/{id}`, `POST /{id}/run` params, `/runs/{id}`, `approve|deny|cancel`; UI library/detail/run/approve/recent runs; 403/internal token rules |
| **JRN-API-SEC-03** | Flags/sets/traffic actions | `GET /api/flags`, `/api/flags/evaluate`, `/api/sets*`, `/api/traffic/loadbalancers`, `POST /api/traffic/actions`; flags service `/v1/flags*`, `/v1/evaluate`; UI Flags/Set/Traffic panels and error paths (501 cloud drain, 409 lb-edge unset) |
| **JRN-API-COL-01** | Kestrel projects/members/issues | `POST/GET /api/v1/projects`, members add/remove (204), create/list/patch issues; UI onboarding/project switch/Track/detail; 403 non-member, 400 validation, 409 conflict |
| **JRN-API-COL-02** | Kestrel reviews/checks/votes/decision | create review, add comments/links/checks, `POST /reviews/{id}/decision`, list votes; UI review board/detail/evidence/decision outcomes; error envelope shape |
| **JRN-API-COL-03** | Kestrel inbox/events/oncall | `GET /api/v1/inbox`, `/events?limit=`, `/oncall`, `POST /oncall/sync`; UI Inbox/activity/sidebar on-call card; 502 on-call error |
| **JRN-API-AGT-01** | Agent health/auth/sessions/chat | `GET /api/health|ready|agent`; `GET /api/auth/status`; `POST /api/sessions`, `GET/PATCH/DELETE`; `POST /api/chat`; confirm UI auth gate/landing/session/chat transcript |
| **JRN-API-AGT-02** | Agent WS streaming/approval | Connect `/ws/chat?token=`; `ping`→`pong`; `message`→`session,persona,token,turn_stats,done`; approval flow; terminal start/input/resize/signal/exec; error cases invalid JSON/empty message/disabled terminal; UI Chat/ApprovalCard/Terminal reflect |
| **JRN-API-AGT-03** | Agent settings/skills | `GET /api/settings`; `PUT` admin vs 403; `GET/POST/PUT/DELETE /api/skills*`, validate/generate/test/reload; UI Settings/Skills pages and error/readonly states |
| **JRN-API-AGT-04** | Agent Nightwatch/proposals | `GET /api/nightwatch/overview|brief|assignments|incidents|{id}|activity`; `POST reinvestigate|chat`; direct `POST /v1/investigations`, improvements/session; `POST /api/agent/proposal`; UI Nightwatch/Incidents/chat handoff |
| **JRN-API-AGT-05** | Agent Guardian/media/models | `GET /api/guardian/overview|partitions|{name}`, `GET /api/agent/status|models|steve/harness`, `POST reset`, `GET /api/media/generated/{file}`; UI Dashboard/Settings/Skills/media; 401/403/404/502/503 states |
| **JRN-API-MFS-01** | MonoFS read/health/auth | `GET /health`, `/api/auth/me`, `/api/status`, `/api/repositories`, `/api/routers`, `/api/clients`, `/api/fetchers*`, `/api/guardian/*`, `/api/registry/*`, `/api/dependencies`, `/api/pipelines`, `/api/span-engine`, `/api/bazel/status`, `/api/search/stats`; UI route-by-route smoke |
| **JRN-API-MFS-02** | MonoFS admin/control | `POST /api/ingest|ingest/file|rebalance`, `POST /api/repositories/refresh`, `POST /api/workers/auto-refresh`, `POST /api/confirm-fetcher-key`, `POST /api/pprof/collect`, `POST /api/search/rebuild`, `POST /api/access/enforce/toggle`, `GET/POST/DELETE /api/whitelist`; non-admin 403; UI toasts/state |
| **JRN-API-MFS-03** | MonoFS search/files/merge requests | `POST /api/search`, `GET /api/search/indexes`, `POST /api/file/content`, `GET /api/fs/ls`, `GET/POST /api/merge-requests*`; UI Search/Indexer/Ingest/Repositories; 400/403/404/405/501/503 |
| **JRN-API-MFS-04** | MonoFS access policy/repositories merge | `GET /api/access/policy` token/ETag/304; `GET /api/repositories` visibility + peer merge header; `GET /api/workspace-sync/jobs*`; UI hidden repos/jobs and error handling |
| **JRN-API-FRG-01** | Forge catalog/overview/partition | `GET /api/health|catalog|overview|partition?name=|display`; `POST /api/partition`; UI tabs reflect; token/origin/validation errors |
| **JRN-API-FRG-02** | Forge authoring/validation/submit | `POST /api/intent|asset|asset/connect|probe|secret|values|quota|access|validate|submit`; `GET /api/status`; UI Assets/Access/Partition/Validate/Submit/Status; 400/404/409/501/token |
| **JRN-API-FRG-03** | Forge alerts | `POST /api/alert/suggest` → yaml; `POST /api/alert/write` → path or 409 exists (overwrite true replaces); UI preview/toast |
| **JRN-API-LBE-01** | LB Edge read/filter/control | `GET /api/me|overview|routes|routes/{port}|drains`; `POST drain|restore` route/backend `{reason,ttl}`; `DELETE /api/drains/{id}`; UI views/modal/flash; 400/403/404/503; unauth 401 or redirect `/auth/login` |
| **JRN-API-LBE-02** | LB Edge auth/public | Public `/`, `/ui`, `/healthz`, `/services`; `/auth/login` redirect; Bearer service token; control group denial 403 for non-member; `/api/*` unknown 404 JSON |
| **JRN-API-ATL-01** | Atlas catalog/CAS | `GET/PUT/DELETE /v1/pools|poolsets|rates|commitments|workloads` with `If-Match`/versionId; `X-Atlas-VersionId`; scopes/tenant/partition 403; CAS 409; UI Atlas table states |
| **JRN-API-ATL-02** | Atlas plan/ops/keys | `GET plans/decisions`, `POST simulate`, pool drain/restore, freeze/unfreeze, `GET/POST/DELETE keys`; Doctor proxy `/v1/atlas/*` + `/v1/atlas/events` timeline; UI Atlas page + errors |
| **JRN-API-ATL-03** | Atlas Gateway | `GET /healthz|readyz`; catch-all with missing/invalid key 401; valid key SSE streaming; model not allowed 403; RPM/TPM/concurrency/budget 429 codes; no pool/upstream 503; assert error envelope shape |
| **JRN-API-HUB-01** | Hub contact | `POST /api/contact` with elapsedMs≥1500/honeypot empty → success/expected binding error; invalid name/email/subject/message/length/honeypot/too_fast → 400 error codes; GET → 405; >20KB → 413; UI `#contactStatus` matches |

---

## 14. Automation notes & gaps

1. **Auth fixtures:** reuse one shared SSO login for Guardian/Doctor/MonoFS/Kestrel/LB;
   create app-specific contexts when Bearer tokens or API tokens are needed. For
   Kestrel dev mode send `X-Kestrel-Principal`; for Forge send `X-Forge-Token`;
   for Agent use `AGENT_API_TOKEN` Bearer (and `?token=` for WS negative/positive
   tests); for Atlas/LB control use configured service tokens/OIDC groups.
2. **Partition isolation:** Doctor alerting returns 404 (not 403) when the caller
   lacks partition read; UI surfaces these as denied/no-access banners. Write
   assertions against both status code and UI banner.
3. **CSRF/origin:** Guardian mutations with cookie auth require matching
   `Origin`/`Referer` (or Bearer + no cookies); include Origin in browser-context
   API fixtures. Doctor query has CSRF middleware similarly for cookie auth.
4. **Async/polling:** Rule evaluations, alert firing, incidents, Nightwatch
   investigations, Guardian reconcile/scan/runbooks, MonoFS ingest/search rebuild are
   asynchronous — poll with bounded backoff/timeouts instead of fixed sleeps.
5. **Capability gates:** prefer querying `/v1/alerts/capabilities` (Doctor) and
   checking HTTP 403/404 before asserting buttons; test both permitted and denied
   roles. Guardian uses repo-managed policy roles; Kestrel uses project roles;
   Atlas scopes; MonoFS admin-only list.
6. **ETag/CAS:** Guardian `/api/access/policy`, probes, observability use ETag /
   `If-None-Match`; display bundle has version header; Atlas uses `If-Match`/`versionId`
   CAS (409 on stale); Doctor dashboards PUT supports `If-Match`; MonoFS repositories
   merge cache (`X-MonoFS-Peer-Merge`). Test 304/409 paths where relevant.
7. **Eventual consistency/caching:** Doctor `/v1/ui/config` caches partition access
   view; logs services 3s cache; MonoFS status 2s/repos 3s cache; Guardian runbooks
   5s cache; expect small delays after mutations.
8. **API paths vs UI assumptions:** existing E2E suite probes Doctor `/api/config`
   (404 allowed; real config is `/v1/ui/config`), MonoFS `/healthz` (router handler
   is `/health`; ingress may alias), Doctor `/healthz` returns 401/403 without
   session per platform suite (health route is public but ingress auth may gate it).
   Prefer documented actual paths in new tests and document ingress overrides.
9. **No `data-testid`/OpenAPI stubs:** there is no checked-in OpenAPI schema; this
   catalog is derived from route tables/handlers. Consider generating a contract
   test that asserts every route in `monofs/internal/router/ui.go` `apiRoutes()`
   and `guardian/internal/ui/server.go` route table is reachable and auth-gated.
10. **Rate/time bounds:** SQL range ≤7 days / query ≤32KiB / rows capped; SLO series
    ≤90 days; logs limit ≤1000; traces limit ≤500; scan/runbook bodies capped;
    Atlas Gateway body ≤32MiB; Hub contact body ≤20KiB; enforce in negative tests.

---

## 15. Source map

- Guardian: `guardian/internal/ui/server.go` (route table + partition/sets/auth),
  `{registry,sets,rollouts,flags,traffic,scan,runbooks,supplychain,display,probes,observability,pushers_m2m,security}.go`,
  `guardian/flags/service/service.go`
- Forge: `guardian/internal/forge/api/server.go`
- Doctor query/gateway: `doctor/internal/query/{service.go,authz_middleware.go,metrics_acl_handlers.go,atlas_proxy.go,oncall_proxy handlers,rum_handlers.go,sql.go,dashboards_handlers.go,errors_handlers.go,guardian_probes.go,quota_handlers.go,rejected_handlers.go}`, `doctor/internal/query/ui/index.html`
- Doctor Sentinel/alerting: `doctor/internal/alerting/{api.go,slo_api.go,subspace.go,authz.go,fcb_ack.go,store.go,service.go}`
- Doctor Incidents: `doctor/internal/incident/api.go`
- Doctor Ruler: `doctor/internal/ruler/api.go`
- Doctor Ingest: `doctor/internal/ingest/service.go`
- Doctor frontend API contract: `doctor/frontend/src/api/client.ts`
- Agent: `agent/backend/app/{main.py}`, `agent/backend/app/api/{health,chat,sessions,auth,settings,agent,skills,media,guardian,nightwatch,proposal}.py`, `agent/backend/app/auth/api_auth.py`, `agent/backend/app/models/schemas.py`
- Agent frontend API contract: `agent/frontend/src/api/{client.ts,websocket.ts}`
- Nightwatch direct: `agent/backend/app/nightwatch/api.py`
- MonoFS: `monofs/internal/router/ui.go` (`apiRoutes`), `monofs/internal/router/{whitelist.go,access_policy.go,authz_ui.go,mergerequest_api.go,pipeline_ui_handler.go,pipeline_help.go,workspace_sync_ui.go,autorefresh_ui.go,bazel_ui.go,ui_handler.go}`
- MonoFS frontend API usage: `monofs/internal/router/ui/src/**/*.vue`, `lib/api.ts`
- Kestrel: `kestrel/internal/api/{server.go,handlers.go,response.go}`, `kestrel/internal/domain/domain.go`, `kestrel/internal/auth/{auth.go,oidc.go}`, `kestrel/web/src/{api.ts,types.ts}`
- LB Edge: `lb/pkg/registry/{server.go,api.go}`, `lb/internal/auth/auth.go`
- Atlas: `atlas/internal/api/{http.go,auth.go,keys.go,timeline.go}`, `atlas/pkg/proto/atlas/v1/control.proto`, `atlas/internal/gateway/proxy.go`, `atlas/internal/gateway/{limits.go,cooldown.go,keys.go}`
- Hub: `hub/functions/api/contact.js`, `hub/contact-worker/src/index.js`, `hub/landing/assets/app.js`
- Existing UI E2E suite API contracts: `strata/e2e/ui/suites/{platform,guardian,doctor,monofs,kestrel,atlas}.mjs`, `strata/e2e/ui/lib/harness.mjs`

*Generated from source inspection on 2026-12-16. Add new rows as `API-<PRODUCT>-nn`
and journeys as `JRN-API-…` when endpoints change.*
