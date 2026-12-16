# Strata E2E, observability, and load testing

This directory implements the systems described in
[`docs/testing/functional-and-load-testing-plan.md`](../docs/testing/functional-and-load-testing-plan.md).
See [`docs/testing/load-runbook.md`](../docs/testing/load-runbook.md) for
prerequisites, secret resolution, safety rules, and the triage/reporting
workflow.

| Path | Purpose |
| --- | --- |
| `ui/` | Playwright UI functional/journey harness (read-only default; `--mode full` enables safe `e2e-<runId>` mutations with LIFO cleanup and trace links) |
| `api/` | Browserless API contract/RBAC/CAS/limit/WS test runner consuming `schemas/` |
| `schemas/` | Generated OpenAPI 3.1 manifests (`*.openapi.yaml`/`api.json`) with `x-strata-*` execution metadata + `verify-routes.mjs` drift check |
| `observability/` | `make e2e-otel` trace-propagation canary and `trace-matrix.yaml` |
| `coverage/` | `map.yaml` catalog traceability/waivers and `report.mjs` coverage report |
| `load/` | k6 open-model scenarios, shared libs, correlation script, pprof capture, k8s manifests, and pinned MCP config |
| `cleanup.mjs` | `make e2e-cleanup` best-effort sweep of `e2e-*` fixture residue |

Quick commands (from repository root):

```bash
make e2e-ui
make e2e-ui-full
make e2e-api-smoke
make e2e-api
make e2e-otel
make e2e-coverage
make e2e-cleanup
make e2e-schemas
make load-smoke
make load-baseline SCENARIO=doctor-query
make load-knee SCENARIO=doctor-query
make load-soak SCENARIO=composite
make load-correlate RUN=e2e/load/results/<run>
```

All reports/artifacts remain local under `/tmp/strata-*` or gitignored
`e2e/load/results/`; never publish or commit them.
