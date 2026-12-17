# Strata Comprehensive Functional & Load-Observability Testing Plan

**Status:** Canonical implementation plan (source-verified)  
**Date:** 2026-12-16  
**Scope:** All Strata web/API products, cross-product user journeys, and repeatable open-model load testing with OpenTelemetry trace-context correlation against a running deployment.

**Sources of truth:**
- [`e2e/ui/UI_ELEMENTS_CATALOG.md`](../../e2e/ui/UI_ELEMENTS_CATALOG.md) — UI inventory, 67 alert/style patterns (`ALT-*`), 98 UI journey IDs (`JRN-*`).
- [`e2e/ui/API_CATALOG.md`](../../e2e/ui/API_CATALOG.md) — 428 API IDs and 75 `JRN-API-*` journeys.
- [`e2e/ui/README.md`](../../e2e/ui/README.md), [`tier-a-coverage-plan.md`](./tier-a-coverage-plan.md), current Helm/source code, and historical `perf/README.md`.

Paths are relative to the `strata` repository root unless noted. This document consolidates the two earlier drafts; the separate `comprehensive-functional-and-load-testing-plan.md` draft was removed so this is the single canonical plan.

---

## 0. Executive Summary

Deliver two connected, catalog-traceable test systems:

1. **Functional suite** — a deterministic, local-only Playwright + API contract + cross-product journey suite in `e2e/`:
   - Every catalog API ID has a contract test (happy path, auth, validation, error envelope, applicable negative/CAS/limit checks) or an explicit, reviewed waiver.
   - Every product surface/route and high-priority user journey in the UI catalog is exercised with runtime-error, layout, accessibility, and visual-artifact checks.
   - Tests are tagged with catalog IDs and a generated coverage report proves traceability.
   - Read-only by default; mutating tests run in isolated, uniquely named fixtures and clean up/restore state.

2. **Load + observability suite** — repeatable `k6` open-model tests in `e2e/load/` that run against any deployment (`strata up`, kind/k3d, staging, production-like) and make tail-latency spikes actionable:
   - k6 injects W3C `traceparent` headers into requests, records slow/error trace IDs, and exports metrics to Prometheus.
   - Service spans flow through the existing OTel Collector → Doctor ingest → Doctor Tempo-compatible trace store → Grafana Doctor Traces / Doctor UI.
   - Scenarios cover smoke, baseline, knee discovery, stress, spike, soak, mixed workload, and failure/recovery.
   - A correlation script links a k6 p99 spike window → Prometheus metrics/resource snapshots → slow/error trace IDs → exact service hop / storage write / lock / resource bottleneck.

**Success criteria**

- `make e2e-ui` remains a safe read-only smoke; `make e2e-otel`, `make e2e-api-smoke`, `make e2e-api`, `make e2e-ui-full`, and `make e2e-coverage` work against a live deployment; nightly runs the full matrix.
- Catalog coverage report shows every P0 API/UI journey covered, with explicit waivers for deferred items.
- `make load-smoke`, `make load-baseline`, `make load-knee`, `make load-soak`, `make load-composite`, and `make load-correlate` run against the current deployment.
- Any p99 spike under an arrival-rate scenario can be followed from k6/Prometheus metrics to a trace waterfall and then to the responsible hop via the documented workflow.

**Non-goals**

- Saturating external real LLMs, cloud provider APIs, Authentik login rate, or notification/webhook delivery endpoints (stub/local/mock instead).
- Replacing unit/integration tests or `perf/`'s native Go load generators; those remain complementary for gRPC/storage/OTLP paths.
- Publishing screenshots, traces, reports, or tokens; all artifacts remain local (`/tmp/strata-e2e-ui/*`, `e2e/load/results/*`).

---

## 1. Current State & Environment

### 1.1 Existing functional coverage

| Area | Current state | Gap |
|---|---|---|
| Runner | `e2e/ui/run.mjs` custom Playwright runner; `lib/{config,auth,harness,report,ai}.mjs`; 6 suites, **19 tests total** | Smoke coverage only; no API-contract runner, journey orchestration, or fixture/cleanup framework |
| Products covered | `platform` (3), `guardian` (6), `doctor` (4), `monofs` (3), `kestrel` (2), `atlas` (1) | **No Forge UI, Agent UI, LB Edge UI, Hub**, no Doctor Classic Query UI, no Atlas capacity UI (health only), no write journeys |
| API checks in browser harness | 4 unauthenticated endpoints + handful of authenticated GETs | 428 API IDs; auth-role matrix, negative paths, CRUD, CAS, WebSocket/SSE, limits untested |
| Harness capabilities | Shared OIDC login + storageState; console/page/network/5xx checks; layout/overflow/broken-image/loading checks; screenshots, ARIA snapshots, failure traces; optional AI visual review; local-only artifacts | Missing app URL/token config for Agent/Forge/LB/Hub, multi-role identities, catalog tags, cleanup registry, bounded polling helpers, coverage report |
| Mutation safety | `STRATA_E2E_INCLUDE_WRITES` exists but is not wired to any suite | Needs opt-in mutation suites with ephemeral fixtures and teardown/restore |
| Config gaps | `config.mjs` maps `guardian/doctor/monofs/kestrel/atlas/atlasGateway/authentik`; `authApps` lists 4 | Add `agent`, `forge`, `lb`, `hub`, `grafana`, `prometheus`; token auth modes; multi-persona sessions |

### 1.2 Catalog size (coverage source)

| Catalog family | Count | Notes |
|---|---:|---|
| API IDs (`API-GRD/FRG/DOC/SEN/INC/ONC/ING/RUL/AM/AGT/MFS/KES/LBE/ATL/ATLGW/HUB`) | **428** | Guardian 84, Forge 19, Doctor query 59, Sentinel 42, Incidents 20, OnCall 11, Ingest 8, Ruler 7, Alertmanager 5, Agent 48, MonoFS 51, Kestrel 32, LB Edge 14, Atlas 23, Atlas Gateway 2, Hub 3 |
| API journeys (`JRN-API-*`) | **75** | 16 cross-product NAV journeys + domain journeys (alerts, deployments, ingestion, SLO, on-call, incidents, telemetry, dashboards, security, collaboration, Agent, MonoFS, Forge, LB, Atlas, Hub) |
| UI journey IDs (`JRN-*`) | **98** | Alert lifecycle, nav, themes, empty/error/loading, a11y, plus product domains |
| UI alert/style IDs (`ALT-*`) | **67** | Toast/banner/modal/badge/inline-error/loading patterns across all products |
| UI product element IDs | Guardian `GRD-*`, Forge `FRG-*`, Doctor `DOC-*`, Agent `AGT-*`, Kestrel `KES-*`, plus MonoFS/LB/Hub page inventories | Selectors/expected states in `UI_ELEMENTS_CATALOG.md` |

Doctor SPA has **30 routes / 22 sidebar entries**; MonoFS has 16 routes; other surfaces are listed in the catalog. There is **no checked-in OpenAPI schema**; `API_CATALOG.md` is the source until manifests are generated/maintained.

### 1.3 Observability and performance state

- **OTel Collector** (`otel-collector.otel.svc.cluster.local:4317` gRPC / `:4318` HTTP) exports to `doctor-ingest.<release>:4317` with ingest bearer token and `x-doctor-tenant: default`. Metrics `:8888`, health `:13133`. Defaults (`500m` CPU / `512Mi` RAM / `400MiB` memory limiter / `100MiB` spike) will drop spans during heavy traced load; a load-test values overlay is required.
- **Doctor** is the telemetry backend/query gateway:
  - Ingest: `doctor-ingest :4317/:4318`, HTTP `POST /v1/traces|logs|metrics` (protobuf or JSON).
  - Query: `/v1/*` native, `/api/v1/*` Prometheus-compatible, `/loki/api/v1/*` Loki-compatible, `/api/*` Tempo-compatible trace search/trace-by-ID, `/v1/sql/query`.
  - **Default storage path:** OTLP → ingest buffer/WAL → `MonoFSWriter` gRPC → MonoFS log-engine (`DOCTOR_MONOFS_LOGENGINE_ADDR`). ClickHouse is optional/legacy (audit path/optional engine), not the default ingest store.
  - Traces are stored via MonoFS log-engine; **no separate Jaeger/Tempo service is deployed**.
- **Grafana** datasources point at **Doctor**: `Doctor Metrics` (prometheus, UID `prometheus`), `Doctor Logs` (loki, UID `doctor-logs`), `Doctor Traces` (tempo, UID `doctor-traces`), `Doctor Alerts` (alertmanager). Dashboards already include trace-waterfall panels and trace/log correlation fields.
- **Legacy Prometheus** (`strata` namespace) is separate: scrapes Guardian, MonoFS router, Doctor query, and pod annotations at 30s with basic-auth ingress. It is not currently a Grafana datasource and does not enable remote-write receiver/native histograms.
- **Known observability readiness gaps** (details §3):
  - `kestrel` has no OTel HTTP instrumentation/propagation.
  - **MonoFS loop-safety caveat:** all four MonoFS Helm deployments (`monofs-server`, `monofs-router`, `monofs-fetcher`, `monofs-search`) explicitly set `OTEL_SDK_DISABLED=true` because MonoFS is Doctor's storage backend and exporting MonoFS telemetry back through Doctor risks a feedback loop. Although `monofs/internal/telemetry/telemetry.go` excludes `IngestLogs`/`IngestMetrics`/`IngestTraces` gRPC RPCs, re-enabling OTel on MonoFS requires a loop-safety check across all ingest-triggered KVS/blob/HTTP paths; keep storage nodes on Prometheus duration histograms (`monofs_server_*`, `kvs_*`, `monofs_router_grpc_duration_seconds`) unless proven loop-free.
  - `doctor.yaml` sets `OTEL_GO_DISABLED_INSTRUMENTATIONS=nethttp,grpc` on `doctor-query` and `doctor-ingest`, while `doctor-query` creates bare `&http.Client{}` in `atlas_proxy.go`, `service.go`, `rejected_handlers.go`, `prefetch_store.go`, and `audit_clickhouse.go`. `doctor-sentinel` does not set that env var; verify whether auto-instrumentation applies or explicit `otelhttp` is needed.
  - Atlas `telemetry.Init` sets providers but not `otel.SetTextMapPropagator`; HTTP handler and gateway proxy outbound transport instrumentation must be verified/added.
  - LB Edge `lb/internal/telemetry.Setup` already initializes trace/metric/log providers and propagator in edge/proxy/registry/k8s-agent; missing HTTP/gRPC handler/transport wrapping is the actual gap.
  - Doctor Rules and OnCall already call `telemetry.Setup`; they still need HTTP handler/transport wrapping. Doctor Sentinel needs telemetry setup + handler wrapping.
  - Agent/FastAPI instrumented; add HTTPX outbound instrumentation (`HTTPXClientInstrumentor`) and verify Nightwatch propagation/WS spans.
  - Guardian and Agent outbound HTTP clients need wrapping; ingress `traceparent`/`baggage` pass-through must be verified for nginx and Traefik.
- **k6 is not installed** in this environment yet; `mcp-k6`/`k6 x mcp` is available from Grafana but not configured. `e2e/` has no load tests yet.
- **Existing performance harness (`perf/` sibling repo):** native Go loadgens (`monofs-loadgen`, `doctor-loadgen`) run from an in-cluster pod pinned off worker nodes with historical baselines:
  - MonoFS read ~11k–15k ops/s, metadata ~43k–56k ops/s, ingest ~284 batches/s, LB read ~14k ops/s.
  - Doctor query knee ~500–1,000 RPS; after singleflight fixes ~1,000 RPS p95 22ms, ~1,888 RPS p95 54ms at 2,000 RPS target; varied queries ~716 RPS p95 187ms.
  - Doctor ingest accepted ~44k records/s at 50k target, p95 ~211ms.
  - Agent `/api/health` improved from 55 RPS to ~499 RPS after health caching; `/api/ready` remains LLM/readiness dependent.
  - **Data caveat:** stale/missing `guardian/*/.state/*` blobs cause fetcher retry storms and fake p99 spikes; use a clean materialized dataset for authoritative runs. Treat historical ClickHouse/Valkey notes as calibration hints and identify whether the target deployment uses MonoFS log-engine or optional ClickHouse/span-engine.

### 1.4 Test environment prerequisites

- **Cluster:** `./bin/strata up` (kind/k3d) with ingress hosts mapped for `guardian`, `doctor`, `monofs`, `kestrel`, `atlas`, `atlas-gateway`, `grafana`, `prometheus`, `authentik` as applicable. `strata up` enables Atlas defaults and deploys legacy observability.
- **Optional surfaces:**
  - Forge: local `forge ui` binary built from workspace, served on loopback port with temp git repo; not part of the Helm release.
  - Hub: static site/`/demo/` served locally; contact form requires Pages Function/worker or local mock implementing `POST /api/contact` validation/status codes. Skip with clear reason when only static site is served.
  - Nightwatch direct API: verify separate Nightwatch deployment vs Agent-proxied Nightwatch before testing direct `API-NW-*`.
- **Credentials/token sources:**
  - Local dev: `.strata/dev.env` and/or Kubernetes `strata-secrets`; read tokens into process env without logging.
  - Known Helm keys include `MONOFS_TOKEN`, `DOCTOR_INGEST_AUTH_TOKEN`, `AGENT_API_TOKEN`, `ATLAS_TOKEN`, `VALKEY_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`, `LB_REGISTRY_TOKEN`, `LB_OIDC_*`. Verify keys exist before relying on them; break-glass (`DOCTOR_BREAK_GLASS_TOKEN`) and Forge (`X-Forge-Token`) may need explicit configuration.
  - Resolve `STRATA_E2E_*` aliases consistently; fail fast with actionable errors when required tokens/accounts are absent instead of silently skipping P0 coverage.
- **OIDC browser credentials:** Authentik admin (`akadmin` / bootstrap password) plus maintainer/viewer/no-partition test users needed by the RBAC matrix; seed idempotently or validate.
- **Clean data baseline:** materialized MonoFS dataset; stale/missing `.state` blobs cause retries and fake p99 spikes. Warm caches deliberately and reset state between baseline runs.
- **Tools:** Node 22, Chromium for Playwright, pinned `k6`, optional k6 MCP server (`k6 x mcp`/`mcp-k6`/`docker run --rm -i grafana/mcp-k6`).

---

## 2. Architecture & Proposed Repository Layout

| Layer | Runner / Stack | Source of Truth | Primary Goal |
|---|---|---|---|
| **L1 — API Contract & Security** | Node fetch / Playwright `APIRequestContext` + OpenAPI 3.1 manifests | `API_CATALOG.md` (428 API IDs, 75 `JRN-API-*`) | Endpoint contracts, auth/RBAC, 404 partition hiding, CAS/ETag, bounds, error envelopes, WS/SSE/gRPC contracts |
| **L2 — UI Functional & Journeys** | Playwright (`e2e/ui/run.mjs`) | `UI_ELEMENTS_CATALOG.md` | All product surfaces (Guardian, Forge, Doctor SPA + Classic Query UI, Agent, MonoFS, Kestrel, LB Edge, Atlas, Hub, shared design system), `ALT-01..67`, UI `JRN-*`, themes, a11y, mobile |
| **L3 — Observability Canary** | Trace-propagation verifier | OTel Collector + Doctor + Grafana | Verify `traceparent` flows hop-to-hop and traces/metrics/logs correlate before load tests run |
| **L4 — Open-Model Load & Bottleneck Discovery** | **k6** (scaffolded via `mcp-k6` from OpenAPI) + existing Go gRPC/OTLP loadgens | OpenAPI manifests + critical paths | Arrival-rate p99 knee-finding, trace-correlated tail-latency root cause, CPU throttling & `pprof` lock/alloc attribution |

Keep existing `make e2e-ui` intact while organizing suites under the repository root:

```text
e2e/
├── schemas/                     # Single source of truth: OpenAPI 3.1 + x-strata-* extensions (API contracts + mcp-k6)
│   ├── guardian.openapi.yaml
│   ├── forge.openapi.yaml
│   ├── doctor.openapi.yaml      # query + sentinel + incidents + oncall + ruler + ingest + alertmanager
│   ├── flags.openapi.yaml       # standalone strata-flags /v1/*
│   ├── monofs.openapi.yaml
│   ├── kestrel.openapi.yaml
│   ├── lb-edge.openapi.yaml
│   ├── atlas.openapi.yaml       # atlasd + atlas-gateway
│   ├── agent.openapi.json       # exported from FastAPI /openapi.json
│   ├── nightwatch.openapi.json  # direct Nightwatch API (if deployed)
│   ├── hub.openapi.yaml
│   ├── websocket-sse-contracts.yaml # Agent WS, flags SSE, Atlas Gateway SSE, gRPC notes
│   └── scripts/verify-routes.mjs    # scoped route-manifest/live drift checks
├── ui/                          # Existing Playwright harness (extended)
│   ├── run.mjs
│   ├── lib/
│   │   ├── config.mjs           # + agent, lbEdge, forge, hub, grafana, prometheus URLs; modes/tags
│   │   ├── auth.mjs             # + multi-persona sessions & token fixtures with env resolution
│   │   ├── harness.mjs          # + per-request traceparent, pollUntil, cleanup registry
│   │   ├── fixtures.mjs         # NEW: API seeding/teardown helpers (e2e-<runId> prefix)
│   │   ├── selectors.mjs        # NEW: shared ARIA/ID locators per product
│   │   ├── report.mjs           # + trace_id deep links to Doctor /#/traces?trace_id=...
│   │   └── ai.mjs
│   └── suites/
│       ├── index.mjs
│       ├── platform.mjs         # auth/CSRF/health/identity parity across products
│       ├── guardian.mjs         # expanded: Builder, Sets, Rollouts, Flags, Traffic, Runbooks, SupplyChain, Adopt/Scan
│       ├── forge.mjs            # NEW (opt-in local forge ui): 8 tabs
│       ├── doctor.mjs           # expanded: 30 routes (22 sidebar), Alerts, SLOs, Incidents, On-Call, Dashboards, Telemetry, Rules
│       ├── doctor-classic.mjs   # NEW: Classic Query UI 7 tabs
│       ├── monofs.mjs           # expanded: Ingest, Whitelist, Search, Indexer, Pipelines, Fetchers, Registry
│       ├── kestrel.mjs          # expanded: Onboarding, Track, Review, Decisions, Checks, Evidence, On-Call Sync
│       ├── agent.mjs            # NEW: AuthGate, Landing, Chat/WS, Approvals, Nightwatch, Skills, Settings, Embed
│       ├── atlas.mjs            # expanded: Pools, Freeze/Drain, Simulate, Keys, Gateway limits
│       ├── lb-edge.mjs          # NEW: 4 views, filters, sparkline, drain/restore modal, flash/notice/error
│       ├── hub.mjs              # NEW (opt-in when hub URL set): landing, contact form, /demo/
│       ├── journeys-alerts.mjs  # NEW: cross-product JRN-ALERT-01..17
│       ├── journeys-ops.mjs     # NEW: Deploy, Ingest, SLO, On-Call, Dashboards, Security, Collaboration
│       └── design-a11y.mjs      # NEW: JRN-THEME-01, JRN-A11Y-01, JRN-EMPTY-01, ALT-* representation
├── api/                         # Browserless API contract, RBAC, CAS, negative-bounds runner
│   ├── run.mjs
│   ├── journeys/                # JRN-API-* flows (all 75 mapped via schemas/ + coverage map)
│   └── suites/{platform,guardian,forge,doctor,sentinel,incidents,oncall,ruler,ingest,alertmanager,agent,monofs,kestrel,lb-edge,atlas,hub,flags}.mjs
├── observability/               # L3 trace-propagation & telemetry correlation self-test
│   ├── verify-otel.mjs
│   └── trace-matrix.yaml
├── coverage/
│   ├── map.yaml                 # catalog ID -> test/waiver/owner/review date
│   └── report.mjs
└── load/                        # L4 k6 + OTel + pprof load testing suite
    ├── mcp/                     # example editor MCP config / prompts (no k6 workspace config file)
    ├── lib/{config,otel,auth,http,thresholds,profiles,summary}.js
    ├── scenarios/{smoke,guardian,doctor-query,doctor-alerting,monofs-http,agent-ws,kestrel,atlas-gateway,lb-edge,composite,fault}.js
    ├── scripts/{run-load.sh,capture-pprof.sh,correlate.mjs}
    ├── k8s/{k6-job.yaml,otel-load-overlay.yaml}
    └── results/                 # gitignored, local-only: per-run artifacts + baseline metadata
```

---

## 3. Phase 0 — Observability & Trace-Propagation Readiness (Prerequisite)

### 3.1 Current deployment topology (verified)

Telemetry path: k6/service spans → OTel Collector `otel-collector.otel:4317/4318` → `doctor-ingest` (`MonoFSWriter` gRPC/WAL) → MonoFS log-engine → Doctor query Tempo-compatible APIs → Grafana `Doctor Traces` / Doctor UI `/#/traces`. k6 metrics → load-test Prometheus (after configuration) → Grafana datasource.

- Grafana datasources currently point at **Doctor**, not at the legacy Prometheus service.
- Legacy Prometheus scrapes at 30s and has no remote-write receiver/native histograms.
- There is no separate Jaeger/Tempo service; Grafana's Tempo-type datasource is Doctor.

### 3.2 Current codebase OTel propagation audit

| Service | Incoming `traceparent` | Sampler | Outbound propagation | Gaps to fix |
|---|---|---|---|---|
| **Guardian** (`guardiand`, `internal/telemetry`) | Yes (`otelhttp`) | `ParentBased(AlwaysSample)` | Yes (`otelgrpc` to MonoFS; W3C/Baggage propagator) | Wrap shared outbound HTTP clients (traffic/LB Edge, flags, rollout/Doctor, observed, notify, probes, runbooks, etc. currently bare `&http.Client`/`tlsconfig` helpers) with `otelhttp.NewTransport`. Add gated localhost-only `/debug/pprof/*` (no public exposure); verify `/metrics` scrape target. |
| **Doctor Query** (`doctor-query`) | Yes (`otelhttp`); Helm sets `OTEL_GO_DISABLED_INSTRUMENTATIONS=nethttp,grpc` | `ParentBased(AlwaysSample)` | Partial (`otelgrpc` to MonoFS log-engine only); W3C + X-Ray `BridgePropagator` exists | Wrap bare HTTP clients/constructors (`atlas_proxy.go`, `service.go` `guardianClient`, `rejected_handlers.go`, `prefetch_store.go`, `audit_clickhouse.go`, etc.) with `otelhttp.NewTransport(http.DefaultTransport)` and verify bridge propagator use. Public `/debug/pprof/` intentionally returns 404; use separate localhost debug listener for profiling. |
| **Doctor Ingest** (`doctor-ingest`) | Yes (`otelhttp` + `otelgrpc`); Helm disables nethttp/grpc auto-instrumentation | `ParentBased(AlwaysSample)` | MonoFS log-engine gRPC (`MonoFSWriter`); WAL fsync | Add child spans around **WAL fsync** and **MonoFS log-engine gRPC writes**; not ClickHouse by default (only optional audit path if enabled). Existing debug pprof listener: port-forward only. |
| **Doctor Sentinel / Incidents / Rules / On-Call / Status** | Sentinel: no; Rules/OnCall call `telemetry.Setup`; Status verify; Sentinel lacks `OTEL_GO_DISABLED_INSTRUMENTATIONS` | Verify per binary | Partial/No HTTP instrumentation | Wire `telemetry.Setup` (Sentinel if missing) + `otelhttp.NewHandler` around HTTP servers and `otelhttp.NewTransport` around outbound clients so `doctor-query → sentinel/rules/oncall/status` stays one trace. |
| **MonoFS** (`monofs-router`, `monofs-server`, `monofs-search`, `monofs-fetcher`) | Router yes (`otelhttp` + `otelgrpc`); all four Helm deployments set `OTEL_SDK_DISABLED=true` for loop safety | `ParentBased(AlwaysSample)` when enabled | Yes via `otelgrpc`/HTTP when enabled | Keep storage/router OTel disabled by default to avoid feedback loop; `monofs-server` has `telemetry.NewGRPCServerStatsHandler()` available; verify peer-merge HTTP transport if enabled. Depend on Prometheus metrics (`monofs_server_*`, `kvs_*`, `monofs_router_grpc_duration_seconds`) for storage-hop visibility; re-enable only after loop-safety check across ingest/KVS/blob/HTTP paths. Pprof: router exposed; server/fetcher/search only with `MONOFS_DIAGNOSTICS_PPROF=true`. |
| **Agent + Nightwatch** | Yes (`FastAPIInstrumentor` when `OTEL_ENABLED`) | Verify Python SDK sampler | Verify (`httpx` outbound not covered by FastAPI instrumentation) | Enable `HTTPXClientInstrumentor().instrument()` so Agent → Nightwatch/Guardian/Doctor calls propagate `traceparent`; add WebSocket span per chat turn; verify Nightwatch direct service telemetry. |
| **Atlas + Atlas Gateway** | No HTTP handler instrumentation | `telemetry.Init` provider (no explicit sampler) | No propagator setup/HTTP transport instrumentation | **Critical:** set `otel.SetTextMapPropagator(propagation.NewCompositeTextMapPropagator(propagation.TraceContext{}, propagation.Baggage{}))`; wrap `atlasd` & `atlas-gateway` servers with `otelhttp.NewHandler`; wrap gateway proxy with `otelhttp.NewTransport`. Verify pprof/metrics/debug exposure (none found). |
| **LB Edge** (`lb/cmd/{edge,proxy,registry,k8s-agent}`, `lb/internal/telemetry`) | No HTTP handler instrumentation | `ParentBased(AlwaysSample)` (`lbtelemetry.Setup` initializes trace/metric/log providers + propagator) | Partial/No HTTP wrapping | `lbtelemetry.Setup` already called; wrap registry `HTTPServicesHandlerWithOptions`, edge/proxy handlers, and outbound/gRPC transports with `otelhttp`/`otelgrpc`. Verify metrics endpoints (`:19090`, proxy `:9090`, registry `:5001` diagnostics). |
| **Kestrel** (`kestrel/internal/api/server.go`) | No | — | No | Add OTel SDK init + W3C propagator + Helm env (`OTEL_SERVICE_NAME`, resource attributes, collector/ingest endpoint) + `otelhttp.NewHandler` around `Server.Handler()` + spans for SQLite queries/transactions and ledger writes. Gated debug listener only. |
| **OTel Collector** (`40-otel-collector.yaml`) | OTLP 4317/4318 → `doctor-ingest` | Pass-through | Exports to Doctor | Default limits/`memory_limiter` will drop spans under heavy load; add load-test values overlay (`2 CPU / 2Gi`) via Helm/Guardian-approved path and expose queue/drop metrics (`:8888`) in Grafana. |
| **Cross-service span attributes (`k6.run_id`, `k6.scenario`)** | — | — | `baggage` extracted to `context.Context` only | Standard Go/Python OTel SDKs do *not* copy W3C `baggage` onto span attributes automatically. Wire a lightweight baggage/header-to-span-attribute `SpanProcessor` (Go + Python) or OTel Collector processor copying `k6.run_id` and `k6.scenario` (from `baggage` or `X-K6-Run-Id`/`X-K6-Scenario`) onto spans so Doctor/Grafana filtering works. |

**pProf/debug availability & safety**

| Target | Current availability | Action / guardrail |
|---|---|---|
| `doctor-ingest` | Existing debug pprof listener | Port-forward/loopback only |
| `doctor-query` | Public `/debug/pprof/` returns 404 by design | Add/verify separate localhost debug listener for capture; never expose via ingress |
| `monofs-router` | `/debug/pprof/*` exposed | Gate/authorize; port-forward preferred |
| `monofs-server`/`fetcher`/`search` | Only when `MONOFS_DIAGNOSTICS_PPROF=true` on diagnostics port | Opt-in per load run; restore env after |
| `guardiand`/`atlasd`/`atlas-gateway`/`kestrel`/`lb-*` | None found | Add gated localhost-only debug listeners in Phase 0 if profiling needed |

### 3.3 Observability deployment setup for load correlation

1. **k6 metrics to Prometheus:**
   - Enable remote-write receiver on legacy Prometheus (`--web.enable-remote-write-receiver`, restricted to cluster/port-forward/basic auth; do not expose publicly) and native histograms (`--enable-feature=native-histograms`, verifying Prometheus version/config) via Helm values or `guardianctl partition push` + `reconcile` on the `legacy-observability` partition (never `kubectl patch`, which Guardian `reconciliation.mode: auto` reverts).
   - Add Prometheus as a Grafana datasource in addition to Doctor datasources (similarly via `legacy-observability` partition/Helm config).
   - Run k6 with `-o experimental-prometheus-rw`, `K6_PROMETHEUS_RW_SERVER_URL`, `K6_PROMETHEUS_RW_TREND_STATS=p(95),p(99),max`, optionally `K6_PROMETHEUS_RW_TREND_AS_NATIVE_HISTOGRAM=true`. Add wide `testid` per run.
   - **Exemplar caveat:** k6 `experimental-prometheus-rw` does not document automatic trace-ID exemplar export. Do not gate on clickable exemplars; correlate via `slow-traces.ndjson` + time window + trace lookup, or evaluate k6 `experimental-opentelemetry` output (metrics only; not automatic request trace export) separately.
   - Use 5–10s scrape interval during load windows (via `legacy-observability` partition config); ensure services, OTel Collector `:8888`, loadgen, and kubelet/cAdvisor are scraped.
2. **k6 trace path:** k6-generated W3C `traceparent` + `baggage`/headers → service spans → OTel Collector → Doctor ingest → Doctor trace store → Doctor UI/Grafana Doctor Traces.
3. **Correlation tool:** `e2e/load/scripts/correlate.mjs` joins k6 summary/slow-trace logs, Prometheus windows, and Doctor trace lookups.
4. **Results:** `e2e/load/results/<timestamp>-<scenario>/` (gitignored/local-only) contains summaries, slow traces, pprof profiles, `bottleneck-report.md`, and baseline metadata.

### 3.4 L3 Observability Self-Test (`e2e/observability/verify-otel.mjs`)

Run before every load test (and in CI):

1. Generate a unique W3C `traceparent: 00-<32hex>-<16hex>-01` and `X-K6-Run-Id`/`baggage` per OTel-instrumented cluster service ingress (`guardian`, `doctor`, `monofs`, `agent`, `kestrel`, `lb-edge`, `atlas`, `atlas-gateway`; excludes non-OTel surfaces `forge` and `hub`).
2. Send a representative multi-hop request (e.g., `doctor-query → sentinel`, `doctor-query → atlas`, `guardian → monofs-router → monofs-server`, `agent → nightwatch`) with required auth headers.
3. Poll Doctor trace API (`GET /v1/traces/{traceId}` and Tempo alias `GET /api/traces/{id}`) with bounded backoff up to a configurable timeout (default 15s).
4. Assert:
   - Service server span shares injected `trace_id`, has parent span ID matching injected k6 span ID (or documented ingress intermediary), and carries the `k6.run_id` span attribute; no orphaned new root spans.
   - Expected downstream hop spans exist under the same `trace_id` per `trace-matrix.yaml`; fail with the exact broken hop.
   - Grafana Doctor Traces/Tempo and Prometheus datasources are reachable with configured credentials and return same trace/metrics; use authenticated Grafana API/datasource proxy URLs.
   - Malformed/unsampled `traceparent` handling matches documented propagation contract.
5. Record trace IDs/links using corrected Doctor UI deep link:
   `http://doctor.<domain>/#/traces?trace_id=<urlencoded-trace-id>`.

---

## 4. Functional Testing Plan

### 4.1 Principles & catalog traceability gate

Every test declares machine-readable metadata:

```js
{
  name: "...",
  catalog: ["API-GRD-21", "JRN-DEP-01"], // stable catalog IDs
  priority: "P0",                          // P0 | P1 | P2
  mutation: true,                          // default false; requires mutate/full mode
  app: "guardian",
  timeout: 45000,
}
```

- `e2e/coverage/map.yaml` maps every catalog ID to tests or explicit waiver (`reason`, `owner`, `reviewBy`); no blanket per-product waivers for P0.
- `e2e/coverage/report.mjs` parses both catalogs and test metadata, emitting covered/partial/uncovered/waived counts and machine-readable JSON. CI fails on uncovered/unwaived P0 IDs or catalog drift.
- Priorities: **P0** auth/security walls, health/readiness, core read surfaces, alert lifecycle, deployment read/reconcile, telemetry read, all NAV contracts; **P1** CRUD/write flows, configuration editors, SLO/on-call/incident/dashboard workflows, collaboration, Agent, Forge, LB, Atlas, MonoFS operator actions; **P2** secondary visual variants, rare validations, Hub demos, exhaustive style permutations.
- Modes: `readonly` (default safe), `mutate` (ephemeral fixtures, cleanup/restore), `full` (all). Profiles via runner flags (`smoke`, `full`, `nightly`) / tags.
- Safety: read-only by default; writes only with explicit `--include-writes` / `STRATA_E2E_INCLUDE_WRITES=1`; unique prefix `e2e-<shortRunId>`; cleanup in `finally`; artifacts local-only.

### 4.2 Harness & framework enhancements (`e2e/ui/lib/`)

1. **Expand `config.mjs` & `auth.mjs`**
   - Add app URLs: `agent` (`http://agent.<domain>`), `lbEdge` (`http://lb-edge.<domain>` or port-forward), `forge` (`STRATA_E2E_FORGE_URL`), `hub` (`STRATA_E2E_HUB_URL`), `grafana` (`http://grafana.<domain>`), `prometheus` (`http://prometheus.<domain>`). Optional surfaces skip with clear reason in report.
   - Add `--mode readonly|mutate|full` (keep `STRATA_E2E_INCLUDE_WRITES=1` alias), `--tag smoke|alerts|deploy|ingest|slo|rbac|a11y`, `--catalog ID[,ID]`, `--list-json`, `--fail-on-unmapped`.
   - Multi-persona auth fixtures with env/token resolution:
     - `admin`: Authentik admin browser `storageState` + configured app tokens (validate env/secret presence; do not assume break-glass/Forge/LB tokens exist by default).
     - `maintainer` / `viewer` / `no-partition`: seeded users for capability gating, 403, Doctor intentional 404 hiding.
     - `anonymous`: clean context verifying SSO redirects/401/403.
     - `machine`: M2M/internal/service tokens (Guardian M2M, LB service token, Forge token, Agent bearer, Atlas scopes, Doctor break-glass when configured).
   - Auto-inject `Origin`/`Referer` for cookie-auth Guardian/Doctor mutations (`API_CATALOG.md §14 item 3`) and support wrong-origin negative tests.
2. **Deterministic polling, cleanup registry & trace links (`harness.mjs`, `fixtures.mjs`)**
   - Add `ctx.poll(fn, { timeoutMs, intervalMs, label })` with bounded backoff for async paths (rule eval, alerts, incidents, Guardian reconcile/scan, MonoFS ingest/search rebuild, Nightwatch investigations).
   - Add `ctx.defer(cleanupFn)` (LIFO in `finally`, even on failure) and restore state: Guardian partitions/sets/display profiles/pushers/repos/scans/runbooks/waivers; Doctor dashboards/rules/silences/acks/routing/sources/SLOs/alert sets/incidents/on-call schedules/overrides/escalations; MonoFS whitelist/access toggles/pipelines/merge requests; Kestrel projects/issues/reviews/checks/links/comments; Agent sessions/skills/settings; LB drains; Atlas keys/pool drain/freeze; Forge temp repo/files. Add `e2e-cleanup` sweep for aborted runs.
   - Inject W3C `traceparent` on target API requests (via `context.request` headers or `context.route` for selected requests; avoid one global `setExtraHTTPHeaders` labeling every static asset with the same trace). Record trace IDs in `report.json` and render clickable **`Open trace in Doctor`** links using `#/traces?trace_id=<urlencoded-id>`.
   - Support expected 4xx per test (`allowedClientStatuses`/`expectedStatuses`) so negative/auth tests assert documented envelopes without tripping generic hygiene checks; still fail unexpected console/page errors and 5xx.
3. **Pre-test UI/testability fixes (from `UI_ELEMENTS_CATALOG.md §6`)**
   - Fix Guardian toast class mismatch (`toast-<type>` in `guardian/internal/ui/static-src/utils.ts` vs `.toast.success/.error` in `static-src/main.css`; add `.toast.toast-info`).
   - Add `role="dialog" aria-modal="true" aria-label="..."` to Doctor Broadcast/Silence modals and `aria-label` to icon-only close/delete buttons in Doctor Alerts and MonoFS `ToastContainer`/tables.
   - Fix legacy E2E drift (`API_CATALOG.md §14 item 8`): Doctor `/v1/ui/config` instead of `/api/config`; MonoFS `/health` vs `/healthz` with documented ingress alias; document Doctor `/healthz` ingress auth.

### 4.3 UI & cross-product functional suite matrix

| Priority | Suite File | Mode | Catalog Coverage | Key Scenarios & Verifications |
|---|---|---|---|---|
| **P0** | `suites/platform.mjs` | `readonly` | `JRN-API-NAV-01..03`, health/identity §1.4 | Anonymous SSO wall across all UIs; unauth API 401/403/302; health/readiness: Guardian `/health`; Forge `/api/health` (when running); Doctor query `/healthz`, `/ready`, `/metrics` (scrape auth); Doctor Sentinel/Ruler/Ingest/OnCall/Status `/healthz` as deployed; Agent `/api/health`, `/api/ready`, `/api/agent`; Nightwatch direct `/healthz`, `/ready`, `/v1/health` if deployed; MonoFS `/health`, `/metrics`; Kestrel `/healthz`; LB Edge `/healthz`, `/ready`, `/metrics`, `/services`; Atlas `/healthz`, `/readyz`; Atlas Gateway `/healthz`, `/readyz`; Hub contact function (when running). Identity parity: `/api/me` Guardian/LB, `/api/auth/me` MonoFS, `/api/v1/me` Kestrel, `/v1/ui/user` Doctor, `/api/auth/status` Agent. CSRF cross-origin mutation rejection. |
| **P0** | `suites/guardian.mjs` | `readonly` + `mutate` | `GRD-01..17`, `ALT-01..13`, `JRN-DEP-01..02`, `JRN-INJ-03..05`, `JRN-SEC-01..03` | Overview & sets CRUD (`#setModal`), partition tabs (Summary/Topology zoom+edge toggles/Rollouts strategy+gate badges/Flags/History date+group filters), Diagnostics modal (`ALT-09`), Activity drawer (`ALT-11`), Refresh slider (`ALT-13`), Builder draft/problems/save/discard (`ALT-04/05`), Traffic LB drain/restore, Connections pusher/repo bindings, Adopt/Scan bundle preview, Runbooks run+approve/deny, Supply chain lookup+waiver. |
| **P0** | `suites/doctor.mjs` | `readonly` + `mutate` | `DOC-01..15`, `ALT-17..44`, `JRN-TEL-01..08`, `JRN-DASH-01..04`, `JRN-SLO-01..06`, `JRN-ONC-01..04`, `JRN-INC-01..04`, `JRN-ALERT-01..11` | All **30 routes** (22 sidebar entries): list pages + detail routes (`/#/slos/:id`, `/#/incidents/:id`, `/#/dashboards/:id`, `/#/partition/:name`, `/#/partition/:name/assets`, `/#/partition/:name/telemetry`, `/#/services/:name`, etc.); GlobalTimePicker, FederationStatusPill, DisplaySwitcher, AskDrawer, CommandPalette, InspectorDrawer, keyboard chords (`g d/l/t/m...`); Logs (LogQL, facets, severity pills, trace jump); Traces (waterfall, direct ID help modal); Metrics (PromQL, range/instant, expand modal, rejected metrics); SQL console (3 datasets, `Ctrl+Enter`, invalid SQL error); Services APM, Errors status updates, Profiles flamegraph, RUM, Backups, Quota, Cache, Federation pager/banners, Probes; Recording Rules YAML CRUD; Dashboards CRUD + widget editor + JSON/YAML import/export + `If-Match` conflict; Alerts 7 tabs/rule editor/modals (detail in journeys). |
| **P0** | `suites/journeys-alerts.mjs` | `mutate` | `JRN-ALERT-01..17`, `JRN-API-ALERT-01..08`, `ALT-17..32` | Flagship alerting lifecycle: Guided & PromQL/Logs/Traces rule preview (`vector(1) > 0`) → test → save → verify firing row in `/#/alerts` & `/#/alerts/inventory`; Ack/Unack + Silence modal (instance/rule/service + negative partition-scope 403); Subspace broadcast → preview → resolve; Destination modal (webhook/Kestrel presets) + routing drag/drop + delivery log failure inspection; Source policies (AWS/GCP/Guardian locked-drift); Alert-set → auto-opened Incident → Ack/Mitigate (409 without override)/Resolve/Reopen/Note → Postmortem Analyze/Save/Publish; Triage sparkle → Agent session deep link; Kestrel outbox issue creation. Check `/v1/alerts/capabilities` before gated assertions. |
| **P1** | `suites/monofs.mjs` | `readonly` + `mutate` | MonoFS 16 routes, `ALT-52..55`, `JRN-MFS-01..06`, `JRN-INJ-01..02`, `JRN-INJ-07`, `JRN-DEP-04` | All 16 Vue routes; Ingest (Git/Local/Upload + `DirBrowser` + error toasts); Clients whitelist add/toggle/remove (`ALT-52`); Repositories filter/check/rebalance; Search (regex/case/file pattern/file viewer); Indexer rebuild; Pipelines run + help drawer; Bazel adoption; MetaStores/Replication failovers; Fetchers storage objects + pagination; Registry accordion; Span engine; Performance/pprof; API-only injection verification (seed via API, verify UI). |
| **P1** | `suites/kestrel.mjs` | `readonly` + `mutate` | `KES-01..10`, `ALT-56..60`, `JRN-COL-01..04`, `JRN-ONC-03` | Onboarding/project create/switch; Inbox all-clear vs populated; Track segmented states/filters + New issue modal + detail properties/labels/evidence/comments; Review board + New review + Checks upsert + Approve/Request changes/Reject decision notice (`ALT-57`); On-call sidebar sync; Top error banner dismiss (`ALT-56`); Command palette. |
| **P1** | `suites/agent.mjs` | `readonly` + `mutate` | `AGT-01..14`, `ALT-45..51`, `JRN-AGT-01..05`, `JRN-DEP-06` | AuthGate (anonymous/skip); Landing + ShiftHandover + NightwatchBanner; Mission Control; Chat streaming via `/ws/chat` + session rename/delete + persona switch + ApprovalCard approve/reject + VerdictCard + error `role=alert` + `/embed/ask`; Nightwatch filters/evidence jump/reinvestigate/Steve handoff; Skills presets/validate/save/readonly-403/test sandbox; Settings save & harness reset. Use local/mocked LLM for deterministic tests. |
| **P1** | `suites/atlas.mjs` | `readonly` + `mutate` | `JRN-ATL-01..03`, `JRN-DEP-05`, `API-ATL-*`, `API-ATLGW-*` | Doctor `/#/atlas` UI + direct `atlasd`: Pools/Workloads/Plans/Decisions epoch lookup; Freeze/Unfreeze; Pool Drain (TTL)/Restore; Simulation form (`PlanDetail`); Virtual key create/revoke; CAS `If-Match` 409; Atlas Gateway error envelopes (`401 missing/invalid`, `403 model_not_allowed`, `429 rate/budget/concurrency`, `503 no_capacity_pool`, SSE with controlled upstream). |
| **P1** | `suites/lb-edge.mjs` | `readonly` + `mutate` | `LBE`, `ALT-61..64`, `JRN-LBE-01..03`, `API-LBE-*` | 4 views (Routes/Upstreams/Connections/Failover); search/account/health filters; expanded backend rows; connection sparkline; Drain modal (`#lbDrainModal` reason/TTL datalist, Esc/backdrop, confirm → `#lbFlash`) + Restore confirm + persisted drain clear; registry-only `#lbNotice`; control-group 403. |
| **P2** | `suites/forge.mjs` | `mutate` (ephemeral temp repo) | `FRG-01..09`, `ALT-14..16`, `JRN-FRG-01..05`, `JRN-INJ-06`, `JRN-DEP-03` | Opt-in when `STRATA_E2E_FORGE_URL` set. Harness/helper builds/launches local `forge ui` against initialized temp git repo with loopback port, token, teardown; `X-Forge-Token` 401 & cross-origin 403; New partition; Quota profile/enforcement; Values JSON preview; Assets (intent/asset/connect/probe/secret); Access YAML validation; Alerts suggest/write/409 overwrite; Validate diagnostics; Submit dry-run vs confirm; Status proposals; theme menu. |
| **P2** | `suites/doctor-classic.mjs` | `readonly` + `mutate` | Doctor Classic Query UI 7 tabs, `JRN-NAV-09`, `JRN-TEL-08` | Classic Query UI (`doctor/internal/query/ui/index.html`): dashboard, traces, logs, metrics, topology, events, health forms, status pills, results, raw JSON `<details>`, empty/error/loading states. |
| **P2** | `suites/hub.mjs` | `readonly` + `mutate` | `HUB`, `ALT-65..67`, `JRN-HUB-01..03` | Opt-in when `STRATA_E2E_HUB_URL` set. All 7 pages + 404; theme toggle + mobile menu (`strata-theme`); showcase/flow/code tabs + systems filters; Contact form (`elapsedMs >= 1500`, honeypot, validation errors, `#contactStatus`) against local Pages Function/worker or mock; `/demo/` console tabs, reset toast, guide overlay, simulated actions with zero console errors. |
| **P2** | `suites/design-a11y.mjs` | `readonly` | `JRN-THEME-01`, `JRN-A11Y-01`, `JRN-EMPTY-01`, `UI §1 & §4` | Shared apps cycle through 5 themes (`midnight`, `graphite`, `ocean`, `forest`, `daylight`) + system resolution + reload persistence; Forge `light/dark` (`forge.theme`) and Hub toggle (`strata-theme`); keyboard-only skip links, `Ctrl+K`, modal Esc/focus-trap; `page.route` interception for purely client-rendered loading/empty/error states; interaction/backend-driven `ALT-*` states triggered via real API/fixtures. Map every `ALT-*` to coverage/waiver. |

### 4.4 Dedicated API contract & negative test suite (`e2e/api/`)

Two runtime modes avoid an unrealistic single target:

- **`e2e-api-smoke` (read-only P0 subset, target <60s):** health/auth/identity contracts, read endpoints with seeded data, representative error envelopes, P0 route/schema drift.
- **`e2e-api` (full contract/negative/mutating matrix, minutes-scale, nightly/pre-merge):** all 428 API IDs (happy path, auth gates, validation, errors, CAS/ETag, limits, async polling, cleanup) and all 75 `JRN-API-*` journeys.

Requirements:

- **Endpoint manifests (single source in `e2e/schemas/*.openapi.yaml`):** cover every API ID across Guardian (84), Forge (19), Doctor query (59), Sentinel (42), Incidents (20), OnCall (11), Ingest (8), Ruler (7), Alertmanager (5), Agent (48), MonoFS (51), Kestrel (32), LB Edge (14), Atlas (23), Atlas Gateway (2), Hub (3), and standalone flags `API-GRD-79..84` directly via `x-strata-*` OpenAPI extensions (`x-strata-id`, `x-strata-roles`, `x-strata-mutation`, `x-strata-csrf`, `x-strata-fixtures`, `x-strata-limits`, `x-strata-async`, `x-strata-load-profile`, `x-strata-auth`) instead of maintaining separate `e2e/api/specs/` manifests. `e2e/api/` executes directly from `e2e/schemas/`.
- **Route-table/schema drift check:** `e2e/schemas/scripts/verify-routes.mjs` compares documented route lists against source/live routes from scoped manifests/exported lists per product (Guardian, MonoFS, Kestrel, Doctor query, plus generated/exported lists for other binaries). Fail on undocumented live routes or documented routes returning unexpected 404/405.
- **Authorization & tenant/partition isolation matrix:** verify viewer/maintainer/admin/machine-token roles across every product:
  - Doctor Sentinel returns `404` for inaccessible partitions and `403` for partition-wide silences without `alerts.silence.partition`.
  - MonoFS admin routes return `403` for non-admin; unknown `/api/*` returns JSON `404`, never SPA HTML.
  - Agent admin routes (`PUT /api/settings`, `PUT/DELETE /api/skills/{name}`, harness reset) reject non-admin with `403`; WS `/ws/chat` closes `1008` without valid auth and handles invalid JSON/empty message.
  - Kestrel project roles (`owner`/`maintainer`/`viewer`) enforce read/write boundaries and error envelope `{"error":{"code","message"}}`.
  - Forge token/origin; LB public exemptions + control-group 403; Atlas scopes/tenant/partition + CAS; Hub validation/honeypot/timing/size; Guardian CSRF Origin.
- **ETag/CAS/bounds negative matrix** (`API_CATALOG.md §14 items 6 and 10`; verify exact statuses):
  - `If-None-Match` → `304` (Guardian `/api/access/policy`, probes/observability where documented; MonoFS `/api/access/policy`).
  - Stale `If-Match`/`versionId` → `409` (Atlas PUT/DELETE, Doctor dashboards PUT, Guardian bundle expected version where applicable).
  - Limits: Doctor SQL `>32KiB` or `>7d` → `400/422`; SLO series `>90d`/`step <30s` → `400`; Logs `limit >1000`, Traces `limit >500`; Doctor range queries over 11,000 points rejected (`prometheus_compat.go` `maxPrometheusRangePoints = 11000`; assert observed status/body); Hub `>20KiB` → `413` and `elapsedMs <1500` → `400 too_fast`; Atlas Gateway body `>32MiB`.
- **WebSocket/SSE/gRPC contracts:** Agent `/ws/chat` (Node `ws` client), flags `/v1/flags/stream` SSE, Atlas Gateway SSE passthrough, Atlas `AtlasControl` gRPC via Go/`grpcurl` check if not already covered.
- **Fixtures/cleanup:** unique `e2e-<runId>` resources, cleanup registry, bounded async polling (no fixed sleeps); destructive tests gated by mutate/full mode.

### 4.5 Cross-product journeys (UI + API)

Implement journeys as orchestrated flows:

```text
seed via API/fixture (unique run prefix)
  → perform primary action via UI (or API where UI has no control, per catalog)
  → poll until expected async state (bounded)
  → verify UI state AND API state AND side effects
  → verify notifications/alerts/errors/a11y roles
  → cleanup/restore
```

Priority journey groups (IDs from both catalogs):

1. **Alert lifecycle (P0):** `JRN-ALERT-01..17`, `JRN-API-ALERT-01..08` — create rule (Guided/PromQL/Logs/Traces), preview fire, save, trigger/fire, verify Alerts UI/inventory/filter, ack/unack, silence/remove, subspace broadcast/resolve, routing destinations/save, sources/policies, delivery log, alert → incident lifecycle, triage to Agent, Guardian/MonoFS/Kestrel/LB/Forge/Hub alert UI flows.
2. **Deployments/rollouts (P0/P1):** `JRN-DEP-01..08`, `JRN-API-DEP-01..05` — Guardian bundle validate/save/reconcile, rollout pause/resume/approve/abort/history, Forge proposal dry-run/real, MonoFS pipelines/merge requests, Atlas plans/drain/freeze, Agent approval cards, Kestrel review deploy.
3. **Ingestion/authoring (P1):** `JRN-INJ-01..07`, `JRN-API-INJ-01..05` — MonoFS git/file ingest, fs browse, whitelist, Guardian scan/bundle/unmanaged associate/registry, Forge authoring, Doctor OTLP seeding → UI visibility, API-only injection verification.
4. **SLOs, on-call, incidents (P0/P1):** `JRN-SLO-01..06`, `JRN-ONC-01..04`, `JRN-INC-01..04`, `JRN-API-SLO-01..04`, `JRN-API-ONC-01..02`, `JRN-API-INC-01..03` — SLO CRUD/series bounds/suggestions/dismiss/detail charts/incidents; schedules/overrides/escalations/import; Kestrel on-call sync; alert-set CRUD/preview; ack/unack/mitigate override/resolve/reopen/notes; postmortem analyze/save/publish.
5. **Telemetry/dashboards (P0/P1):** `JRN-TEL-01..08`, `JRN-DASH-01..04`, `JRN-API-TEL-01..05`, `JRN-API-DASH-01..03` — logs/traces/metrics/sql/services/errors/profiles/rum/backups/quota/cache/federation/probes/classic query; dashboard CRUD/versions/If-Match/import/export/widgets/display profiles.
6. **Security/supply chain/registry/flags (P1):** `JRN-SEC-01..03`, `JRN-API-SEC-01..03` — supply-chain lookup/waivers/policy, runbooks queue/approve/deny/cancel, traffic/flags/sets/connections/display profiles.
7. **Collaboration (Kestrel) (P0/P1):** `JRN-COL-01..04`, `JRN-API-COL-01..03` — onboarding/projects, issues, reviews/checks/votes/decision, evidence links/comments, inbox/events/oncall/palette.
8. **Agent (P1):** `JRN-AGT-01..05`, `JRN-API-AGT-01..05` — auth/landing, chat + WS streaming/approvals/terminal, sessions/skills/settings, Nightwatch/proposals, Guardian/media/models; local/mock LLM for deterministic runs.
9. **MonoFS/Forge/LB/Atlas/Hub (P0 read/P1 write):** remaining `JRN-MFS-*`, `JRN-FRG-*`, `JRN-LBE-*`, `JRN-ATL-*`, `JRN-HUB-*` and matching API journeys.
10. **Navigation/theme/a11y/empty (P1/P2):** `JRN-NAV-01..09`, `JRN-THEME-01`, `JRN-A11Y-01`, `JRN-EMPTY-01`.

See `API_CATALOG.md` §11–§13 for exact step/assertion tables; tests carry journey IDs so coverage is automatic.

### 4.6 Negative, security, accessibility, and responsive coverage

- **AuthZ/permission matrix** across roles/scopes/tenants/partitions; assert denial status + error envelope + UI denied banner/disabled control.
- **CSRF/Origin** for cookie-auth mutations on Guardian/Doctor: wrong-origin 403 and no state change.
- **Partition isolation** (404 not 403 where catalog specifies) across Guardian, Doctor, Sentinel, MonoFS, Kestrel.
- **Input/limit/validation** from catalog §14: body sizes, time bounds, row limits, unknown methods/routes, invalid enums/cursors, malformed JSON/YAML, WebSocket malformed/unauth close 1008, Hub honeypot/min-time/oversize.
- **ETag/CAS/caching** (`304`, `409`, stale version, `X-Doctor-Partial`, cache headers, display bundle version) where documented.
- **Accessibility:** skip links, command palette keyboard flow, modal Esc/backdrop/close + dialog semantics where catalog requires fixes, accessible names on controls, tab/filter keyboard operation, ARIA snapshots on key pages. Optional axe-core check if dependency approved and scoped to P1 pages.
- **Themes/responsive:** all shared themes + system persistence; Forge light/dark and Hub toggle; mobile 390×844 and desktop 1440×900 per app; no horizontal overflow, broken images, stuck loading indicators, or blank pages (existing `checkLayout`).
- **Optional AI visual review** remains opt-in (`--ai-review`); not a release gate unless `--ai-strict` chosen.

---

## 5. Load Testing & Observability Plan

### 5.1 Objectives and questions to answer

For each service/workload, determine:

1. Throughput envelope at acceptable latency/error budget (open-model arrival-rate knee).
2. Which endpoint/workload degrades first, and how failure behaves (429/503/timeouts/queue saturation) under stress/spike/soak.
3. At a p99 spike, which hop (ingress/LB, service handler, outbound call, MonoFS router/node/fetcher/KVS, Doctor ingest buffer/WAL, query fan-out/cache, SQL/log storage) consumed tail latency.
4. Is the bottleneck CPU throttling, lock/mutex contention, GC/memory, queue backpressure, storage/fetch I/O, downstream timeout/retry, or load-generator saturation?
5. Did a change regress latency/throughput vs baseline, and did a fix improve it (A/B rerun)?

### 5.2 Open-model k6 rationale, architecture, and patterns

- **Eliminate coordinated omission:** use `constant-arrival-rate` and `ramping-arrival-rate` for HTTP/SSE. If a service stalls, k6 keeps firing at the configured arrival rate so p99/p99.9 spikes visibly. (For long-lived stateful WebSocket sessions like Agent `/ws/chat`, pair a REST arrival-rate executor with a `constant-vus`/`ramping-vus` WS executor.)
- **Monitor client saturation:** watch `dropped_iterations`/VU usage; starting heuristic `maxVUs >= targetRPS * max(expectedP99Seconds, expectedP99_9Seconds) * 1.5` plus headroom, verified by smoke/knee runs.
- **Pair with existing `perf/` Go loadgens:** `monofs-loadgen` (gRPC read/meta/ingest) and `doctor-loadgen` (OTLP gRPC ingest/query/HTTP) for high-volume wire-protocol background load while k6 drives HTTP/WS/SSE. Historical numbers are calibration hints only.

**Shared libraries**

- `lib/config.js`: env-driven base URLs, tokens/tenant/partition, profile/run ID, sampled rate, endpoints; fail fast on missing secrets.
- `lib/otel.js`: W3C traceparent/baggage generation and slow/error request trace logging.
- `lib/auth.js`: obtain/reuse credentials once in `setup()` (SSO cookie/bearer/token per product; avoid per-request login; refresh/service tokens for soak; `Origin`/`Referer` for cookie mutations).
- `lib/http.js` wrapper (or scenario helper): inject `traceparent` + `baggage` + auth/CSRF headers; bounded tags (`service`, `endpoint`, `method`, `scenario`, `status`, `testid`); custom trends/counters; check responses; emit rate-capped `SLOW_TRACE {...}` lines (via `lib/otel.js`, max ~5/sec per VU) for slow/error requests; never put `trace_id` in Prometheus labels.
- `lib/summary.js`: `handleSummary(data)` writes `summary.json` + `summary.md`; includes thresholds/top endpoints/run metadata.
- `lib/thresholds.js`, `lib/profiles.js`: per-service SLO budgets and open-model profile builders.

Example traceparent helper (W3C `00-<32hex>-<16hex>-<01|00>`):

```javascript
import crypto from 'k6/crypto';

function hex(bytes) {
  const view = new Uint8Array(crypto.randomBytes(bytes));
  view[0] = view[0] || 1; // avoid all-zero IDs
  return Array.from(view, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function newTraceParent(sampled = true) {
  const traceId = hex(16);
  const spanId = hex(8);
  return { traceId, spanId, header: `00-${traceId}-${spanId}-${sampled ? '01' : '00'}` };
}
```

Open-model scenario skeleton (no trailing `sleep` in arrival-rate iterations):

```javascript
export const options = {
  // CAUTION: discardResponseBodies: true breaks JSON body/envelope check(res, ...)
  // assertions unless overridden per-request with { responseType: 'text' }.
  discardResponseBodies: false,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  scenarios: {
    doctor_query_baseline: {
      executor: 'constant-arrival-rate',
      rate: 200, timeUnit: '1s', duration: '5m',
      preAllocatedVUs: 50, maxVUs: 300,
      gracefulStop: '30s',
      tags: { scenario: 'doctor_query_baseline', profile: __ENV.PROFILE || 'baseline' },
    },
  },
  thresholds: {
    'endpoint_duration{endpoint:doctor_query}': ['p(95)<150', 'p(99)<300'],
    checks: ['rate>0.99'],
    dropped_iterations: ['count==0'],
  },
};
```

### 5.3 `mcp-k6` + OpenAPI schema scaffolding workflow

1. **Generate OpenAPI 3.1 manifests (`e2e/schemas/`):**
   - Pull live JSON schemas from FastAPI (`agent /openapi.json`, Nightwatch `/openapi.json` when deployed).
   - Author concise specs for `guardian`, `forge`, `flags`, `doctor` (all services incl. alertmanager), `monofs`, `kestrel`, `lb-edge`, `atlas`/`atlas-gateway`, `hub`, tagging operations with `x-strata-load-profile` (read-heavy, write-heavy, fanout, streaming) and `x-strata-auth` (bearer, cookie, virtual-key).
   - Document WS/SSE/gRPC in `websocket-sse-contracts.yaml`.
2. **Connect `mcp-k6`:**
   - `mcp-k6` is an experimental stdio MCP server. With k6 installed, run `k6 x agent init opencode` (or `claude-code`, `cursor`, `vscode-copilot`, `codex-cli`, `cline`, `--all`) to register server/skills; alternatively add editor MCP config to run `k6 x mcp`/`mcp-k6`/`docker run --rm -i grafana/mcp-k6`. There is **no** `mcp-k6.config.json` workspace config file; keep example editor config/prompts in `e2e/load/mcp/` if helpful.
   - Use it to scaffold scenarios from OpenAPI operations with request payloads/checks, validate syntax/executor sizing, and run short local dry-runs (`validate_script` / ≤5m `run_script`) before full cluster runs; CI uses pinned k6 CLI.
3. **Standardize scaffolded scripts:** import `e2e/load/lib/{otel,auth,thresholds,profiles}.js`; review for open-model executor use (no trailing `sleep`), expected-4xx handling, low-cardinality tags, cleanup, and thresholds.

### 5.4 W3C `traceparent` context propagation & sampling

- **Header helper:** generates cryptographically random 16-byte trace ID/8-byte span ID via `k6/crypto.randomBytes` with nonzero checks; sets sampled flag (`01`/`00`) from `TRACE_SAMPLE_RATE` (smoke/verification/low-rate `1.0`; high-rate default e.g. `0.05–0.10`; targeted diagnostic windows `1.0`). Uses `ParentBased(AlwaysSample)` services; verify each instrumented service honors flags, and fix Phase 0 gaps.
- **Headers:**
  ```text
  traceparent: 00-<traceId>-<spanId>-<01|00>
  baggage: k6.run_id=<runId>,k6.scenario=<scenario>,k6.endpoint=<endpoint>
  X-K6-Run-Id: <runId>
  X-K6-Scenario: <scenario>
  ```
  Use W3C `baggage` for run metadata (and optionally syntactically valid `tracestate: k6=<encoded-value>`), not non-standard keys in `tracestate`. Add server-side span attribute/baggage hooks so traces filter by run/scenario.
- **Slow/error capture (`slow-traces.ndjson`):** k6 VUs cannot write arbitrary files to disk and `console.log()` writes to **stderr** through a single synchronized logger. `lib/otel.js` emits prefixed `SLOW_TRACE {...}` lines (`timestamp, scenario, endpoint, status, duration_ms, trace_id, sampled, doctor_url`) for `duration > TAIL_MS` or status `>=500`/`429` with a per-VU rate cap (e.g., max 5/sec so error storms don't choke k6), which `run-load.sh` extracts into `slow-traces.ndjson` (`2>&1 | awk ...`)—or capture via `--out json=...` filtered offline on focused runs. Record trace ID for sampled requests; metadata for unsampled; rerun focused 100%-sampled scenarios for guaranteed root-cause traces.
- **Metrics output:** `-o experimental-prometheus-rw` to load-test Prometheus (after receiver/Grafana datasource setup §3.3), `K6_PROMETHEUS_RW_TREND_STATS=p(95),p(99),max`, native histograms via `K6_PROMETHEUS_RW_TREND_AS_NATIVE_HISTOGRAM=true` where supported; wide `testid` per run. Do not assume k6 exports Prometheus exemplars; correlate via `slow-traces.ndjson` + time window or evaluate experimental OTel metrics output separately.
- **Trace links:** `http://doctor.strata.local/#/traces?trace_id=<urlencoded-id>` (underscore) and Grafana Tempo datasource `/api/traces/<id>` via Doctor.
- **Avoid feedback loop:** high-rate traced tests against Doctor feed ingest/query back into itself. Cap `TRACE_SAMPLE_RATE=0.01` during `doctor-ingest`/`doctor-query` peak stress, apply `otel-load-overlay.yaml`, monitor collector/ingest buffers, and rerun focused slow windows at 100% sampling. MonoFS storage nodes stay on Prometheus metrics unless proven loop-safe.

### 5.5 Load profiles and thresholds

| Profile | Executor / pattern | Duration | Purpose | Threshold policy |
|---|---|---|---|---|
| `smoke` | 1 VU or low fixed rate per scenario (5–10 RPS), 100% traced | 30–60s | Verify auth/endpoints/contracts/trace flow before load | Assertions + zero unexpected 5xx; no latency SLO |
| `baseline` | `constant-arrival-rate` at calibrated target per scenario | 5–10m after warmup | Repeatable capacity/SLO signal, regression compare | Strict calibrated thresholds: error budget, p95/p99 per endpoint, checks, dropped iterations |
| `knee` | `ramping-arrival-rate` or stepped constant-rate stages | 10–20m | Find saturation point/degradation curve | Non-aborting measurement; report knee/throughput/latency curve |
| `stress` | Ramp beyond expected capacity to breaking point | 10–20m | Graceful failure/backpressure/recovery; find cliffs | Relaxed error thresholds during overload; no crash/restart loop; bounded recovery |
| `spike` | Steady baseline → burst 60s → recovery | 5–10m | Burst handling, cold caches/queues, recovery | Error budget during burst per test; post-burst latency returns to baseline |
| `soak` | Constant arrival ~60–80% knee | 30–60m regular; 2–4h nightly option | Memory/goroutine/token/queue leaks, degradation, WAL/compaction, expiry | Stable latency/error thresholds over final window; no continuous memory growth/restarts |
| `regression` | Fixed target matching stored baseline | 5–10m | CI/pre-release compare against baseline JSON (latency/throughput tolerance) | Per-metric tolerance (e.g. p99 +20%, throughput -10%, errors +0.5pp) or explicit failure |

**Threshold conventions**

- Record both client-side k6 (`http_req_duration`, custom endpoint trends) and server-side histograms; investigate divergence before blaming the service.
- Track `http_req_failed`, endpoint error rates, `checks`, `dropped_iterations`, iterations/request rates, response sizes.
- Handle expected 4xx explicitly (auth/CAS/validation negative tests) via checks/custom failure metrics or k6 expected-status configuration so intentional 4xx don't fail generic thresholds.
- For Doctor ingest, distinguish accepted `202` from rejected/backpressure `429`/`ResourceExhausted` per profile.
- Record resource guardrails: pod CPU throttling, memory working set/limits, restarts, OTel Collector queue/drop, Doctor ingest buffer/WAL metrics, MonoFS fetcher errors, loadgen CPU.
- Thresholds in scenario tables are initial hints; calibrate after baseline/knee runs against current deployment and clean dataset. Store baselines with commit/image/topology/dataset/profile metadata under `e2e/load/results/baselines/`.

### 5.6 Scenario catalog

| Scenario (`e2e/load/scenarios/`) | Target endpoints & mix | Primary bottlenecks / hypotheses | Initial SLO gate (calibrate after baseline) |
|---|---|---|---|
| **`doctor-query.js`** | 40% `/api/v1/query` & `query_range` (50% shared dashboard queries for singleflight; 50% randomized label/window queries), 25% `/v1/logs/search` & Loki `query_range`, 20% `/v1/traces/recent` & `/{id}`, 10% `POST /v1/sql/query`, 5% `/v1/services/discover` | PromQL parse/plan overhead, inflight admission/singleflight, DuckDB/log-engine fan-out tail latency, Valkey L2 hit/miss | Cached p99 hint <80ms; uncached PromQL/Loki p99 <400ms; SQL p99 <1.5s; 5xx <0.1% |
| **`doctor-alerting.js`** | Concurrent `/v1/alerts`, `/v1/alerts/inventory`, `/v1/slos/{id}/series`, `/v1/incidents` reads + periodic rule preview/eval + paired with `doctor-loadgen ingest` at 30k–50k rec/s | **Default:** ingest buffer/WAL → MonoFS log-engine gRPC writes; optional ClickHouse only if enabled; Sentinel rule-eval locks vs UI alert reads; incident fanout | Alerts API p99 hint <250ms; SLO series p99 <500ms; OTLP accepted/drop semantics per profile |
| **`guardian.js`** | 50% `/api/overview`, `/api/partitions/{p}`, `/api/partitions/{p}/topology`, 20% `/api/rollouts` & `/history`, 20% `/api/flags/evaluate`, 10% `POST /api/partitions/{p}/validate` & `/reconcile` (ephemeral partition) | MonoFS gRPC store round-trips per overview/topology; policy evaluation locks; reconcile queue backpressure | Overview/Flags p99 hint <150ms; Topology p99 <350ms; 5xx <0.1% |
| **`monofs-http.js`** | 40% `/api/status` & `/api/repositories` (2–3s peer-merge cache), 25% `POST /api/search`, 20% `POST /api/file/content`, 15% `/api/fetchers*` & `/api/registry/*`; optionally paired with `monofs-loadgen` gRPC | Router peer-merge mutex/fanout; large-blob range fetch & stale `.state` blob retry storms; search index concurrency | Cached status/repos p99 hint <100ms; Search p99 <500ms; File read p99 <200ms |
| **`kestrel.js`** | `/healthz`, `/api/v1/me/meta/projects/issues/reviews/inbox/events/oncall`; split **read-only** arrival-rate executor vs **concurrent-writer** arrival-rate executor (issue/review CRUD + checks/comments/decisions) on ephemeral project | Separate read-only vs concurrent-writer executors to isolate SQLite `SQLITE_BUSY`/write-lock serialization from read throughput; project-visibility query cost on `/inbox` | Read p99 hint <100ms; Write p99 <300ms; 500/lock errors 0% |
| **`atlas-gateway.js`** | Control plane: `/v1/pools`, `/v1/plans`, `POST /v1/simulate`, concurrent `PUT /v1/workloads` with CAS `If-Match`. Data plane: catch-all proxy with valid/over-limit virtual keys & mock SSE upstream | Placement solver CPU spikes; CAS conflict retry storms; Gateway token-bucket/concurrency limiter contention | Gateway overhead p99 hint <25ms (excl. upstream); Simulate p99 <300ms; accurate 429 enforcement |
| **`agent-ws.js`** | Split **REST** (`constant-arrival-rate`: `/api/health`, `/api/sessions` CRUD, `/api/nightwatch/overview\|brief\|incidents` with partition-scope header) from **WebSocket** (`constant-vus`/`ramping-vus`: concurrent persistent `WS /ws/chat` ping/pong + mock-LLM streamed turns) | Python asyncio event-loop blocking; Nightwatch proxy latency; session store/SQLite locks; WS connection/memory scaling (never real external LLM) | Health/Nightwatch p99 hint <150ms; WS connect <200ms; 0 unexpected drops |
| **`lb-edge.js`** | High-RPS `/api/overview`, `/api/routes`, `/services` + periodic drain/restore mutations backed by KVS Raft | Registry state snapshot lock contention; KVS Raft write latency during drain persistence | Read p99 hint <50ms; Drain/restore p99 <250ms |
| **`composite.js`** | Runs all service executors simultaneously with realistic weights + optional background `monofs-loadgen`/`doctor-loadgen` | Cross-service resource contention (shared MonoFS KVS, Valkey, OTel Collector, Ingress NGINX, kind node CPU throttling); ClickHouse only if enabled | All per-service p99 budgets hold simultaneously; zero cascading 502/503s |
| **Fault-injection load** | `composite.js` at 50% knee while injecting: kill non-leader `monofs` node-c, block federation target, pause Valkey; restore state after | Raft failover, federation circuit breaker (2 failures/15s cooldown), cache-bypass degradation, recovery SLA | Bounded error window; full recovery <30s with 0 stuck goroutines; drains/freezes/config restored |

### 5.7 Automated spike → root-cause correlation workflow

1. **Run with observability enabled**
   ```bash
   PROFILE=baseline ./e2e/load/scripts/run-load.sh scenario=doctor-query
   # writes e2e/load/results/<timestamp>-<scenario>/{summary.json,summary.md,slow-traces.ndjson,...}
   # (slow-traces.ndjson extracted by run-load.sh from rate-capped SLOW_TRACE stderr lines or --out json)
   # streams k6 metrics to Prometheus and request traces to OTel/Doctor
   ```
2. **Detect spike / trigger opted-in profiles**
   - Threshold failure/summary or Grafana **Load Test Overview** p99 spike gives timestamp window, scenario, endpoint, error rate.
   - `slow-traces.ndjson` provides trace IDs of slow/error requests; if none sampled, query Doctor traces in spike window filtered by service/time/duration or rerun focused 100%-sampled scenario.
   - `capture-pprof.sh` watcher (when enabled) polls p99 every 5s; on `1.5×` budget breach captures from available opted-in targets only: `doctor-ingest` debug server via port-forward; `monofs-router` `/debug/pprof/*` gated; `monofs-server`/`fetcher`/`search` only with `MONOFS_DIAGNOSTICS_PPROF=true`; `doctor-query` separate localhost debug listener (public path returns 404); Guardian/Atlas/Kestrel/LB only after gated debug listeners added. Capture CPU (time-boxed ~15s), heap, mutex/block (only when enabled), goroutine; Python Agent `py-spy` when available. Never expose debug endpoints through public ingress; stop collection after window.
3. **Correlate metric window**
   ```bash
   node e2e/load/scripts/correlate.mjs \
     --run e2e/load/results/<run> \
     --prom-url http://127.0.0.1:39091 \
     --doctor-url http://doctor.strata.local \
     --out e2e/load/results/<run>/bottleneck-report.md
   ```
   Reads k6 summary + `slow-traces.ndjson`; queries Doctor `GET /v1/traces/{traceId}` for sampled outliers and computes **self-time per span** (separating network/queue wait from service work/downstream storage/gRPC; use actual span names, e.g., MonoFS log-engine write spans; `clickhouse.query` only if optional engine enabled); queries Prometheus for the exact run window:
   - `container_cpu_cfs_throttled_seconds_total`, memory working set/limits, restarts
   - Go runtime (`go_goroutines`, `process_resident_memory_bytes`, GC pause)
   - Service metrics/histograms: `doctor_query_http_duration_seconds`, `monofs_server_op_duration_seconds`, `monofs_router_grpc_duration_seconds`, `kvs_read_duration_seconds`, `kvs_write_duration_seconds`, `monofs_server_fetch_duration_seconds`, Doctor ingest accepted/rejected/buffer metrics
   - OTel Collector queue/send/drop metrics (`:8888`, e.g., `otelcol_exporter_queue_size`, `otelcol_exporter_send_failed_*`)
   - k6 `testid`/run-tag metrics after verifying remote-write works.
4. **Open trace waterfall**
   - Grafana → Explore → **Doctor Traces** (Tempo datasource) → trace ID; or Doctor UI `/#/traces?trace_id=<id>`; or API `GET /api/traces/{id}` / `GET /v1/traces/{id}` with auth/tenant headers.
   - Inspect parent-child spans across ingress/LB → service → outbound calls → MonoFS router/node/fetcher/KVS/storage → Doctor ingest/query pipeline. Check which child consumes parent tail; use span attributes (route/status/operation/target/error/`k6.run_id`).
5. **Report output (`e2e/load/results/<timestamp>-<scenario>/bottleneck-report.md` + HTML):**
   - p50/p95/p99/p99.9 & RPS vs thresholds + dropped-iteration/client-saturation check.
   - **Top 10 slowest outlier traces** with span breakdown and clickable deep links (`http://doctor.strata.local/#/traces?trace_id=<id>`, authenticated Grafana Explore).
   - Correlated CPU throttling/memory growth, linked pprof flamegraphs/top mutex stacks, source/deploy metadata.
6. **Quick triage matrix**

| Symptom | First check | Next evidence |
|---|---|---|
| High p99, low service CPU | Downstream span durations, locks, queue waits | pprof `mutex`/`block`/`goroutine`, child spans |
| High CPU + throttling | Pod CPU usage vs limits, `container_cpu_cfs_throttled_seconds_total` | CPU profile, resource limits, loadgen placement |
| Ingest 429/ResourceExhausted | Doctor ingest buffer/WAL, collector queue/send failures | Collector `:8888` metrics, `/metrics`, rejected metrics endpoint |
| Client p99 >> server span p95 | Ingress/network/LB, connection timing, TLS/DNS, loadgen | k6 `http_req_*` timing breakdown, LB/proxy logs/metrics |
| Dropped iterations / no steady RPS | `maxVUs` too low, loadgen CPU saturation | Increase `maxVUs`/loadgen resources; verify open-model arrival |
| Trace missing for slow request | Sampled flag/sampling rate, instrumentation gap, collector/Doctor buffer | `verify-otel` matrix, collector logs, `/v1/traces/{id}` |
| MonoFS latency spikes/errors | Stale `.state`/missing blobs, fetcher retries, node cache/CPU | MonoFS fetch metrics/logs, clean dataset check, storage metrics |
| Client p99 high / server normal | Client loadgen VU saturation or network/ingress, not SUT | Loadgen CPU, `dropped_iterations`, ingress/LB metrics |

### 5.8 Environment, data, and safety

- **Target deployment:** local `strata up` (kind/k3d) or any ingress serving `*.strata.local`/configured URLs; document env vars for base URLs/tokens; retrieve secrets from `.strata/dev.env`/`strata-secrets`; never log tokens.
- **Auth for load:** avoid Authentik login per iteration/VU; obtain tokens/cookies once in `setup()` or pre-provision service tokens; confirm TTL covers soak or refresh; include matching `Origin`/`Referer` for cookie writes; Doctor tenant `X-Doctor-Tenant: default` or allowlisted tenant (older perf note: `perf` tenant rejected unless allowlisted).
- **Clean dataset:** materialize/warm MonoFS state; avoid stale `.state` retry storms; separate read-heavy from destructive ingest/write; unique run prefix + cleanup; reset dashboards/rules/alerts/SLOs/queues between baseline runs.
- **Load generator placement:** run k6/native loadgens from dedicated host/pod outside SUT worker nodes; record loadgen CPU/`dropped_iterations`; mirror `perf/loadgen.yaml` control-plane pinning or use external host; never count loadgen as SUT.
- **External dependencies/mocks:** local deterministic mock OpenAI endpoint for Agent; stub/mock cloud scan/federation/notification providers; avoid Authentik login rate; Hub served locally/mock worker; never send real alert webhooks.
- **Self-observation overhead:** control trace sampling/volume; monitor collector/Doctor ingest; account for instrumentation overhead.
- **Artifacts:** local-only `e2e/load/results/` (gitignored); never commit raw traces, screenshots, tokens, or authenticated data.

### 5.9 Key pitfalls & guardrails

| Risk / pitfall | Guardrail |
|---|---|
| Catalog drift vs implementation | Coverage linter checks every API/UI ID; endpoint manifests updated with API changes; tests carry catalog IDs |
| Shared cluster state / flakiness | Unique `e2e-<runId>` fixtures, cleanup registry in `finally`, restore toggles/drains/freezes/policies/settings, bounded polling, no hard-coded partition names |
| Auth/token expiry or missing secrets | Resolve env/secrets, validate token presence, refresh/relogin for soak, fail fast on required P0 dependencies, separate auth failures from SUT errors |
| CSRF/Origin false 403s | Correct Origin/Referer on cookie mutations; explicit wrong-origin negative tests; bearer clients may omit cookies |
| Negative tests tripping harness hygiene | Per-test expected 4xx/console/network patterns; assert exact error envelope/status |
| High-cardinality metrics/traces | No trace/user/request IDs in Prometheus labels; use `slow-traces.ndjson`, low-cardinality tags/wide `testid`, controlled sampling, monitor collector/ingest |
| Loadgen becomes bottleneck | Dedicated placement/resources, monitor loadgen CPU and `dropped_iterations`, calibrate `maxVUs`, compare server-side latency |
| Stale/cold data skew | Clean materialized dataset, warmup, fixture reset, distinguish cold vs warm cache, separate write/ingest baselines |
| Prometheus remote-write/scrape gaps | Enable receiver/native histograms securely, 5–10s scrape interval, verify live metric names/labels, add Grafana datasource |
| Debug/pprof exposure | Temporary localhost/port-forward only; never expose via ingress; time-box profiling; clean up port-forwards/overlays |
| Artifact/privacy leaks | Local-only/gitignored dirs, no publishing, scrub tokens/user data, test accounts only |
| LLM/external dependency load | Local deterministic mock LLM; stub external providers; never load IdP login or real webhooks in loops |
| Guardian auto-reconciliation | Partitions with `reconciliation.mode: auto` (`legacy-observability`, `doctor`, `opentelemetry`) revert live `kubectl patch`; apply Prometheus remote-write/scrape intervals, Grafana datasources, and collector/image/limit changes via Helm values or `guardianctl partition push` + `reconcile` |
| Existing catalog/selector drift | Update catalogs/coverage map with route/selector changes; prefer role/accessible-name locators over brittle CSS chains |

---

## 6. Phased Development Roadmap

| Phase | Deliverables | Verification gate |
|---|---|---|
| **Phase 0: OTel & testability prep** | Close verified propagation gaps (`doctor-query` outbound HTTP clients; Sentinel/rules/oncall handlers+transports; Atlas propagator/handlers/transport; LB HTTP/gRPC wrapping; Kestrel OTel+SQLite spans; Agent HTTPX; Guardian shared outbound clients); add baggage/header-to-span-attribute `SpanProcessor` or collector processor for `k6.run_id` & `k6.scenario`; verify/add gated local debug listeners per service; fix Guardian toast CSS, Doctor modal `role="dialog"`, legacy E2E path drift, `trace_id` report links; create `e2e/observability/verify-otel.mjs`, trace matrix; configure Prometheus remote-write/native histograms + Grafana datasource/dashboards via `legacy-observability` (§3.3) | `make e2e-otel` passes 100% for every instrumented hop and verifies `k6.run_id` span attributes; trace IDs deep-link into Doctor using `?trace_id=`; Prometheus/Grafana/Doctor trace query reachable with configured auth |
| **Phase 1: Schemas + coverage + fast API contract** | Author `e2e/schemas/*.openapi.yaml` (+ Agent/Nightwatch live exports + `x-strata-*` extensions + WS/SSE/gRPC notes); implement `e2e/schemas/scripts/verify-routes.mjs` with scoped route manifests; coverage map/linter; `e2e/api/` consuming `e2e/schemas/` directly with `e2e-api-smoke` (read-only P0 `<60s` target) and full contract/negative suite (all 428 IDs + `JRN-API-*` journeys) | `make e2e-api-smoke` <60s green on local deployment; full `make e2e-api` green/nightly; coverage report proves every API ID tested or explicitly waived; zero unexpected route drift |
| **Phase 2: Harness upgrade + core functional journeys** | Upgrade `e2e/ui/lib/` (multi-persona/token auth resolution, `poll`, `defer` cleanup/restore, `make e2e-cleanup` orphan sweep, per-request traceparent, expected-status handling, corrected trace links); implement `journeys-alerts.mjs` (`JRN-ALERT-01..17`) and expand `doctor.mjs` (30 routes), `guardian.mjs`, `monofs.mjs`, `kestrel.mjs`, `atlas.mjs` | `make e2e-ui ARGS="--mode full --only platform,doctor,guardian,journeys-alerts"` passes cleanly; `make e2e-cleanup` sweeps any `e2e-*` residue; existing 19 tests remain green |
| **Phase 3: Remaining UI surfaces + a11y/themes** | Add `agent.mjs`, `lb-edge.mjs`, `doctor-classic.mjs`, opt-in `forge.mjs` (temp repo lifecycle) and `hub.mjs` (local static + contact mock), `journeys-ops.mjs`, `design-a11y.mjs` (5 themes + Forge/Hub themes, keyboard-only, representative/real `ALT-*` states with coverage waivers) | Full `make e2e-ui ARGS="--mode full"` covers every cataloged product/surface and `ALT-01..67` covered or explicitly waived |
| **Phase 4: k6 + `mcp-k6` + OTel load core** | Configure `mcp-k6` via editor config (`k6 x agent init`/`k6 x mcp`; no workspace config file assumption); build `e2e/load/lib/{otel,auth,thresholds,profiles}.js`, `e2e/load/k8s/k6-job.yaml`, `otel-load-overlay.yaml`; first 3 scenarios (`doctor-query`, `guardian`, `monofs-http`) + `correlate.mjs`; verify Prometheus remote-write/dashboards and pprof endpoints | Run smoke & knee-finder; verify a Grafana/report outlier links to exact span waterfall in Doctor via `#/traces?trace_id=...`; slow-trace correlation and resource snapshots work |
| **Phase 5: Full load matrix + composite + chaos + regression** | Add `doctor-alerting`, `kestrel`, `atlas-gateway`, `agent-ws`, `lb-edge`, `composite.js`, `capture-pprof.sh` (per-service endpoint table), fault-injection runs; integrate `perf/` Go loadgens as optional background load; add soak/nightly/regression profiles and baseline store | Full calibrated baseline report under `e2e/load/results/`; automated bottleneck attribution verified on ≥1 real/injected slow span/lock; `e2e-cleanup` leaves no fixture residue; regression run detects deliberate latency regression |

### Proposed Makefile targets

Keep existing `make e2e-ui` safe read-only default; add:

- `make e2e-otel` — Phase 0 OTel propagation canary (alias `e2e-observability`/`obs-verify` if preferred)
- `make e2e-api-smoke` — fast browserless read-only API contract smoke
- `make e2e-api` — full API contract/RBAC/CAS/negative suite (mutating; ephemeral fixtures)
- `make e2e-ui` — existing read-only smoke
- `make e2e-ui-full` — full functional + cross-product journey suite (`--mode full`)
- `make e2e-coverage` — catalog ID → tests/waivers coverage report
- `make e2e-cleanup` — sweep `e2e-*` leftover fixtures after interrupted runs
- `make load-smoke` / `make load-baseline SCENARIO=...` / `make load-knee SCENARIO=...` / `make load-stress SCENARIO=...` / `make load-spike SCENARIO=...` / `make load-soak SCENARIO=...` / `make load-regression SCENARIO=...` / `make load-composite` / `make load-correlate RUN=...` — k6 + OTel + correlation pipeline

---

## 7. Overall Acceptance Checklist

**Functional**

- [ ] `make e2e-ui` / `make e2e-ui-full` green on fresh local deployment; all product shells/routes/auth gates covered.
- [ ] API manifest covers all 428 IDs; P0 100% automated or waived; negative matrix (`JRN-API-NAV-01..16`, roles, CSRF, limits, CAS/ETag, WS/SSE/gRPC) green.
- [ ] UI suites cover every product surface and P0/P1 `JRN-*` journeys; `ALT-*` styles represented with positive/negative/empty states or explicit waivers.
- [ ] Cross-product journeys (alert lifecycle, deployments/rollouts, ingestion, SLO/on-call/incidents, telemetry/dashboards, security, collaboration, Agent, MonoFS, Forge, LB, Atlas, Hub) implemented or waived.
- [ ] Mutation cleanup/restore verified (`e2e-cleanup`); artifacts local-only; coverage report generated.
- [ ] Nightly full run produces pass/fail report with catalog coverage and artifacts.

**Load & observability**

- [ ] `make e2e-otel` proves traceparent → service spans → OTel Collector → Doctor trace query → Grafana/Doctor UI for each supported product/hop.
- [ ] `make load-smoke`, `load-baseline`, `load-knee`, `load-stress`, `load-spike`, `load-soak`, `load-regression`, `load-composite`, `load-correlate` runnable against a deployment.
- [ ] k6 emits traceparent/baggage, records slow/error trace IDs (`slow-traces.ndjson`), writes summary JSON, remote-writes metrics to Prometheus; Grafana dashboards show k6 + service RED + resources + ingest pipeline.
- [ ] Baselines stored with environment/topology metadata; regression mode detects threshold/latency changes.
- [ ] A real p99 spike traced to a specific hop with metrics + trace + profile/log evidence and documented in a report; fix-validation rerun workflow documented.

**Operations**

- [ ] README/runbook explains prerequisites (`strata up`, hosts, secrets/tokens, clean dataset, k6/mcp-k6 setup), safety/read-only defaults, artifact/privacy rules, triage matrix.
- [ ] Makefile targets and `docs/testing/load-runbook.md` (or linked docs) exist; CI/nightly workflow definitions documented.

---

## 8. Appendices

### 8.1 Auth/fixture identity matrix

| Product | Human session | Machine/token | Roles/scopes to exercise | Fixture/cleanup notes |
|---|---|---|---|---|
| Guardian | Authentik OIDC cookie | Bearer/internal token; M2M; service token | admin, maintainer, viewer, partition-no-access | Ephemeral partition/bundle, set, display profile; reconcile async poll; Origin for cookie writes |
| Forge | none (loopback) | `X-Forge-Token`/`?token=` | present/missing/wrong; local vs cross-origin | Local `forge ui` or port-forward; temp git repo/partition; restore files |
| Doctor query | SSO cookie/bearer JWT | break-glass/internal; metrics scrape token | admin/operator/telemetry read/audit/partition access | Dashboards/rules/SLOs/alerts seeded + cleaned; tenant/partition headers |
| Doctor Sentinel/Incidents/On-call/Ruler/Ingest | via Doctor proxy | service token/HMAC/internal; ingest token | capabilities (`alerts.*`, `slos.*`, rules/sources/receivers) | Create/dismiss/delete; restore policies/routing; ingest to default/allowlisted tenant |
| Agent | OIDC cookie `lagent_sso` | `AGENT_API_TOKEN` bearer; WS `?token=`/header/cookie | admin vs ordinary; WS unauthorized | Mock/local LLM for deterministic tests; sessions/skills/settings cleanup |
| MonoFS | Authentik cookie | Bearer/internal/admin tokens; client whitelist IDs | admin, repo/partition access, whitelisted client | Temp whitelist entries, search/rebuild toggles, merge requests; restore toggles |
| Kestrel | OIDC cookie | dev `X-Kestrel-Principal`; optional bearer | project owner/maintainer/viewer/non-member/admin | Ephemeral project/issues/reviews/checks; on-call provider stub/restore |
| LB Edge | OIDC login/cookie | service token bearer | control-group vs non-control; public exemptions | Drain ephemeral route/backend then restore; delete drains |
| Atlas | OIDC JWT claims/scopes | static token; Doctor proxy token | `atlas.read/operate/admin`, tenant/partition allowlist | Create/revoke key, drain/restore pool, freeze/unfreeze restore; stub gateway upstream |
| Atlas Gateway | n/a | virtual key bearer | valid/invalid key, model allowlist, RPM/TPM/concurrency/budget | Synthetic key/model request; avoid real provider; expect documented codes |
| Hub | public | none (Cloudflare/worker owner) | validation/honeypot/timing/rate limits | Local/site test or mocked worker; no real email dependency |

### 8.2 High-value catalog limits and negative checks

- Guardian: CSRF Origin/Referer for cookie mutations; invisible partitions 404; bundle CAS/expectedVersionID conflict; scan/runbook body caps; ETag on probes/observability/access policy.
- Doctor query: SQL query ≤32KiB, range ≤7 days, row caps; logs limit 1–1000; traces limit ≤500/cursor; metrics guard rejects broad all-series ranges with 422; range queries >11,000 points rejected; cache/partial headers; admin/operator gates.
- Sentinel/SLO: partitions hidden as 404; partition-wide silence requires elevated capability 403; SLO objective 50–99.999, window enum, series ≤90 days/step ≥30s; rule/evaluation limits 422.
- Agent: admin gates for settings/skills/harness reset; WS invalid JSON/empty message errors and unauthorized close 1008; approval flow; embed context.
- MonoFS: admin-only routes 403; ingest validation/whitelist 403/400; unknown API 404 JSON; merge cache header `X-MonoFS-Peer-Merge`; access policy ETag/304.
- Kestrel: error envelope shape; project roles 403/404; conflict/validation 409/400; enums.
- LB Edge: public health/UI exemptions; API auth 401/JSON or redirect; control groups 403; drain/restore persistence; 503 no data plane; unknown API 404 JSON.
- Atlas: scope/tenant/partition 403/404; CAS stale `If-Match` 409; `X-Atlas-VersionId`; gateway 401/403/429 (`rate_limit_exceeded`, `budget_exceeded`, `concurrency_limit_exceeded`)/503 (`no_capacity_pool`, `upstream_unavailable`).
- Hub contact: name/email/subject/message validation, honeypot, `elapsedMs >= 1500`, body ≤20KiB (413), GET 405, worker internal endpoint.

### 8.3 Useful commands / environment inputs

```bash
# Local deployment + SSO
make strata && ./bin/strata up

# Secrets for API/load tests (read into env, do not commit)
kubectl -n strata get secret strata-secrets -o jsonpath='{.data.MONOFS_TOKEN}' | base64 -d
kubectl -n strata get secret strata-secrets -o jsonpath='{.data.DOCTOR_INGEST_AUTH_TOKEN}' | base64 -d
kubectl -n strata get secret strata-secrets -o jsonpath='{.data.AGENT_API_TOKEN}' | base64 -d
kubectl -n strata get secret strata-secrets -o jsonpath='{.data.ATLAS_TOKEN}' | base64 -d

# Functional
make e2e-ui                         # existing safe smoke
make e2e-ui-full                    # full read+write + journeys
make e2e-otel                       # trace propagation canary
make e2e-api-smoke                  # fast read-only API contract smoke
make e2e-api                        # full API contract/negative suite
make e2e-coverage                   # catalog -> tests/waivers report
make e2e-cleanup                    # sweep leftover e2e-* fixtures

# Load
make load-smoke
make load-baseline SCENARIO=doctor-query
make load-knee SCENARIO=doctor-query
make load-soak SCENARIO=composite
make load-correlate RUN=e2e/load/results/<run>
```

**k6/MCP references**

- k6 docs: open-model executors (`constant-arrival-rate`, `ramping-arrival-rate`), thresholds/custom metrics/tags, `handleSummary`, `-o experimental-prometheus-rw` + `K6_PROMETHEUS_RW_TREND_STATS`/native histograms, W3C trace context.
- mcp-k6: `k6 x agent init <editor>` / `k6 x mcp` / standalone/Docker `mcp-k6`; experimental; validate/run scripts and docs lookup. Keep CI on pinned k6 CLI.

### 8.4 Glossary

- **Open-model arrival rate:** load generator starts iterations at a configured rate independent of response latency; measures system as arrivals increase rather than holding VUs fixed.
- **Trace context / `traceparent`:** W3C Trace Context header carrying version, trace ID (32 hex), parent span ID (16 hex), trace flags (`01` sampled).
- **Knee:** arrival rate where latency/error budget begins to degrade nonlinearly.
- **RED:** request rate, error rate, duration metrics per service/route.
- **Waiver:** explicit, reviewed exception mapping a catalog ID to no automated test yet, with owner and review date.
