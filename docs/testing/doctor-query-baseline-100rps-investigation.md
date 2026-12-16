# Doctor query baseline 100 RPS / 30s investigation

Run: `e2e/load/results/20261216T103412Z-doctor-query/` (profile `baseline`, scenario `doctor-query`, rate 100 RPS, 30s, external k6 loadgen, trace sampling 10%).

## Result

Thresholds failed:

- Checks: 5202 passed / 434 failed
- HTTP failed rate: 7.7%
- Dropped iterations: 183
- `endpoint_duration{endpoint:doctor_query}`: p95 984.7ms, p99 2.80s (budget p95<150ms, p99<300ms)
- `endpoint_duration{endpoint:doctor_sql}`: p50 ~15.0s timeout, p95/p99 ≈15.0s (budget p95<1000ms, p99<1500ms)
- 350 SQL requests: 133 returned 200 (28 of them took 10–30s), 217 returned 502 after the 20s server context expired; k6 aborted many at its 15s request timeout.

For comparison, the same mix at **30 RPS / 15s passed**:

- `doctor_query`: p95 ~6.9ms, p99 232ms
- `doctor_sql`: p95 542ms, p99 579ms

## Root cause

The bottleneck is not `doctor-query` CPU or the non-SQL query endpoints; it is MonoFS's **isolated SQL console execution path** fanned out across 3 storage nodes:

- `doctor-query` `POST /v1/sql/query` → `monofs-router QueryDuckDBSQL` → fan-out to all 3 healthy nodes (`node-a/b/c`), with no result sharing.
- Every node's `logquery` sidecar is started with:
  - `--isolate-sql-queries=true`
  - `--duckdb-max-concurrent-queries=1`
  - `--duckdb-threads=1`
  - CPU limit `1` (1 CPU), memory limit 3GiB (`deploy/helm/strata/templates/10-monofs.yaml`)
- With isolation enabled, each SQL request spawns a **new short-lived `monofs-logquery --exec-sql-request` child process per node** (`monofs/cmd/monofs-logquery/main.go`), so every query pays DuckDB initialization/planning/validation overhead. A single warm `SELECT 1` already takes ~220–295ms.
- The doctor-query scenario injects 10% SQL (`SELECT 1` at limit 1), so 100 RPS = **10 SQL/s × 3 nodes = ~30 DuckDB child startups/s**.
- Focused SQL-only load confirms the capacity cliff:

| SQL rate | Requests | p50 | p95 | p99 |
| ---: | ---: | ---: | ---: | ---: |
| 5/s (10s) | 51 | 234ms | 418ms | 422ms |
| 10/s (10s) | 81–83 | 3.3–4.4s | 5.2–5.7s | 5.6–6.1s |

- During the 10 SQL/s test: `doctor-query` stayed at **18m CPU**, while one `logquery` sidecar sat at its **1 CPU limit (999m)** and the other two at ~470–570m; `node-a` logquery memory was ~1440MiB. The queue keeps growing once arrival exceeds the ~5–7 SQL/s cluster capacity, and the 15s client timeout vs 20s server timeout turns the backlog into 502s.

## Follow-up options (highest leverage first)

1. **Replace per-query process isolation with a bounded, pre-warmed worker pool** (or make `--isolate-sql-queries=false` configurable for trusted internal SQL console traffic). Reusing a warm DuckDB process removes the ~200ms/query/shard startup cost. Keep the read-only AST allow-list and memory/temp limits when doing this.
2. **Add admission control / bounded queue on SQL console queries** and fail fast with a clear 429/503 instead of allowing unbounded 15–20s queueing and 502 storms; align k6 request timeout with server timeout.
3. **Raise `logquery` CPU/memory if isolation must stay enabled** (e.g. 2–4 CPUs, more headroom) and/or reduce fan-out cost for SQL console queries; investigate `node-a` CPU/data skew vs `node-b/c` and memory growth in isolated children.
4. **Calibrate the mixed baseline**: until SQL capacity improves, a 100 RPS mixed baseline with 10% SQL exceeds capacity. Either split SQL into a dedicated `doctor-sql` scenario and keep ≤3% SQL weight in `doctor-query`, or treat 100 RPS full-mix as a capacity/overload test while keeping 30 RPS full-mix as the passing SLO baseline.
5. Re-run `make load-baseline SCENARIO=doctor-query RATE=100 DURATION_SECONDS=300` after the SQL path change and compare against this run + `bottleneck-report.md`.

## Fix applied and post-fix verification

Implemented the primary recommendation in MonoFS + Doctor:

- `monofs/cmd/monofs-logquery` now runs a **bounded pre-warmed pool of persistent isolated SQL workers** (`isolated_sql_pool.go`): each worker initializes DuckDB once and serves newline-delimited JSON requests over stdin/stdout; requests reuse warm workers instead of spawning a child per query.
- New flags: `--isolated-sql-workers` (default 2), `--isolated-sql-queue-size` (8), `--isolated-sql-queue-timeout` (2s). Saturation fast-fails with gRPC `ResourceExhausted`; worker crashes/timeouts kill only the affected worker and the next request restarts it.
- Helm `10-monofs.yaml` now passes `--isolated-sql-workers=2 --isolated-sql-queue-size=8 --isolated-sql-queue-timeout=2s` and sets logquery resources to `250m/768Mi` requests, `2 CPU/4Gi` limits.
- `monofs-router QueryDuckDBSQL` now returns an error when every node fails (preserving gRPC status) instead of HTTP 200 with only inline errors.
- Doctor `POST /v1/sql/query` now uses a 10s server-side deadline (below the k6 15s timeout), maps queue/overload/ResourceExhausted to `429` and deadline exceeded to `504`.
- Rebuilt/rolled out `monofs-logquery` on `node-a/b/c` (2.5Mi? pool prewarm logs: `isolated SQL worker pool ready workers=2 queue_size=8 queue_timeout=2s`), `monofs-router`, and `doctor-query`.

Post-fix SQL-only measurements (same `/tmp/sql_only.js`):

| SQL rate | Requests | p50 | p95 | p99 |
| ---: | ---: | ---: | ---: | ---: |
| 5/s | 51 | 41ms | 56ms | 65ms |
| 10/s | 101 | 40ms | 48ms | 54ms |
| 30/s | 301 | 40ms | 134ms | 234ms |
| 100/s (3s overload) | 298 | 152ms | 266ms | 320ms (4.7% fast-failed 429) |

Post-fix mixed baseline (`RATE=100 DURATION_SECONDS=30`, run `e2e/load/results/20261216T111411Z-doctor-query/`):

- Thresholds **PASS**; checks 6002 passed / 0 failed; HTTP failed rate 0; dropped iterations 0.
- `doctor_query`: avg 2.91ms, p95 5.87ms, p99 13.51ms
- `doctor_sql`: avg 78.7ms, p95 233.2ms, p99 309.8ms, max 338.6ms
- An earlier post-fix run (`20261216T110642Z-doctor-query`) also passed: checks 6000/6000, `doctor_query` p95 6.80ms / p99 13.73ms, `doctor_sql` p95 90.3ms / p99 115.9ms.
- Remote-write correlated; `bottleneck-report.md` captured 8 slow traces and 5/15 Prometheus signals.
- During the run logquery CPU was ~1047m / 774m / 622m across nodes under the new 2 CPU limits; memory dropped to ~471/231/254Mi (from ~1440Mi on node-a before).
- Overload probe at 100 SQL/s: queue-full requests now fast-fail with HTTP **429** (via Doctor mapping of `ResourceExhausted`), with p50 ~197ms / p95 ~505ms instead of 15s timeouts; `monofs-server` no longer falls back to a local DuckDB engine on SQL `ResourceExhausted`/`DeadlineExceeded` and preserves those statuses to the router/Doctor.
- Note: a run started immediately after rolling node pods can still see transient ~5s spikes while Raft/metastore/replica connections settle; wait a few seconds after a full storage-node rollout before recording baseline numbers.
