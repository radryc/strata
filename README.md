# Strata

**One surface for your source, deployments, traffic, telemetry, and assistance.**

Strata is an open-source, self-hosted infrastructure platform (Apache-2.0) built
and maintained in the open by [@radryc](https://github.com/radryc). It connects
five planes on a single shared storage and control fabric, with native support
for Kubernetes, AWS, and GCP — no hosted tier, seat pricing, or usage meter.

**Website:** <https://stratasre.com> ·
**Interactive demo:** <https://stratasre.com/demo/> ·
**Architecture:** <https://stratasre.com/architecture/> ·
**Benchmarks:** <https://stratasre.com/benchmarks/> ·
**Security:** <https://stratasre.com/security/> ·
**Product hub:** <https://github.com/radryc/hub>

## The five planes

| Plane | Component | What it does |
| --- | --- | --- |
| Source + storage | [MonoFS](https://github.com/radryc/monofs) | Mounts Git repositories as one writable virtual monorepo, and stores platform state, OCI images, search indexes, and telemetry chunks |
| Deployment | [Guardian](https://github.com/radryc/guardian) | Zero-DB declarative control plane: compiles desired state into typed assets and runs `DIFF → CHECK → APPLY` against Kubernetes, AWS, GCP, Docker, or local targets |
| Observability | [Doctor](https://github.com/radryc/doctor) | Privacy-first OTLP backend: redacts secrets and HMAC-tokenizes PII/PCI before the WAL, and serves traces, logs, metrics, recording rules, and SLOs |
| Traffic | [LB-Edge](https://github.com/radryc/lb) | L4 service registry and TCP proxy with KVS-backed drains for routing external ports to live backends |
| Assistance | [Agent](https://github.com/radryc/agent) | Approval-gated platform assistant and shadow-mode Nightwatch SRE over Guardian, Doctor, and MonoFS |

MonoFS is the substrate. Guardian and Doctor keep their state in it. LB-Edge
routes traffic to what Guardian deploys. Agent reads all four.

```mermaid
flowchart TB
    Dev["Developer / IDE / CI"]

    subgraph Source["Source + storage plane"]
        MonoFS["MonoFS<br/>workspace · state · logengine"]
    end

    subgraph Deploy["Deployment plane"]
        Guardian["Guardian<br/>compile · reconcile · apply"]
    end

    subgraph Traffic["Traffic plane"]
        LB["lb-edge<br/>registry · TCP proxy"]
    end

    subgraph Observe["Observability plane"]
        Doctor["Doctor<br/>OTLP · privacy · query"]
    end

    subgraph Assist["Assistance plane"]
        Agent["Agent<br/>tools · Nightwatch · approvals"]
    end

    Workloads["Guardian-deployed workloads"]

    Dev -->|"mount / edit / publish"| MonoFS
    MonoFS -->|"repos + desired state"| Guardian
    Guardian -->|"DIFF · CHECK · APPLY"| Workloads
    Workloads -->|"endpoints"| LB
    LB -->|"TCP traffic"| Workloads
    Workloads -->|"OTLP"| Doctor
    Guardian -->|"self-telemetry"| Doctor
    Doctor -->|"telemetry chunks"| MonoFS
    Agent -->|"read / search"| MonoFS
    Agent -->|"status / approved actions"| Guardian
    Agent -->|"logs / traces / metrics"| Doctor
```

---

## Install on a dev machine

Run the full Strata stack locally on `kind` or `k3d` with published multi-arch
images (`linux/amd64`, `linux/arm64`).

### Prerequisites

- Docker
- `kubectl` and Helm 3.12+
- `kind` (or `k3d` for k3s parity)
- Go 1.26+ (to build the thin `strata` installer CLI)

### Quickstart (`kind`)

```bash
git clone https://github.com/radryc/strata.git
cd strata
make strata            # builds ./bin/strata
./bin/strata up
```

`strata up` creates the `strata-dev` kind cluster (binding host ports 80/443),
installs `ingress-nginx`, installs the Helm chart, and runs the Core SRE
post-install Job.

For k3s parity (Traefik ingress, ServiceLB, and `local-path` storage included):

```bash
./bin/strata up --cluster k3d
```

Add the local Ingress hostnames to `/etc/hosts`:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local" \
  | sudo tee -a /etc/hosts
```

### Access the UIs

| URL | Service | Login |
| --- | --- | --- |
| <http://authentik.strata.local> | Authentik IdP | `akadmin` / `password` (dev default) |
| <http://monofs.strata.local> | MonoFS UI | Authentik SSO |
| <http://doctor.strata.local> | Doctor UI | Authentik SSO |
| <http://kestrel.strata.local> | Kestrel | Authentik SSO |
| <http://guardian.strata.local> | Guardian UI | Direct (enable OIDC in production) |
| <http://grafana.strata.local> | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| <http://prometheus.strata.local> | Prometheus | Direct |

Log in once at <http://authentik.strata.local>, then open MonoFS, Doctor, or
Kestrel — they redirect through Authentik and back.

Retrieve the generated Grafana admin password:

```bash
kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.GRAFANA_ADMIN_PASSWORD}' | base64 -d
```

For services without an Ingress (such as the Agent UI or LB-Edge registry), use
`kubectl port-forward` — see [docs/install.md](docs/install.md#access).

### Status and teardown

```bash
./bin/strata status
./bin/strata down
./bin/strata down --delete-cluster
```

---

## Install on a real Kubernetes cluster

The Helm chart is portable across any Kubernetes 1.28+ cluster (k3s, Hetzner,
DOKS, EKS, GKE, OKE, or on-prem) with no `hostPath`, `hostNetwork`, Docker
socket, or host port mappings.

### Prerequisites

- Kubernetes 1.28+ and `kubectl`
- Helm 3.12+
- A default `StorageClass` (or set `monofs.storageClassName` / `kestrel.storageClassName`)
- An `IngressClass` (`nginx`, `traefik`, or your cloud ingress controller)
- DNS records and TLS certificates for your chosen domain

### 1. Configure values

Start from [deploy/strata.example.yaml](deploy/strata.example.yaml) (every knob
is documented in [deploy/helm/strata/values.yaml](deploy/helm/strata/values.yaml)):

- Replace `*.strata.local` in `ingress.hosts`, `authentik.host`, `kestrel.host`,
  and `auth.oidc.*` with your real domain.
- Set `ingress.className` (leave empty to use the cluster default) and enable
  `ingress.tls`.
- Override all development Authentik credentials (`authentik.secretKey`,
  `postgresPassword`, `bootstrapPassword`, `bootstrapToken`, `oidcClientSecret`)
  and matching `kestrel.oidc.clientSecret` / `auth.oidc.clientSecret`.
- For production, manage secrets externally with `secrets.create=false` and
  `secrets.existingSecret=<your-secret>`.

### 2. Install from the OCI chart

No git clone is required:

```bash
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.4 \
  -n strata --create-namespace \
  -f strata.yaml
```

Or install from a local checkout using the `strata` CLI:

```bash
./bin/strata up \
  --cluster existing \
  --kubeconfig ~/.kube/cluster.yaml \
  --values strata.yaml
```

> **Note:** If your environment requires authentication to GHCR, run
> `helm registry login ghcr.io` and attach a `docker-registry` pull secret via
> `images.pullSecrets` (or patch the namespace's default ServiceAccount). See
> [docs/install.md](docs/install.md) for details.

Before exposing a cluster to real traffic, review
[docs/hardening.md](docs/hardening.md) and the
[Production Installation Guide](https://github.com/radryc/hub/blob/main/PRODUCTION.md)
for OIDC enforcement, TLS/mTLS, RBAC scoping, SSRF protection, and secret
management.

---

## Guided feature tour

Once `strata up` is running, the repository ships an interactive walkthrough
that exercises the real CLIs and APIs one feature at a time:

```bash
./scripts/strata-demo.py          # menu
./scripts/strata-demo.py --all --yes
./scripts/strata-demo.py --list
make demo
```

The tour walks `RUN → CHECK → PUSH → SEE` for:

| Step | What you see |
|---|---|
| Overview | cluster, Helm release, every partition, MonoFS health, UIs |
| Desired state | partition → intent → assets → MonoFS files |
| Control loop | push a Compute partition, probe it, drift it, watch Guardian heal, LB route + drain/restore |
| MonoFS | storage nodes, repositories, fetchers, monorepo view, upload/read |
| Doctor | OTLP ingest, trace/log discovery, Guardian probes, recording rules, SLOs |
| Agent | personas, tool catalog, model profiles, Nightwatch |
| Backup | trigger the backup CronJob and read the verified manifest |
| More | asset catalog, assignments, tags, rollouts, LB inventory, drains |
| Cleanup | remove the ephemeral demo partition, SLO, and rule group |

The only writes are the `strata-demo` partition, a tiny demo MonoFS upload, a
demo SLO/rule group, and one backup Job. Port-forwards are created and cleaned
up automatically. Run it from the workspace checkout: it uses the sibling
repos' CLIs (`guardianctl`, `monofs-admin`, `lbctl`, `doctor-slo`) and builds
missing ones into a temporary directory.

---

## What gets installed

| Layer | Components | Values toggle |
| --- | --- | --- |
| Bootstrap substrate (Helm) | MonoFS (server, router, fetcher, search, DuckDB logquery), Guardian (daemon + k8s pusher), shared Secret, ingress | `monofs.*`, `ingress.*` |
| Guardian-owned partitions | Valkey, Authentik, Doctor (ingest, query, sentinel, rules, oncall, status), LB-Edge, Agent (frontend + backend), Kestrel | `valkey.enabled`, `authentik.enabled`, `doctor.rules.enabled`, `lb.enabled`, `agent.enabled`, `kestrel.enabled` |
| Observe-only partitions | `guardian`, `monofs`, `monofs-search` (adopt the Helm substrate workloads) | `partitions.platform.enabled` (on by default) |
| Core SRE partition | `k8s-top`, Prometheus, Grafana (pushed through Guardian by the post-install Job) | `coreSre.enabled` (on by default) |
| Identity & SSO | Authentik (server, worker, Postgres, Redis) + `monofs` OAuth2 blueprint | `authentik.enabled`, `auth.oidc.enabled` (on by default) |
| Workspace app | Kestrel with OIDC login | `kestrel.enabled` (on by default) |
| Production add-ons | Scheduled `age`-encrypted backups + restore drills (`monofs-backup`), Chaos Mesh worker (`guardian-chaos`), standalone runbook worker (`guardian-runbook`) | `backup.enabled`, `chaos.enabled`, `runbook.worker.enabled` (off by default) |

---

## Cloud targets & onboarding apps

- **AWS ECS/Fargate control plane:** deploy `StrataStack` and `AwsPusherStack`
  with the public CDK project in the `aws` repository (`./deploy.sh`). See
  [docs/aws.md](docs/aws.md).
- **GCP workload target:** attach `guardian-pusher-gcp` to a Kubernetes or AWS
  control plane to reconcile GCP resources via OpenTofu and Cloud Asset
  Inventory. See the
  [Production Installation Guide](https://github.com/radryc/hub/blob/main/PRODUCTION.md#6-gcp-workload-target).
- **Onboard an application repository:** add a `guardian/partitions/<name>`
  bundle to your app repo and import it with `guardianctl repo import` or the
  Guardian UI. See [docs/onboarding-application.md](docs/onboarding-application.md).

---

## Build from source (contributors)

To hack on the platform locally and load your own images into `kind` or `k3d`:

```bash
git clone https://github.com/radryc/strata.git
cd strata
./scripts/clone.sh
```

`scripts/clone.sh` clones the public sibling repositories listed in
[repos.txt](repos.txt) next to `strata/`, including `sqlagregator` (MonoFS
resolves `../sqlagregator` via `go.mod`).

Then build all sibling images, load them into the local cluster, and install the
chart with `images.tag=dev`:

```bash
make strata
./bin/strata up --local
```

Pass `--dry-run` to preview the commands without executing them.

> The old shell bootstrap (`scripts/bootstrap.sh`, `dev-kind-up.sh`, and
> `bootstrap/`) has been archived under `legacy/`. The Helm chart and `strata`
> CLI are the supported install path.

---

## Repository map

| Repository | Language | Role |
| --- | --- | --- |
| [monofs](https://github.com/radryc/monofs) | Go | Distributed filesystem and source plane: virtual monorepo, session VCS, search, OCI registry, Bazel cache, DuckDB/native log engine |
| [guardian](https://github.com/radryc/guardian) | Go | Declarative deployment control plane: partitions, intents, typed assets, drift detection, pushers (Kubernetes, AWS, GCP, Docker), runbooks, chaos |
| [doctor](https://github.com/radryc/doctor) | Go | Privacy-first telemetry backend: OTLP ingest, HMAC tokenization, recording rules, Sentinel alerting, on-call, Grafana-compatible query APIs |
| [lb](https://github.com/radryc/lb) | Go | L4 load balancer (LB-Edge): service registry, TCP proxy, KVS-backed drains |
| [agent](https://github.com/radryc/agent) | Python / TypeScript | Assistance plane: tool loop over Guardian, Doctor, and MonoFS, approval-gated mutations, shadow-mode Nightwatch SRE |
| [kestrel](https://github.com/radryc/kestrel) | Go | Workspace application with Authentik OIDC integration |
| [sqlagregator](https://github.com/radryc/sqlagregator) | Go | Two-phase federated SQL coordinator for CloudWatch, BigQuery, ClickHouse, and MonoFS DuckDB |
| [prefetcher](https://github.com/radryc/prefetcher) | Go | Self-learning predictive query cache for telemetry workloads |
| [sse](https://github.com/radryc/sse) | Go | Searchable symmetric encryption library used by MonoFS |
| [kvs](https://github.com/radryc/kvs) | Go | Embedded Raft key-value store backing Guardian, MonoFS, and LB-Edge state |
| [cfg](https://github.com/radryc/cfg) | Go | Versioned configuration store with KVS hot tier and encrypted archives |
| [packager](https://github.com/radryc/packager) | Go | Encrypted, compressed object-store archives with O(1) random access |
| [k8s-top](https://github.com/radryc/k8s-top) | Go | Kubernetes pod/container metrics exporter annotated with Guardian labels |
| [aws](https://github.com/radryc/aws) | TypeScript | AWS CDK project deploying MonoFS, Guardian, and optional ObservabilityStack to ECS Fargate |
| [hub](https://github.com/radryc/hub) | HTML / Python | Product website (`stratasre.com`), interactive demo, benchmarks, coverage dashboard, and production guide |

---

## Documentation

- [docs/install.md](docs/install.md) — Full Helm install, configuration, port-forwarding, and Core SRE notes
- [docs/hardening.md](docs/hardening.md) — Production security checklist (OIDC, TLS/mTLS, SSRF, PII tokenization, audit logging)
- [docs/architecture.md](docs/architecture.md) — Platform topology and component deep dives ([docs/architecture/](docs/architecture/README.md))
- [docs/aws.md](docs/aws.md) — AWS ECS/Fargate deployment guide
- [docs/onboarding-application.md](docs/onboarding-application.md) — Onboarding an application repository into Guardian

## Status

Strata is pre-1.0 and under active development by a single maintainer
([@radryc](https://github.com/radryc)). Release tags mark known-good
checkpoints; interfaces still move. Issues and pull requests are welcome on the
individual repositories.

## License

Apache-2.0. See [LICENSE](LICENSE). Individual repositories may carry their own
license file; check each one.
