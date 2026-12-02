# Tier A coverage + diff coverage + hub dashboard

Status: implementation plan
Measured: 2026-11-29
Policy: [`hub/scripts/coverage_policy.json`](https://github.com/radryc/hub/blob/main/scripts/coverage_policy.json)
Dashboard: `/coverage/` on the hub

## 1. Objective

Two merge gates, one public dashboard:

1. **Tier A target:** Tier A packages aim for **≥ 90% statement coverage**, ratcheted by test growth. A strict 90% is not a day-one merge blocker while a module is still climbing.
2. **Diff gate:** every pull request covers **≥ 90% of the statements it changes**.
3. **Hub:** publish the latest main-branch snapshot at `stratasre.com/coverage/`, including the exclusions and the measurement method.

Tier B targets 75% and must not regress. Generated code, `cmd/*`, provider adapters, FUSE glue, and UI are excluded from the unit gate and covered by separate integration jobs.

The point of Tier A is that a regression there is a correctness, security, or data-loss incident, not a rendering bug. A single module-average gate would let a critical package rot while a large, easy package keeps the average green. The ratchet keeps that focus without freezing every merge until 90% is reached.

---

## 2. Tier A definition

Tier A is the request, security, and data path. The canonical list is `hub/scripts/coverage_policy.json`; each repository vendors the subset that applies to it.

| Module | Tier A packages (prefixes) |
|---|---|
| MonoFS | `internal/router`, `internal/server`, `internal/storage/blob`, `internal/storage/logengine`, `internal/storage/workspacestore`, `internal/cache`, `internal/sharding`, `internal/workspacebundle`, `pkg/authz` |
| Guardian | `internal/forge/{validate,plan,policy}`, `internal/orchestrator`, `internal/store/fs`, `internal/pusher/{runtime,probes}`, `internal/domain`, `internal/sets`, `internal/registry`, `internal/versioning` |
| Doctor | `internal/{query,alerting,federation,proxy,incident,ingest,wal,ruler,quota,privacy,otlp,auth,access,netguard,identity}` |
| LB-Edge | `pkg/{proxy,registry,k8sagent}`, `internal/tlsutil` |
| KVS | `internal/store/local`, `internal/service/grpcapi`, `pkg/raftstore`, `pkg/grpcserver`, `internal/versioning` |
| sqlagregator | `internal/{sql,plan,rewrite,merge,dialect,value,selector,execute,catalog,ast}` |
| cfg | root package |
| k8s-top | `internal/{scrape,config,telemetry}` |
| compressor | `stream`, `codec`, `model`, `drift`, `internal/train`, `store/fs` |
| packager | root + `pipeline` |
| prefetcher / sse / tlsx | root (+ `pki` for tlsx) |
| Agent + Nightwatch | `backend/app/{nightwatch,agent,llm,auth,security,telemetry}` |

Excluded from the unit gate (reported separately):

- generated protobuf (`*.pb.go`, `*_grpc.pb.go`, `zz_generated*`);
- `cmd/*` entrypoints;
- provider adapters: AWS/GCP/K8s/Docker pushers, `awsread`/`awsscan`, FUSE, git, fetcher, registry, ClickHouse, `store/{aws,gcp,monofs}`;
- UI/TUI renderers (`guardian/internal/ui`, `stratactl/internal/tui`, `monofs/internal/router/ui.go`);
- `agent/backend/app/terminal` (process execution).

---

## 3. Gate mechanics

### 3.1 Tier A target (per PR + main)

For Go repositories:

```bash
go test ./... -coverpkg=./... -covermode=atomic -coverprofile=cover.out
python3 scripts/tier_a_gate.py \
  --profile cover.out \
  --policy coverage_policy.json \
  --tier-a-min 90
```

`tier_a_gate.py` groups the profile by package and ignores the exclusion list. Until a package reaches the target it is reported as **below-target** on the hub; once a package is at ≥90% it joins the required set and exits non-zero on regression. A package with no profile data is a failure, not a pass. Test counts are part of the published snapshot so growth is visible alongside coverage.

For Agent (Python):

```bash
coverage run --source=backend/app -m unittest discover -s tests
coverage report --fail-under=0        # produce data, do not gate globally
python3 scripts/tier_a_gate.py \
  --coverage-json coverage.json \
  --policy coverage_policy.json \
  --tier-a-min 90
```

### 3.2 Diff coverage gate (per PR)

Convert the Go profile to Cobertura, then use `diff-cover` against the merge base:

```bash
go install github.com/t-yuki/gocover-cobertura@latest
gocover-cobertura < cover.out > coverage.xml
diff-cover coverage.xml \
  --compare-branch "origin/${BASE_REF}" \
  --fail-under 90 \
  --diff-range-notation .. \
  --show-uncovered
```

Python:

```bash
coverage xml -o coverage.xml
diff-cover coverage.xml --compare-branch "origin/${BASE_REF}" --fail-under 90
```

Diff coverage is what stops "coverage goes up while this PR is untested". It also does not punish a PR for unrelated legacy gaps.

### 3.3 Branch protection

Required checks per repository:

- `coverage / diff` (diff-cover) — required.
- `coverage / tier-a` (per-package target) — required for packages already at ≥90%, report-only while a package is ratcheting up.
- existing test/lint jobs — required.

Start Tier A in report-only mode for one week, fix flaky profiles, then lock the packages that already meet the target. `no-data` is a failure.

### 3.4 Baseline ratchet

Tier B does not need 90%, but must not fall:

- check in `coverage-baseline.json` with the current per-package percentages;
- fail a PR if a package drops more than 0.5 points;
- ratchet Tier B 75 → 80 → 85 over time.

---

## 4. Rollout plan

### Week 1 — measurement, report-only

- Add `coverage_policy.json`, `tier_a_gate.py`, and the PR workflow to each repository.
- Run both gates with `continue-on-error: true`; collect the first 20 PRs.
- Fix profile noise (packages that fail to build under `-coverpkg`, slow suites).
- Publish the first hub snapshot.

### Week 2 — enable diff coverage

- Make the diff gate required. It has the highest signal-to-noise ratio and does not require a coverage program.
- Keep Tier A report-only.
- Add the hub page and nightly workflow.

### Weeks 3–12 — Tier A ratchet

Do not gate at 90% on day one for packages far below it. Use a per-package ratchet:

1. Packages already ≥90: required immediately.
2. Packages 75–89: raise by 2–3 points per sprint; add to the required set when they cross 90.
3. Packages <75: set a target date and an owner; they are visible on the hub but not merge-blocking until they enter the ratchet.

Current snapshot (5,400 tests; Core/Tier A 65.9%, logic 64.1%, raw 51.8%):

| Module | Tests | Core (Tier A) | Logic | Raw | Notes |
|---|---:|---:|---:|---:|---|
| MonoFS | 1,901 | 62.4% | 59.9% | 42.5% | router + server are the bulk |
| Guardian | 1,557 | 69.4% | 64.3% | 51.0% | forge/orchestrator/store |
| Doctor | 1,003 | 64.9% | 64.6% | 60.5% | query + alerting + federation |
| LB-Edge | 83 | 59.3% | 64.1% | 40.0% | proxy + registry |
| KVS | 58 | 62.5% | 63.1% | 43.3% | local store + grpcapi |
| sqlagregator | 221 | 90.2% | 89.4% | 89.4% | core at 90; dialect/merge next |
| cfg | 32 | 76.2% | 76.2% | 76.2% | cloud upload seam |
| k8s-top | 39 | 94.2% | 94.2% | 76.0% | core at 90 |
| compressor | 60 | 77.5% | 77.5% | 70.4% | stream |
| packager | 76 | 75.3% | 75.3% | 75.3% | storage |
| prefetcher | 5 | 79.0% | 79.0% | 79.0% | small |
| sse | 49 | 81.2% | 81.2% | 81.2% | small |
| tlsx | 19 | 77.9% | 77.9% | 68.4% | pki |
| Agent + Nightwatch | 297 | 61.1% | 60.7% | 59.6% | tools + RCA + SRE flow |

### Ongoing

- Quarterly `go-mutesting` on Tier A packages.
- Re-review the exclusion list; code that moves out of an adapter into logic must enter the denominator.
- If a Tier A package is split, the policy must be updated in the same PR.

---

## 5. Hub dashboard

### 5.1 What is published

`hub/landing/coverage/index.html` fetches `hub/landing/coverage/data.json`:

```json
{
  "schema": 1,
  "generated_at": "2026-11-29T11:00:00Z",
  "commit": "5ae38ea",
  "source": "github-actions/nightly",
  "policy": { "tier_a_target": 90, "tier_b_min": 75, "diff_min": 90 },
  "totals": {
    "tier_a": { "statements": 77795, "covered": 49091, "pct": 63.1 },
    "tier_b": { "statements": 22125, "covered": 12809, "pct": 57.9 },
    "logic":  { "statements": 99920, "covered": 61900, "pct": 61.9 },
    "raw":    { "statements": 156584, "covered": 78886, "pct": 50.4 },
    "tests":  { "count": 4171, "modules": 14 }
  },
  "modules": [
    {
      "name": "monofs",
      "title": "MonoFS",
      "language": "Go",
      "tests": 1432,
      "status": "below-target",
      "tier_a": { "statements": 24494, "covered": 14867, "pct": 60.7 },
      "logic":  { "statements": 31293, "covered": 18321, "pct": 58.5 },
      "raw":    { "statements": 56978, "covered": 23807, "pct": 41.8 },
      "packages": [
        {
          "package": "github.com/radryc/monofs/internal/router",
          "tier": "A",
          "statements": 11260,
          "covered": 5888,
          "pct": 52.3,
          "missed": 5372,
          "status": "fail"
        }
      ]
    }
  ],
  "missing": []
}
```

Tests are executed test cases, not files: `go test ./... -json` for Go
(counting pass/fail/skip events, including subtests) and
`unittest.TestLoader().discover` for Agent. The dashboard shows
**Core (Tier A)** and **Logic (Core + Tier B)**; the raw profile stays in
`data.json` for diagnostics but is not a headline number.

The page renders:

- headline Core (Tier A) / Logic / Tests / last measured;
- per-module table with Tests, Core, Logic, status, filter and search;
- every Tier A package sorted by missed statements;
- exclusions, method, and freshness.

### 5.2 How it stays current

`hub/.github/workflows/coverage.yml`:

- nightly at 03:17 UTC and `workflow_dispatch`;
- a Go matrix checks out each public repository, runs `go test ./... -coverpkg=./...`, and uploads one profile per module;
- a Python job runs `coverage.py` on `agent/backend/app`;
- the report job downloads all profiles, runs `hub/scripts/coverage_report.py`, commits `landing/coverage/data.json`, and Cloudflare Pages redeploys.

A failed test suite does not block the snapshot: the module is marked `no-data` (or keeps its previous profile until the next successful run). The page never silently treats missing data as a pass.

### 5.3 “Live” — what you actually get

The hub is a static Cloudflare Pages deployment, so there is no server-side query per visit.

| Option | Freshness | Infra | Recommendation |
|---|---|---|---|
| Committed JSON + Pages deploy | last nightly/manual run | none extra | **default** |
| Pages Function + KV, CI `PUT`s JSON | last CI run, no redeploy | KV namespace + API token + Function | if you need updates between deploys |
| Real-time per request | not meaningful | — | avoid; coverage only exists after tests finish |

Per-PR diff coverage is a gate in each repository, not a hub metric. The hub shows the latest main-branch snapshot; the PR check name is the public proof.

To preview locally:

```bash
cd hub/landing
python3 -m http.server 8000
# http://localhost:8000/coverage/
```

The page requires `data.json` to be served from `/coverage/data.json`; the included snapshot works without any backend.

---

## 6. Ownership and cadence

- Each repository owns its `coverage_policy.json` and PR workflow.
- The hub owns the aggregate policy, the snapshot workflow, and the page.
- Weekly: review newly failing Tier A packages and the `no-data` list.
- Monthly: publish the Tier A delta on the hub (the page shows the current absolute number; the commit history shows the trend).
- Quarterly: mutation-test the top five Tier A packages.

## 7. Risks

- **Coverage theatre:** a 90% gate can be satisfied with assertion-free tests. Diff coverage + mutation checks + review are the mitigations.
- **Exclusion creep:** moving painful code into “adapters” lowers the denominator. The exclusion list is versioned and reviewed quarterly.
- **Flaky profiles:** `-coverpkg=./...` is slower and can expose build-tag issues. Report-only for one week before enforcing.
- **Static snapshot confusion:** users may read the page as real-time. The page states the timestamp, commit, and source; the method section explains the difference.
- **Nightly failures:** provider tests may need Docker/kind. The report marks missing data instead of failing the whole snapshot; per-repo unit suites remain the gate.
