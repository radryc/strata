# Strata

**One self-hosted surface for your source code, deployments, traffic, telemetry, and AI assistance.**

[Get Started](docs/getting-started.md) · [Website](https://stratasre.com) · [Live Demo](https://stratasre.com/demo/) · [Architecture](https://stratasre.com/architecture/) · [Docs](docs/README.md) · [Product Hub](https://github.com/radryc/hub)

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Status: pre-1.0](https://img.shields.io/badge/status-pre--1.0-orange)

Strata is an open-source platform (Apache-2.0) that connects six infrastructure
planes on one shared storage and control fabric. It deploys and operates
workloads across **Kubernetes, AWS, and GCP**, observes them with a
privacy-first telemetry backend, routes traffic to them, and lets an
approval-gated AI assistant help run the whole thing.

- Self-hosted, with no hosted tier, seat pricing, or usage meter
- Native **post-quantum encryption** across transport, key wrapping, commit signing, and backups (ML-KEM, ML-DSA, SHA3-256)
- Declarative desired state, no external database for the control plane

## The six planes

| Plane | Component | What it does |
| --- | --- | --- |
| Source + storage | [MonoFS](https://github.com/radryc/monofs) | Writable virtual monorepo over Git repos; stores platform state, OCI images, search indexes, and telemetry chunks |
| Deployment | [Guardian](https://github.com/radryc/guardian) | Zero-DB declarative control plane: compiles desired state into typed assets and runs `DIFF → CHECK → APPLY` against Kubernetes, AWS, GCP, Docker, or local targets |
| Observability | [Doctor](https://github.com/radryc/doctor) | Privacy-first OTLP backend: redacts secrets and tokenizes PII/PCI before the WAL; serves traces, logs, metrics, recording rules, and SLOs |
| Traffic | [LB-Edge](https://github.com/radryc/lb) | L4 service registry and TCP proxy with KVS-backed drains |
| Capacity | [Atlas](https://github.com/radryc/atlas) | Multi-cloud capacity brokerage and routing: placement plans over cluster/API/LLM pools, spillover, virtual keys, and drain/freeze controls, with state in MonoFS `/atlas/v1` |
| Assistance | [Agent](https://github.com/radryc/agent) | Approval-gated platform assistant and shadow-mode Nightwatch SRE over Guardian, Doctor, and MonoFS |

```mermaid
flowchart LR
    Dev["Developer / IDE / CI"] --> MonoFS["MonoFS<br/>source · state · storage"]
    MonoFS --> Guardian["Guardian<br/>deploy · reconcile"]
    Guardian --> Workloads["Workloads<br/>Kubernetes · AWS · GCP"]
    Workloads --> LB["LB-Edge<br/>traffic"]
    LB --> Workloads
    Workloads --> Doctor["Doctor<br/>telemetry"]
    Guardian --> Doctor
    Doctor --> MonoFS
    Atlas["Atlas<br/>capacity · routing"] --> MonoFS
    Atlas --> Guardian
    Guardian --> Atlas
    Doctor --> Atlas
    Agent["Agent<br/>assistant"] --> MonoFS
    Agent --> Guardian
    Agent --> Doctor
    Agent --> Atlas
```

## Features

- **Multi-cloud deployments** — declarative partitions and intents in Terraform/HCL (no Terraform state), reconciled by Guardian with drift detection and healing; Helm for Kubernetes packaging
- **Observability & SRE** — OTLP traces/logs/metrics, recording rules, SLOs, Sentinel alerting, on-call schedules, status pages, RUM, profiles, error issues, and FinOps
- **Privacy by construction** — pre-WAL secret redaction, HMAC tokenization, metrics ACLs, and searchable symmetric encryption ([sse](https://github.com/radryc/sse))
- **Source & artifact storage** — virtual monorepo workspace, code search, OCI registry, Bazel cache, DuckDB/native log engine
- **Operations toolkit** — backups and restore drills, runbooks, chaos experiments, and supply-chain attestations
- **Capacity & routing** — Atlas placement plans across Kubernetes clusters and API/LLM providers, spillover simulation, virtual keys, budgets, and drain/freeze controls with audited MonoFS-backed state
- **Traffic routing** — L4 service registry with TCP proxying, drains, and restore
- **AI assistance** — tool-loop agent over Guardian, Doctor, and MonoFS with approval-gated mutations
- **Workspace app** — Kestrel for issues, reviews, and evidence linking, behind Authentik OIDC
- **Post-quantum security** — hybrid ML-KEM TLS 1.3 (`STRATA_TLS_PQC`), ML-KEM DEK wrapping, ML-DSA-65 commit/backup signatures. See [docs/post-quantum.md](docs/post-quantum.md)

## Quickstart (local kind or k3d)

**Prerequisites:** Docker, `kubectl`, Helm 3.12+, `kind` (or `k3d`), Go 1.24+.

```bash
git clone https://github.com/radryc/strata.git
cd strata
make strata-up        # checks/offers to install prerequisites, builds, then runs strata up
```

`make strata-up` first checks the host tools (`go`, `docker`, `kubectl`, `helm`,
`kind`) and offers to download and install anything missing before building
`./bin/strata` and running `./bin/strata up`. Use `make deps-check` for a
report-only check or `make deps` to run just the check/install step.

`strata up` creates the `strata-dev` cluster, installs `ingress-nginx`, deploys
the Helm chart, and enables Atlas capacity management by default. Add the local
hostnames to `/etc/hosts`:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local \
  fencepost.strata.local \
  atlas.strata.local atlas-gateway.strata.local" \
  | sudo tee -a /etc/hosts
```

### Access the UIs

| URL | Service | Login |
| --- | --- | --- |
| <http://authentik.strata.local> | Authentik IdP | `akadmin` / `password` (dev default) |
| <http://monofs.strata.local> | MonoFS UI | Authentik SSO |
| <http://doctor.strata.local/atlas> | Doctor UI | Authentik SSO |
| <http://atlas.strata.local> | Atlas API | `ATLAS_TOKEN` / OIDC |
| <http://kestrel.strata.local> | Kestrel | Authentik SSO |
| <http://guardian.strata.local> | Guardian UI | Authentik SSO |
| <http://fencepost.strata.local> | Fencepost VPN console | Authentik SSO (or `FENCEPOST_ADMIN_TOKEN` break-glass) |
| <http://grafana.strata.local> | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` |

Log in once at Authentik, then open MonoFS, Doctor, Kestrel, Guardian, or Fencepost. On first boot
Authentik migrations can take 1–2 minutes.

### Try the guided tour

```bash
./scripts/strata-demo.py        # browser dashboard on :19099
./scripts/strata-demo.py --cli  # terminal menu
```

The tour walks the real CLIs and APIs one feature at a time — deployments,
observability, alerts, backups, chaos, capacity, and more.

### Status and teardown

```bash
./bin/strata status
./bin/strata down
./bin/strata down --delete-cluster
```

## Install on Kubernetes

The Helm chart runs on any Kubernetes 1.28+ cluster with no `hostPath`,
`hostNetwork`, or Docker socket. Start from
[deploy/strata.example.yaml](deploy/strata.example.yaml), then:

```bash
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.4 \
  -n strata --create-namespace \
  -f strata.yaml
```

See [docs/install.md](docs/install.md) for full configuration, Atlas
multi-cluster setup, and access details. Before exposing real traffic, review
[docs/hardening.md](docs/hardening.md).

## Documentation

| Guide | What it covers |
| --- | --- |
| [docs/README.md](docs/README.md) | Documentation index |
| [docs/install.md](docs/install.md) | Helm install, configuration, UI access, tour |
| [docs/architecture.md](docs/architecture.md) | Platform topology, components, bootstrap flow |
| [docs/post-quantum.md](docs/post-quantum.md) | Post-quantum encryption architecture and rollout |
| [docs/hardening.md](docs/hardening.md) | Production security checklist |
| [docs/onboarding-application.md](docs/onboarding-application.md) | Deploy an app from its own repository |
| [docs/aws.md](docs/aws.md) | AWS ECS/Fargate control plane |

## Build from source

```bash
./scripts/clone.sh          # clones sibling repos listed in repos.txt
make strata
./bin/strata up --local     # build and load local images, install chart
```

For UI regression tests, see [`e2e/ui`](e2e/ui/README.md) (`make e2e-ui`).

## Repository map

Strata is composed of sibling repositories: MonoFS, Guardian, Doctor, LB-Edge,
Atlas, Agent, Kestrel, and shared libraries (`kvs`, `cfg`, `packager`, `sse`,
`prefetcher`, `sqlagregator`, `k8s-top`, `tlsx`, `aws`, `hub`). See the
[architecture docs](docs/architecture.md) for each component's role.

## Status

Strata is pre-1.0 and under active development by a single maintainer
([@radryc](https://github.com/radryc)). Interfaces still move. Issues and pull
requests are welcome on the individual repositories.

## License

Apache-2.0. See [LICENSE](LICENSE).
