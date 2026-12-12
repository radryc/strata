# Strata

**One surface for your source, deployments, and telemetry.**

Strata is an open-source, self-hosted infrastructure stack built and maintained
in the open by [@radryc](https://github.com/radryc). It connects five planes:

| Plane | Component | What it does |
| --- | --- | --- |
| Source + storage | [MonoFS](https://github.com/radryc/monofs) | Mounts many Git repositories as one writable virtual monorepo, and stores the platform's state, images, and telemetry chunks |
| Deployment | [Guardian](https://github.com/radryc/guardian) | Compiles desired state into typed assets and runs `DIFF → CHECK → APPLY` against Kubernetes, Docker, AWS, or local backends |
| Observability | [Doctor](https://github.com/radryc/doctor) | Receives OTLP, tokenizes sensitive fields before persistence, and serves traces, logs, metrics, and Guardian health |
| Traffic | [lb](https://github.com/radryc/lb) | L4 registry and TCP proxy for routing external ports to live backends (LB-Edge) |
| Assistance | [Agent](https://github.com/radryc/agent) | Answers platform questions and proposes changes behind approval gates |

MonoFS is the substrate. Guardian and Doctor keep their state in it. LB-Edge
routes traffic to what Guardian deployed. Agent reads all four.

**Website:** <https://stratasre.com> · **Landing repo:** <https://github.com/radryc/hub>

## How the pieces fit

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
        Agent["Agent<br/>tools · approval gates"]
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

## Repository map

| Repository | Language | Role |
| --- | --- | --- |
| [monofs](https://github.com/radryc/monofs) | Go | Distributed filesystem and source plane: virtual monorepo, session VCS, search, OCI registry, Bazel cache, logengine |
| [sqlagregator](https://github.com/radryc/sqlagregator) | Go | Federated SQL coordinator for CloudWatch, BigQuery, ClickHouse, and MonoFS node-local DuckDB; consumed by MonoFS |
| [guardian](https://github.com/radryc/guardian) | Go | Declarative deployment control plane: partitions, intents, typed assets, drift, push/apply, rollback |
| [doctor](https://github.com/radryc/doctor) | Go | Privacy-first telemetry backend: OTLP ingest, HMAC tokenization, trace/log/metric query, Grafana-compatible APIs |
| [agent](https://github.com/radryc/agent) | Python | Assistance plane: Otto/Steve personas, a tool loop over Guardian, Doctor, and MonoFS, approval-gated mutations, writable workspace |
| [lb](https://github.com/radryc/lb) | Go | L4 load balancer: registry control plane, TCP proxy, Kubernetes endpoints agent |
| [kvs](https://github.com/radryc/kvs) | Go | Embedded key-value store backing Guardian and MonoFS state |
| [cfg](https://github.com/radryc/cfg) | Go | Versioned config store with a KVS hot tier and encrypted packager archives |
| [packager](https://github.com/radryc/packager) | Go | Encrypted, compressed object-store archives with O(1) random access |
| [aws](https://github.com/radryc/aws) | TypeScript | CDK project that deploys MonoFS and Guardian to ECS Fargate |
| [k8s-top](https://github.com/radryc/k8s-top) | Go | Kubernetes metrics exporter for pods and containers, annotated with Guardian partition/intent/asset labels |

## Install

### Quickstart: local kind

```bash
git clone https://github.com/radryc/strata.git
cd strata
make strata            # builds ./bin/strata
./bin/strata up
```

`strata up` creates the `strata-dev` kind cluster (ports 80/443), installs
ingress-nginx, installs the Helm chart, and runs the Core SRE post-install Job.

Add the local hosts:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local" \
  | sudo tee -a /etc/hosts
```

| URL | What |
| --- | --- |
| <http://guardian.strata.local> | Guardian UI |
| <http://monofs.strata.local> | MonoFS UI (Authentik SSO) |
| <http://doctor.strata.local> | Doctor (Authentik SSO) |
| <http://grafana.strata.local> | Grafana (`admin` / `GRAFANA_ADMIN_PASSWORD`) |
| <http://prometheus.strata.local> | Prometheus |
| <http://authentik.strata.local> | Authentik (`akadmin` / `password` by default) |
| <http://kestrel.strata.local> | Kestrel (Authentik SSO) |

Log in once at <http://authentik.strata.local> (`akadmin` / `password` by
default), then open MonoFS, Doctor, or Kestrel — they redirect through
Authentik and back. Grafana has its own admin password:

```bash
kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.GRAFANA_ADMIN_PASSWORD}' | base64 -d
```

`localhost:8080` is not published by the chart; use the ingress hosts above or
a port-forward (for example `kubectl -n strata port-forward svc/monofs-router
8080:8080`).

### Published chart (any Kubernetes cluster)

```bash
helm registry login ghcr.io     # packages are private by default
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.4 -n strata --create-namespace \
  --set ingress.className=nginx
```

From a checkout: `helm install strata ./deploy/helm/strata -n strata --create-namespace`.

If the GHCR packages are private, attach a pull secret to the namespace's
default ServiceAccount (or make the packages public). See
[docs/install.md](docs/install.md) for storage class, features, auth, Core SRE,
and ingress/TLS values.

### k3d (k3s parity)

```bash
./bin/strata up --cluster k3d
```

### Existing cluster

```bash
./bin/strata up --cluster existing --kubeconfig ~/.kube/hetzner.yaml -f strata.yaml
```

or use `helm install` directly.

### Contributor: build from source

```bash
./bin/strata up --local
```

`--local` builds the sibling checkouts, loads the images into kind/k3d, and
installs with `images.tag=dev`. It expects the workspace layout described in
[Build from source](#build-from-source). `--dry-run` prints the commands.

### Status and teardown

```bash
./bin/strata status
./bin/strata down
./bin/strata down --delete-cluster
```

### What gets installed

| Layer | Contents |
| --- | --- |
| Chart | MonoFS, Guardian, Doctor, lb-edge, Agent, Valkey |
| Core SRE partition | `k8s-top`, Prometheus, Grafana (pushed by the post-install Job) |
| Auth | Authentik (server, worker, Postgres, Redis) + `monofs` OAuth2 blueprint |
| App | Kestrel with OIDC login |
| Features | search, predictive prefetch, and Valkey L2 on by default |

Values-gated: `coreSre.enabled`, `authentik.enabled`, `kestrel.enabled`,
`valkey.enabled`, `features.*`.

### Legacy bootstrap

`scripts/bootstrap.sh`, the workspace `start.sh`, and
`demo-divisions/demo.sh` remain for the old all-in-one local stack and the
divisions demo. The Helm chart + `strata` CLI are the supported install path.

### AWS

```bash
./scripts/bootstrap.sh aws --with-pusher -y
```

The wrapper runs the public `aws` CDK project with your active AWS profile and
region. See [docs/aws.md](docs/aws.md).

### Onboard an application repository

Each application owns a dedicated partition inside its own repository:

```bash
./scripts/bootstrap.sh onboard --repo ../my-app
```

See [docs/onboarding-application.md](docs/onboarding-application.md) for the
repository layout, CI example, and AWS/Kubernetes variants. The prepared
partition template is documented in
[docs/bootstrap-partition.md](docs/bootstrap-partition.md).

## Build from source

Clone this repository, then let the script create the sibling checkouts:

```bash
git clone https://github.com/radryc/strata.git
cd strata
./scripts/clone.sh
```

The expected layout is:

```text
strata/          # this repo — the front door
monofs/          # sibling checkouts
sqlagregator/    # required by monofs; not in repos.txt
guardian/
doctor/
agent/
lb/
kvs/
cfg/
packager/
aws/
k8s-top/
hub/
```

`kvs` and `cfg` must stay next to `monofs`, and `monofs` also replaces
`github.com/radryc/sqlagregator` with `../sqlagregator`. `monofs` must stay
next to `guardian` and `doctor`. The clone script defaults to the parent
directory, so clone `sqlagregator` into that same parent before building;
`repos.txt` does not list it.

Then build the stack in dependency order:

```bash
cd ../monofs
make build

cd ../guardian
mkdir -p bin
go build -o bin/guardianctl ./cmd/guardianctl
go build -o bin/guardiand ./cmd/guardiand

cd ../doctor
make build
```

Agent is a separate Docker Compose stack (`../agent/docker-compose.yml`) with
its own UI and API; configure it from `../agent/.env.example`.

Start MonoFS in one terminal:

```bash
cd ../monofs
make run-cluster        # router on localhost:9090, UI on localhost:8080
```

Then point Guardian and Doctor at the router (`localhost:9090`) and follow
their READMEs for the first partition and telemetry query.

Prerequisites are Go 1.26+, Node 22 for the UI, FUSE 3 for mounting, Docker for
image builds, OpenSSL for generated secrets, and `kubectl` plus `kind` for the
local bootstrap.

For production deployments, see [docs/hardening.md](docs/hardening.md) for
auth, TLS/mTLS, SSRF, PII tokenization, and audit configuration.

## Status

Strata is pre-1.0 and under active development by a single maintainer. Tags mark
known-good checkpoints; interfaces still move. Issues and pull requests are
welcome on the individual repositories.

## License

Apache-2.0. See [LICENSE](LICENSE). Individual repositories may carry their own
license file; check each one.
