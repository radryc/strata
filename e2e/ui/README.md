# Strata UI E2E framework

Playwright-based browser testing for the Strata web surfaces:

- **Guardian** — partitions, workspace tabs, command palette, new-partition dialog, diagnostic modal hook, mobile layout
- **Doctor** — dashboard, primary routes (30-route surfaces), sidebar/command-palette, mobile layout, empty state
- **MonoFS** — dashboard, 16 routes, whitelist UI/toasts
- **Kestrel** — authenticated shell, command palette/empty state
- **Platform** — anonymous auth wall, unauthenticated API rejection, health endpoints, identity parity, CSRF
- **Atlas** — control-plane and gateway health endpoints, Doctor Atlas page
- **Agent / LB Edge / Forge / Hub** — opt-in product surfaces (skip with explicit reason when their URL is not configured/reachable)
- **Journeys** — alert lifecycle (`journeys-alerts`) and operator flows (`journeys-ops`) in isolated `e2e-<runId>` fixtures
- **Design/a11y** — 5 shared themes + persistence, keyboard palette/skip-link, empty-state contract

It is designed for local kind/k3d clusters (`strata up`) as well as any ingress
that serves the `*.strata.local` hosts. Everything is read-only by default;
mutation coverage is opt-in (`--mode mutate|full`, or
`STRATA_E2E_INCLUDE_WRITES=1`). Tests declare `catalog`, `priority`, and `tags`
metadata consumed by `e2e/coverage/report.mjs`; successful and failed runs
record injected W3C trace IDs as Doctor deep links.

## Quick start

```bash
cd strata/e2e/ui
npm install
npx playwright install chromium   # if no compatible Chromium is cached
STRATA_E2E_PASSWORD="$(kubectl -n authentik get secret authentik \
  -o jsonpath='{.data.AUTHENTIK_BOOTSTRAP_PASSWORD}' | base64 -d)" \
  node run.mjs --headed
```

Or from the repository root:

```bash
STRATA_E2E_PASSWORD="$(kubectl -n authentik get secret authentik \
  -o jsonpath='{.data.AUTHENTIK_BOOTSTRAP_PASSWORD}' | base64 -d)" \
  make e2e-ui
```

> **Local only — do not publish:** reports and screenshots can contain
> authenticated UI, session, and tenant data. Do not commit, upload, attach to
> PRs, or publish them. By default they are written under
> `/tmp/strata-e2e-ui/<timestamp>/` (outside the repository) and kept for
> inspection; the framework performs no upload/publishing. Override with
> `--artifacts-dir` or `--html` if needed.

The runner prints per-test results and writes **HTML** by default (Markdown is
opt-in with `--markdown FILE`):

```text
/tmp/strata-e2e-ui/<timestamp>/
  report.html        default report: self-contained HTML with embedded screenshots (local/CI-artifact viewing)
  report.json        machine-readable results, metrics, errors, AI review (relative artifact paths)
  <suite>/<test>/
    *.png            full-page screenshots
    *.aria.yml       accessibility snapshots
    failure.png      captured on failure
    trace.zip        Playwright trace for failed tests
```

## What it checks

For every browser test the harness automatically captures and asserts:

- **Auth session** — one Authentik OIDC login per app, reused through
  Playwright `storageState`. Anonymous tests use a clean context and verify
  protected UI/API routes reject access.
- **Runtime health** — uncaught page errors, console errors, failed network
  requests, and HTTP 5xx responses fail the test.
- **Layout sanity** — blank pages, horizontal overflow, broken images, stuck
  loading indicators, visible headings, optional load-time budget, and
  unlabeled interactive controls.
- **Performance** — DOMContentLoaded and load timings are recorded in the
  report for each test.
- **Accessibility** — key pages save an ARIA snapshot and interactive elements
  are screened for missing accessible names.
- **Visual artifacts** — full-page screenshots for every key page and on
  failure, plus Playwright traces for failures.
- **API contracts** — authenticated browser requests validate Guardian
  `/api/overview`, `/api/me`, Doctor config, and health endpoints.

## Options

```text
--only guardian,doctor     run selected suites
--grep overview            filter tests by name
--tag smoke,alerts         filter tests by tag
--catalog JRN-ALERT-02     filter tests by catalog ID
--mode readonly|mutate|full  mutation gating (default readonly)
--include-writes           alias for --mode mutate
--list / --list-json       list suites/tests (JSON includes catalog metadata)
--fail-on-unmapped         fail tests without catalog metadata
--headed                   show Chromium
--anonymous                skip shared SSO login setup
--timeout 45000            per-test timeout
--artifacts-dir DIR        custom artifact directory
--html FILE                custom HTML report path
--json FILE                custom JSON report path
--markdown FILE            optional extra Markdown report (off by default)
--ai-review                run optional AI visual review (see below)
--ai-strict                fail tests when AI marks the page as failed
```

New suites (`agent`, `lb-edge`, `journeys-alerts`,
`journeys-ops`, `design-a11y`, `forge`, `hub`) and helper modules
(`fixtures.mjs`, `selectors.mjs`) are included. `ctx` also provides
`ctx.poll(...)`, `ctx.defer(cleanup)`, `ctx.skip(reason)`, `ctx.expectStatus(...)`,
and `ctx.fixtures` for unique `e2e-<runId>` seeding/teardown.

Environment overrides:

| Variable | Default |
|---|---|
| `STRATA_E2E_DOMAIN` | `strata.local` |
| `STRATA_E2E_GUARDIAN_URL` | `http://guardian.<domain>` |
| `STRATA_E2E_DOCTOR_URL` | `http://doctor.<domain>` |
| `STRATA_E2E_MONOFS_URL` | `http://monofs.<domain>` |
| `STRATA_E2E_KESTREL_URL` | `http://kestrel.<domain>` |
| `STRATA_E2E_ATLAS_URL` | `http://atlas.<domain>` |
| `STRATA_E2E_ATLAS_GATEWAY_URL` | `http://atlas-gateway.<domain>` |
| `STRATA_E2E_AUTHENTIK_URL` | `http://authentik.<domain>` |
| `STRATA_E2E_AGENT_URL` / `STRATA_E2E_LB_URL` | optional Agent/LB Edge URLs (port-forward) |
| `STRATA_E2E_FORGE_URL` / `STRATA_E2E_HUB_URL` | optional Forge/Hub surfaces |
| `STRATA_E2E_GRAFANA_URL` / `STRATA_E2E_PROMETHEUS_URL` | `http://grafana.<domain>` / `http://prometheus.<domain>` |
| `STRATA_E2E_USER` | `akadmin` |
| `STRATA_E2E_PASSWORD` | auto-resolved from the `authentik` Secret, else `password` |
| `STRATA_E2E_MODE` | `readonly` (default) / `mutate` / `full` |
| `STRATA_E2E_INCLUDE_WRITES` | `1` alias for mutate mode |
| `STRATA_E2E_MAINTAINER_USER/PASSWORD`, `STRATA_E2E_VIEWER_USER/PASSWORD`, `STRATA_E2E_NO_PARTITION_USER/PASSWORD` | optional multi-persona credentials |
| `STRATA_E2E_CHROMIUM_PATH` | uses Playwright's installed Chromium; optional override |

Tokens (`MONOFS_TOKEN`, `DOCTOR_BREAK_GLASS_TOKEN`, `AGENT_API_TOKEN`,
`ATLAS_TOKEN`, etc.) are resolved from the live `strata-secrets` Secret with
`.strata/dev.env` fallback; they are never logged. See
[`docs/testing/load-runbook.md`](../../docs/testing/load-runbook.md).

## AI-assisted UI review (optional)

The framework has a provider-agnostic AI hook using an OpenAI-compatible
`/chat/completions` vision endpoint. Built-in presets:

| Provider | Endpoint | Default model | Key variables |
|---|---|---|---|
| `deepseek` | `https://api.deepseek.com` | `deepseek-flash` | `DEEPSEEK_KEY` / `STRATA_E2E_AI_KEY` |
| `opencode` | `https://opencode.ai/zen/v1` | `deepseek-v4.1-flash` | `OPEN_CODE` / `STRATA_E2E_AI_KEY` |
| `openai` | `https://api.openai.com/v1` | `gpt-4o-mini` | `OPENAI_API_KEY` / `STRATA_E2E_AI_KEY` |

DeepSeek Example (reads the key from an existing env file without copying it
into the repository):

```bash
STRATA_E2E_AI_PROVIDER=deepseek \
STRATA_E2E_AI_ENV_FILE=~/aiprojects/swing_agent/env \
STRATA_E2E_PASSWORD="$(kubectl -n authentik get secret authentik \
  -o jsonpath='{.data.AUTHENTIK_BOOTSTRAP_PASSWORD}' | base64 -d)" \
node run.mjs --ai-review
```

Other OpenAI-compatible vision endpoints work with:

```bash
export STRATA_E2E_AI_URL=http://127.0.0.1:11434/v1
export STRATA_E2E_AI_MODEL=qwen2.5vl:7b
export STRATA_E2E_AI_KEY=
node run.mjs --ai-review
```

When enabled:

1. every screenshot is sent to the vision model for visual QA (blank/error
   pages, overlap/clipping, contrast, broken layout, stuck loading, empty
   charts) with strict JSON output;
2. failed tests send the failure screenshot + console/network/HTTP error
   context for AI triage (`product-bug` vs `test-issue` vs `environment`);
3. findings are attached to `report.html` and `report.json`; use `--ai-strict`
   if AI `fail` verdicts should fail the run.

No screenshots leave the machine unless `STRATA_E2E_AI_URL` is explicitly
configured.

## Adding tests

Suites live in `suites/*.mjs` and export `{ name, tests: [{ name, app,
anonymous, timeout, viewport, run(ctx) }] }`. The `ctx` object exposes:

- `open(app, route)`, `settle(ms)`, `screenshot(label)`, `a11ySnapshot(label)`
- `checkLayout({ minText, maxOverflow, maxLoadMs, allowLoading, ... })`
- `apiRequest(app, path)` / `apiJson(app, path)`
- `assert`, `equal`, `includes`, `hasText`, `visibleText`
- `note(key, value)` for report metadata
