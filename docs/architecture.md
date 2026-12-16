# Strata repository architecture

> **Legacy bootstrap docs.** The shell bootstrap (`scripts/bootstrap.sh`,
> `dev-kind-up.sh`, `k8s-up.sh`, `bootstrap/`) has been retired and archived.
> Use [install.md](install.md) and `strata up` for the supported path. Commands and
> paths below are historical.


This repository is the public entry point for the Strata platform. It does not
contain the engines; it contains the bootstrap scripts, reference manifests,
examples, and the documentation that ties the component repositories together.

## Scope

| In this repository | In the component repositories |
|---|---|
| Bootstrap and teardown scripts for kind, Kubernetes, and AWS | MonoFS, SQLAggregator, Guardian, Doctor, LB, Agent, KVS, CFG, Packager, k8s-top, AWS CDK |
| Reference Kubernetes manifests under `bootstrap/k8s/` | Guardian partition definitions owned by each component |
| A prepared application partition under `bootstrap/partitions/` | Runtime images and binaries |
| Public documentation under `docs/` | Component architecture, security, and operating guides |
| `repos.txt` build order and the `clone.sh` helper | — |

## Repository layout

```text
deploy/
  helm/strata/               portable Helm chart (substrate + partition bundles)
  bootstrap/                 bootstrap image and partition push scripts
  partitions/legacy-observability/  legacy-observability bundle baked into the image
examples/
  aws-app/                   sample application for the AWS deployment
  multicloud-monitoring/     AWS + GCP + k8s deployment authored as GitOps state
  onboarding-app/            sample application for the onboarding flow
scripts/
  clone.sh                   clone component repositories as siblings
  local-images.sh            build sibling images for `strata up --local`
  strata-demo.py             guided feature tour
docs/                        operator guides and this architecture document
repos.txt                    component repositories in build order
```

## Platform topology

The platform spans six planes. The public bootstrap starts the three core
planes (MonoFS, Guardian, and Doctor); LB, Atlas, and Agent run from their own
repositories or opt-in chart toggles. Each plane is one or more component repositories:

```mermaid
flowchart TB
    subgraph Bootstrap[This repository]
        SCRIPTS[scripts/*.sh]
        MANIFESTS[bootstrap/k8s]
        PARTITIONS[bootstrap/partitions]
    end

    subgraph Core[Core planes]
        MONOFS[MonoFS<br/>source + state + telemetry]
        GUARDIAN[Guardian<br/>compile / reconcile / apply]
        DOCTOR[Doctor<br/>OTLP / privacy / query]
        LB[lb<br/>registry + TCP proxy]
        AGENT[Agent<br/>tools + approval gates]
    end

    TARGETS["Guardian-deployed workloads"]

    SCRIPTS --> MANIFESTS
    SCRIPTS --> PARTITIONS
    MANIFESTS --> MONOFS
    MANIFESTS --> GUARDIAN
    MANIFESTS --> DOCTOR
    PARTITIONS -->|guardianctl push| GUARDIAN
    GUARDIAN -->|DIFF / CHECK / APPLY| TARGETS
    GUARDIAN -->|self-telemetry| DOCTOR
    DOCTOR -->|telemetry chunks| MONOFS
    LB -->|TCP routes| TARGETS
    AGENT -->|reads| MONOFS
    AGENT -->|reads/writes| GUARDIAN
    AGENT -->|reads| DOCTOR
```

`bootstrap/k8s` starts MonoFS, Guardian, and Doctor directly. The component
partitions under each engine repository are then ingested into MonoFS and
imported by Guardian; they observe the bootstrap workloads and add probes
instead of creating duplicate deployments.

## Bootstrap flow

1. `scripts/clone.sh` reads `repos.txt` and clones each component as a sibling
   directory. The Go `replace` directives in MonoFS, Guardian, Doctor, and CFG
   expect this layout; MonoFS additionally needs a `../sqlagregator` checkout.
2. `make strata` builds the installer; `./bin/strata up --local` builds the
   sibling images, creates the kind cluster, installs ingress-nginx and
   metrics-server, and installs the Helm chart with the local image tag.
3. The chart keeps only the substrate (MonoFS, Guardian, secrets, ingress) and
   ships per-component partition bundles. Its post-install Job pushes the
   legacy-observability, observe-only substrate, and Guardian-owned platform partitions.
4. `./bin/strata up --cluster existing` repeats the chart install against an
   existing kubeconfig.
5. Applications are onboarded with `guardianctl repo import` (or the Guardian
   UI); the AWS control plane is deployed with `./deploy.sh` in the `aws`
   repository.

## Component responsibilities

| Repository | Responsibility |
|---|---|
| `monofs` | Distributed filesystem, Git workspace, source/state/log-engine plane |
| `sqlagregator` | Federated SQL coordinator for CloudWatch, BigQuery, ClickHouse, and DuckDB; used by MonoFS |
| `guardian` | Declarative deployment control plane: partitions, intents, typed assets, reconciliation, drift |
| `doctor` | Privacy-first telemetry backend: OTLP ingest, HMAC tokenization, trace/log/metric query, alerts |
| `lb` | L4 registry and TCP proxy (LB-Edge) |
| `atlas` | Capacity plane: placement plans over clusters and API/LLM pools, spillover, virtual keys, drain/freeze, MonoFS `/atlas/v1` state |
| `agent` | Assistance plane: platform questions, incident investigation, approval-gated changes |
| `kvs` | Raft-replicated versioned KV backing Guardian and MonoFS state |
| `cfg` | Two-tier versioned config store over KVS and packager |
| `packager` | Encrypted, compressed object-store archives with random access |
| `k8s-top` | Kubernetes pod/container metrics exporter with Guardian identity labels |
| `aws` | CDK project deploying MonoFS and Guardian to ECS Fargate |

## Versioning and release model

Each component repository is versioned independently with semantic tags
(`vMAJOR.MINOR.PATCH`) and a GitHub release. `repos.txt` lists the recommended
build order, not a lockstep version set. The bootstrap pulls component source
at build time, so a deployment is reproducible from the clones created by
`clone.sh`.

## Related documentation

- [Post-Quantum Encryption Architecture](post-quantum.md) — FIPS 203 ML-KEM-768/1024 TLS, ML-KEM DEK wrapping, ML-DSA-65 commit & backup signatures, and rollout guide
- [Platform architecture set](architecture/README.md) — component topology, flows, and shared contracts
- [Platform overview](architecture/platform-overview.md) — what each plane and component does, and how they connect
- [Local kind stack](local-kind.md)
- [Kubernetes deployment](kubernetes.md)
- [AWS deployment](aws.md)
- [Access and login](access-and-login.md)
- [Application onboarding](onboarding-application.md)
- [Prepared bootstrap partition](bootstrap-partition.md)
