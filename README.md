# Strata

**One surface for your source, deployments, traffic, telemetry, and assistance.**

Strata is an open-source, self-hosted infrastructure platform (Apache-2.0) built
and maintained in the open by [@radryc](https://github.com/radryc). It connects
five planes on a single shared storage and control fabric, with native support
for Kubernetes, AWS, and GCP — **including full post-quantum encryption across
transport, key wrapping, commit signing, and backups** — and no hosted tier,
seat pricing, or usage meter.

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

## Post-Quantum Security by Design

Strata protects source code, platform state, telemetry, backups, and control-plane traffic against **harvest-now-decrypt-later (HNDL)** and future quantum adversaries using NIST-standardized cryptography (**FIPS 203 ML-KEM**, **FIPS 204 ML-DSA**, and **FIPS 202 SHA3-256**):

- **Hybrid Post-Quantum TLS 1.3 everywhere (`STRATA_TLS_PQC=preferred|required`):** Every Go and Python service (`monofs`, `guardian`, `doctor`, `lb`, `kvs`, `atlas`, `kestrel`, `agent`) negotiates hybrid `X25519MLKEM768`, `SecP256r1MLKEM768`, and `SecP384r1MLKEM1024` key exchange via [`tlsx`](https://github.com/radryc/tlsx). Setting `STRATA_TLS_PQC=required` (or `strata up --tls-pqc required`) rejects classical-only handshakes.
- **ML-KEM-768 At-Rest Key Transport:** MonoFS routers, fetchers, `packager` (`HybridKEMKeyProvider`), and `monofs-backup` (`--encryption pq-mlkem`) encapsulate 32-byte archive and backup DEKs with hybrid `X25519 + ML-KEM-768` + `HKDF-SHA3-256` + `AES-256-GCM`, eliminating plaintext DEKs from environment variables.
- **ML-DSA-65 Hybrid Signatures:** MonoFS source pushes and `monofs-backup` manifests carry hybrid `Ed25519 + ML-DSA-65` signatures over domain-separated `SHA3-256` transcripts (enforced with `--pq-require-commit-sig` / `MONOFS_PQ_REQUIRE_COMMIT_SIG=true`).
- **Quantum-Resistant Symmetric Margins:** `AES-256-GCM`, `ChaCha20-Poly1305`, `SHA3-256`, and 256-bit `HMAC-SHA256` across `packager`, `cfg`, `sse`, and Doctor's pre-WAL PII/PCI privacy funnel.

See the full **[Post-Quantum Encryption Architecture](docs/post-quantum.md)** for the component coverage matrix, `monofs-pqkey` provisioning, Kubernetes/AWS rollout instructions, and cryptographic boundaries.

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
./bin/strata up        # --tls-pqc=required enforces hybrid ML-KEM TLS 1.3
```

`strata up` creates the `strata-dev` kind cluster (binding host ports 80/443),
installs `ingress-nginx`, installs the Helm chart, and runs the legacy observability
post-install Job.

For k3s parity (Traefik ingress, ServiceLB, and `local-path` storage included):

```bash
./bin/strata up --cluster k3d
```

Add the local Ingress hostnames to `/etc/hosts`:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local \
  atlas.strata.local atlas-gateway.strata.local" \
  | sudo tee -a /etc/hosts
```

Atlas capacity management is enabled by default by `strata up` (with the
gateway and in-cluster MonoFS `/atlas/v1` store). `strata up` also enables the
Atlas **default pool set** (seeded `default` pool set with `aws-eu`) and binds
the default Guardian-owned partitions to it; use `--atlas=false`,
`--atlas-mode=active`, `--atlas-gateway=false`,
`--atlas-default-poolset=false`, or `--atlas-monofs-router=local` to adjust
it. The chart default stays dark-shipped (`atlas.enabled=false`) for direct
Helm installs until opted in.

To fan default partitions across two clusters, use
`deploy/strata.multicluster-primary.example.yaml` on the primary and
`deploy/strata.multicluster-secondary.example.yaml` on the secondary (see
[`docs/install.md`](docs/install.md#atlas-default-pool-set-and-multi-cluster-fan-out)).
The secondary runs a remote Guardian pusher (`guardian.remotePushers`) that
consumes the primary's `k8s-gcp-eu` queue, while its `atlas-agent` reports
supply to the primary `atlasd`. Example: `./bin/strata up --cluster kind
--name strata-dev --values deploy/strata.multicluster-primary.example.yaml`
and `./bin/strata up --cluster kind --name strata-region-b --skip-cluster
--atlas-default-poolset=false --values deploy/strata.multicluster-secondary.example.yaml`.

### Access the UIs

| URL | Service | Login |
| --- | --- | --- |
| <http://authentik.strata.local> | Authentik IdP | `akadmin` / `password` (dev default) |
| <http://monofs.strata.local> | MonoFS UI | Authentik SSO |
| <http://doctor.strata.local/atlas> | Doctor UI — Atlas Capacity | Authentik SSO |
| <http://atlas.strata.local> | Atlas API (`/readyz`, `/v1/*`) | `ATLAS_TOKEN` / OIDC |
| <http://atlas-gateway.strata.local> | Atlas gateway (API/LLM proxy) | Virtual key `sk-strata-...` |
| <http://kestrel.strata.local> | Kestrel | Authentik SSO |
| <http://guardian.strata.local> | Guardian UI | Direct (enable OIDC in production) |
| <http://grafana.strata.local> | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| <http://prometheus.strata.local> | Prometheus | Direct |

Log in once at <http://authentik.strata.local>, then open MonoFS, Doctor, or
Kestrel — they redirect through Authentik and back.

> On first boot Authentik runs its database migrations, which can take 1–2
> minutes on kind. During that window `authentik.strata.local` returns `503`
> (no Ready endpoint yet). `strata up --local` waits for the migration and
> server readiness before returning; if you installed the chart with raw
> `helm`, wait with `kubectl -n authentik rollout status deploy/authentik-server`.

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
# Without --name this deletes all local strata-* clusters (strata-dev, strata-region-b, ...).
./bin/strata down --delete-cluster --name strata-dev   # scope to one cluster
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

Once `strata up` is running, the repository ships an interactive tour that
exercises the real CLIs and APIs one feature at a time. With no arguments it
starts a small local browser dashboard (stdlib HTTP server) where you can pick
steps, watch live output, and see the same UI checklists:

```bash
./scripts/strata-demo.py                    # browser dashboard (opens :19099)
./scripts/strata-demo.py --cli              # terminal menu
./scripts/strata-demo.py --all --yes        # complete automated CLI tour
./scripts/strata-demo.py --step control     # one feature (repeatable)
./scripts/strata-demo.py --web --port 19099 --no-open
./scripts/strata-demo.py --list
make demo
```

Every step prints concrete **CHECK IN UI** blocks (URL + what to verify) next
to the CLI/API output, and the web dashboard embeds the same checklists and
live log. Partitions are authored in Terraform/HCL (`partition.hcl` +
`intents/*.hcl`); Helm remains the packaging layer for Kubernetes payloads.
Guardian compiles HCL into its canonical desired-state manifests without any
Terraform/OpenTofu state files. The tour covers all components and P0 SRE
features:

| Step | What you see / verify |
|---|---|
| Overview | cluster, Helm release, every partition, distributed MonoFS (3 nodes, 2 routers, 2 fetchers, S3 emulator), UIs |
| Desired state | partition → intent → assets → MonoFS files |
| Control loop | push a Compute partition + probe, drift/delete it, watch Guardian heal, **fail (scale 0), observe probe down, heal**, LB route + drain/restore |
| MonoFS | nodes/KVS/fetchers, monorepo view, code search, upload repo via API, edit + re-ingest, verify v2 content |
| Doctor | OTLP ingest, trace/log discovery, privacy redaction, Guardian probes, recording rules, SLOs |
| App depth (P0-07) | RUM SDK/ingest + summary, pprof/OTLP profiles, error issues + status lifecycle |
| On-call (P0-01) | schedules, overrides, escalation policies |
| Status page (P0-02) | internal page, observations/hysteresis, incident update, feed/API |
| Alerting (P0-03) | Sentinel log + trace count/rate rules, preview/test, silence, alert lifecycle |
| Metrics ACL (P0-04) | preview, rejected-series log, query behavior; enforce via `DOCTOR_METRICS_ACL=enforce` |
| Supply chain (P0-05) | policy + waivers, attestation put/show/verify (pass + blocked), Kyverno admission policy |
| Runbooks (P0-06) | validate, dry-run with approval, standalone worker status |
| Chaos (P0-08) | guards/plan/dry-run, real Chaos Mesh CRD run when installed, otherwise real `kubectl delete pod` fault + recovery |
| FinOps (P0-09) | rightsize, EWMA forecast, anomaly scan, publish batch to Doctor cost API |
| Atlas (P0-32) | MonoFS-backed pools/poolsets/rates/workloads, placement plan + decision explain, spillover simulation, virtual key create/list/revoke, partition freeze/unfreeze, drain/restore, gateway health, Doctor timeline |
| FCB | partition receiver routing (FCB + Kestrel split), page creation, signed ack/nack callback, resolve |
| Kestrel | project, issue workflow, comments, evidence links, review/check/decision, inbox, events |
| Agent | personas, tool catalog, model profiles, Nightwatch overview/assignments |
| Backup / DR (P0-10) | catalog via CLI + Doctor API, run backup, restore drill, and game-day isolated restore as one-off Jobs |
| More | inventory, assignments, tags, rollouts, LB inventory, drains, security surface |
| Roadmap | honest list of design-only capabilities and their boundaries |
| Cleanup | remove demo partition, SLO, rule/alert groups |

`strata up --local` enables the demo add-ons automatically (`backup.*`,
`chaos.enabled`, `runbook.worker.enabled`, Sentinel delivery, Atlas cost
blending); production chart defaults remain opt-in. On an existing release enable them with
`helm upgrade strata <chart> --reuse-values --set backup.enabled=true
--set backup.sources.monofs=true --set backup.sources.kestrel=true
--set chaos.enabled=true --set runbook.worker.enabled=true`. RUM server support
is enabled by default via `doctor.rum.enabled=true`.

Writes are limited to the ephemeral `strata-demo` partition, tiny demo MonoFS
repos, demo SLO/rule/alert groups, one backup/drill/game-day Job, on-call
objects, a status page, FCB receiver config/test alert, a cost batch, and
sample profile/RUM/error records. Use `--keep` to inspect the demo partition
afterwards; the status page, cost batch, and demo MonoFS repos are additive and
have no delete endpoint. Port-forwards are managed automatically. Run it from
the workspace checkout: it uses sibling repos' CLIs (`guardianctl`,
`monofs-admin`, `lbctl`, `doctor-slo`, `atlasctl`) and builds missing ones into
a temporary directory. MonoFS steps go through `monofs-admin` (`status`, `repos`, `upload`,
`cat`, `ls`, `search`, `fetchers`, `guardian`) rather than raw router HTTP
calls.

---

## What gets installed

| Layer | Components | Values toggle |
| --- | --- | --- |
| Bootstrap substrate (Helm) | Distributed MonoFS (3 storage nodes, 2 routers, 2 fetchers, bundled S3 emulator, search, DuckDB logquery), Guardian (daemon + k8s pusher), shared Secret, ingress, optional Atlas (atlasd, atlas-agent, atlas-gateway + /atlas/v1 MonoFS store) | `monofs.*`, `ingress.*`, `atlas.*` (`atlas.enabled` default false; `strata up` enables it) |
| Guardian-owned partitions | Valkey, Authentik, Doctor (ingest, query, sentinel, rules, oncall, status), LB-Edge, Agent (frontend + backend), Kestrel | `valkey.enabled`, `authentik.enabled`, `doctor.rules.enabled`, `lb.enabled`, `agent.enabled`, `kestrel.enabled` |
| Observe-only partitions | `guardian`, `monofs`, `monofs-search` (adopt the Helm substrate workloads) | `partitions.platform.enabled` (on by default) |
| Legacy observability partition | `legacy-observability`: `k8s-top`, Prometheus, Grafana (pushed through Guardian by the post-install Job) | `legacyObservability.enabled` (on by default; legacy alias `coreSre.enabled`) |
| Identity & SSO | Authentik (server, worker, Postgres, Redis) + `monofs` OAuth2 blueprint | `authentik.enabled`, `auth.oidc.enabled` (on by default) |
| Workspace app | Kestrel with OIDC login | `kestrel.enabled` (on by default) |
| Production add-ons | Scheduled `age`-encrypted backups + restore drills + game-day restore (`monofs-backup`), Chaos Mesh worker (`guardian-chaos`), standalone runbook worker (`guardian-runbook`), Sentinel log/trace rules + delivery, RUM/errors | `backup.enabled`, `chaos.enabled`, `runbook.worker.enabled` (off by default; enabled by `strata up --local`), `doctor.rum.enabled` (on by default) |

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

- [docs/post-quantum.md](docs/post-quantum.md) — **Post-Quantum Encryption Architecture** (FIPS 203 ML-KEM-768/1024, FIPS 204 ML-DSA-65, `STRATA_TLS_PQC`, `monofs-pqkey`, backup sealing, Kubernetes & AWS rollout)
- [docs/install.md](docs/install.md) — Full Helm install, configuration, port-forwarding, and legacy observability notes
- [docs/hardening.md](docs/hardening.md) — Production security checklist (PQC, OIDC, TLS/mTLS, SSRF, PII tokenization, audit logging)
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
