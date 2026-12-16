# Strata functional + load test runbook

This runbook accompanies `docs/testing/functional-and-load-testing-plan.md`.
All artifacts are local-only (`/tmp/strata-e2e-*`, `e2e/load/results/`); never
publish screenshots, traces, reports, or tokens.

## Prerequisites

- A running deployment: `make strata && ./bin/strata up` (kind/k3d) with
  `/etc/hosts` entries for `guardian`, `doctor`, `monofs`, `kestrel`, `atlas`,
  `atlas-gateway`, `grafana`, `prometheus`, `authentik` on `*.strata.local`.
- Node 22 + Playwright Chromium (`make e2e-ui-install`, `cd e2e && npm install`,
  `cd e2e/ui && npx playwright install chromium`).
- Pinned k6 CLI: `grafana/k6:1.4.0` (`k6 v1.4.0`); optional MCP config in
  `e2e/load/mcp/`.
- Secrets are resolved automatically from the live `strata` `strata-secrets`
  and `strata-prometheus-auth` Kubernetes Secrets, falling back to
  `.strata/dev.env`. Process env overrides both. Tokens are never printed.
- Optional surfaces:
  - Agent API/UI are exposed at `http://agent.strata.local` when
    `agent.enabled=true` (default; the frontend proxies `/api/*` and `/ws/*`).
    Add `127.0.0.1 agent.strata.local` to `/etc/hosts`; keep port-forwards
    (`svc/lagent-backend 18090:8090`, `svc/lagent-frontend 13000:3000`) only as
    a fallback/debug path. Avoid host `kubectl port-forward` for load runs
    because it can add intermittent 0.5–1s latency under mixed traffic.
  - LB Edge registry: `kubectl -n strata port-forward svc/lb-edge 18081:18081`
    and `STRATA_E2E_LB_URL=http://127.0.0.1:18081`.
  - Forge: run local `forge ui` with `STRATA_E2E_FORGE_URL` and
    `STRATA_E2E_FORGE_TOKEN`; Hub: serve locally and set `STRATA_E2E_HUB_URL`.
    Suites skip with an explicit reason when these URLs are unset/unreachable.
- Non-admin RBAC personas (maintainer/viewer/no-partition) are optional env
  credentials (`STRATA_E2E_{MAINTAINER,VIEWER,NO_PARTITION}_USER/PASSWORD`);
  tests emit explicit skips/negative checks when not supplied.
- Clean data baseline: avoid stale/missing `guardian/*/.state` blobs; warm
  caches deliberately and reset fixtures between baseline runs.

## Functional tests

```bash
make e2e-ui              # read-only smoke (existing 19 tests + new readonly suites)
make e2e-ui-full         # full read + mutation/journeys (--mode full)
make e2e-api-smoke       # fast read-only API contract smoke
make e2e-api             # full API contract/negative/mutating matrix
make e2e-otel            # OTel trace-propagation canary + Grafana/Prometheus checks
make e2e-coverage        # catalog ID -> covered/waived report (fails on uncovered P0)
make e2e-cleanup         # sweep e2e-* residue after interrupted runs
```

Useful runner flags:

```bash
node e2e/ui/run.mjs --mode readonly --tag smoke --only platform,doctor
node e2e/ui/run.mjs --mode full --catalog JRN-ALERT-02 --list-json
node e2e/ui/run.mjs --mode full --only journeys-alerts,journeys-ops
node e2e/api/run.mjs --profile smoke --mode readonly
node e2e/api/run.mjs --profile full --only platform,guardian,doctor
node e2e/schemas/scripts/verify-routes.mjs          # schema/catalog drift check
node e2e/coverage/report.mjs --allow-uncovered      # inspect uncovered IDs
```

Safety: read-only by default. Mutating UI/API tests require `--mode mutate|full`
(or `STRATA_E2E_INCLUDE_WRITES=1` alias), use `e2e-<runId>` prefixes, run
cleanup in `finally` (LIFO), and restore toggles/drains/freezes. UI mutations
add matching `Origin`/`Referer` headers automatically; wrong-origin negative
tests bypass that deliberately.

Reports:

- UI: `/tmp/strata-e2e-ui/<timestamp>/report.html` + `report.json`; includes
  injected trace IDs as Doctor deep links (`/#/traces?trace_id=...`).
- API: `/tmp/strata-e2e-api/<timestamp>/report.json`.
- OTel: `/tmp/strata-e2e-otel/<timestamp>/report.{json,md}`; trace matrix in
  `e2e/observability/trace-matrix.yaml`.
- Coverage: `/tmp/strata-e2e-coverage/report.{json,md}` (override `--out`).

## Load tests

```bash
make load-smoke
make load-baseline SCENARIO=doctor-query RATE=100 DURATION_SECONDS=300
make load-knee SCENARIO=doctor-query BASE_RATE=20 PEAK_RATE=400
make load-stress SCENARIO=doctor-query BASE_RATE=100 PEAK_RATE=800
make load-spike SCENARIO=guardian BASE_RATE=30 BURST_RATE=150
make load-soak SCENARIO=composite DURATION_SECONDS=1800
make load-regression SCENARIO=doctor-query
make load-composite PROFILE=baseline DURATION_SECONDS=120
make load-correlate RUN=e2e/load/results/<timestamp>-<scenario>
```

Runner shortcuts:

```bash
PROFILE=smoke SCENARIO=smoke DURATION_SECONDS=20 ./e2e/load/scripts/run-load.sh
PROFILE=baseline SCENARIO=doctor-query RATE=100 DURATION_SECONDS=300 ./e2e/load/scripts/run-load.sh
SCENARIO=all PROFILE=smoke ./e2e/load/scripts/run-load.sh
```

Scenarios and profiles are open-model (`constant-arrival-rate` /
`ramping-arrival-rate`) with no trailing sleeps; `agent-ws` also runs a
`constant-vus` WebSocket ping/pong executor (never a real external LLM).
`fault.js` runs composite-style traffic for external fault injection windows.

Run directory (`e2e/load/results/<timestamp>-<scenario>/`) contains:

- `summary.json`, `summary.md` (thresholds, endpoint metrics, dropped iterations)
- `slow-traces.ndjson` extracted from rate-capped `SLOW_TRACE` stderr lines
- `run-metadata.json` (run window, scenario/profile, URLs, loadgen placement)
- `k6.log`
- `bottleneck-report.md` from `correlate.mjs` (metrics + outlier trace self-time
  breakdown + Doctor deep links)
- optional pprof profiles from `capture-pprof.sh`

### Prometheus remote-write and Grafana

The legacy Prometheus source config now enables
`--web.enable-remote-write-receiver` and `--enable-feature=native-histograms`
(`deploy/partitions/legacy-observability/payloads/prometheus.yaml`) and Grafana
provisions a `Load Test Prometheus` datasource. Apply updated partitions through
the Guardian-approved path (never `kubectl patch` on `reconciliation.mode: auto`):

```bash
STRATA_LEGACY_OBSERVABILITY=true ./deploy/bootstrap/push-partitions.sh
```

`run-load.sh` auto-detects whether `/api/v1/write` is enabled; when enabled it
passes `-o experimental-prometheus-rw` with
`K6_PROMETHEUS_RW_TREND_STATS=p(95),p(99),max` and optional native histograms.
When disabled it prints a notice and still produces local summaries/slow traces.
Correlate later after enabling remote-write with `--prom-url`.

For traced load, reduce overhead/feedback loops: use `TRACE_SAMPLE_RATE=0.05`
(default for non-smoke profiles), `TRACE_SAMPLE_RATE=0.01` for peak
doctor-ingest/doctor-query stress, apply `e2e/load/k8s/otel-load-overlay.yaml`
(collector 2 CPU/2Gi, memory limiter 1536MiB/512MiB), and rerun focused windows
at sampling 1.0 to capture guaranteed outlier traces.

### Correlation workflow

1. Run a profile; inspect `summary.md` / thresholds and `slow-traces.ndjson`.
2. Run `make load-correlate RUN=...` (or `node e2e/load/scripts/correlate.mjs`)
   to join the k6 window with Prometheus resource/service signals and Doctor
   trace waterfalls, computing self-time per span.
3. Open the reported trace ID in Doctor (`/#/traces?trace_id=<id>`) or Grafana
   `Doctor Traces` (Tempo datasource), inspect the child hop consuming parent
   tail latency, and check `k6.run_id` if the baggage attribute processor is
   deployed (otherwise correlate by trace_id/time window).
4. Optional profiles: `capture-pprof.sh --service doctor-ingest --run-dir ...`
   (localhost port-forward only; `doctor-query` uses its localhost debug
   listener; MonoFS server/fetcher/search require `MONOFS_DIAGNOSTICS_PPROF=true`;
   never expose debug endpoints through ingress).

### Triage matrix

| Symptom | First check | Next evidence |
| --- | --- | --- |
| High p99, low service CPU | Downstream span durations, locks, queue waits | pprof mutex/block/goroutine, child spans |
| High CPU + throttling | Pod CPU vs limits, `container_cpu_cfs_throttled_seconds_total` | CPU profile, resource limits |
| Ingest 429/ResourceExhausted | Doctor ingest buffer/WAL, collector queue | Collector `:8888` metrics, rejected metrics |
| Client p99 >> server span p95 | Ingress/LB/network, loadgen | k6 timing breakdown, LB/ingress metrics |
| Dropped iterations / no steady RPS | `maxVUs` too low, loadgen CPU | Raise `maxVUs`/loadgen resources; verify open-model arrival |
| Trace missing for slow request | Sampling/flag, instrumentation gap, collector/Doctor buffer | `make e2e-otel`, collector logs, `/v1/traces/{id}` |
| MonoFS latency spikes/errors | Stale `.state`/missing blobs, fetcher retries, node cache/CPU | MonoFS fetch metrics/logs, storage metrics |
| Ingest/collector drops under load | Default 500m/512Mi collector limits & 400MiB limiter | Apply `e2e/load/k8s/otel-load-overlay.yaml` |

### Known Phase-0 observability gaps (reported as warnings by `e2e-otel`)

- Atlas lacks W3C propagator + `otelhttp` handler/transport wrapping.
- Kestrel has no OTel SDK initialization/handler wrapping.
- MonoFS storage/router OTel stays disabled by default for Doctor ingest
  loop-safety; use Prometheus histograms for storage-hop visibility.
- Baggage/header `k6.run_id`/`k6.scenario` span attributes need a lightweight
  SpanProcessor or collector processor; until then correlate slow traces by
  trace ID + time window.
- `doctor-query` outbound HTTP clients need `otelhttp.NewTransport` wrapping.

### Operations / cleanup

- `make e2e-cleanup` sweeps `e2e-*` resources (Doctor rules/SLOs/alert sets/
  silences/dashboards, MonoFS whitelist clients, Agent sessions, LB drains,
  Guardian sets) using tokens/cookies; best-effort and safe to rerun.
- Keep artifacts local-only/gitignored; `e2e/load/results/` and `/tmp/strata-*`
  must never be committed or published.
