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

## Bootstrap

### Portable install (Helm, recommended)

CI publishes multi-arch (`linux/amd64` + `linux/arm64`) images to GHCR. The
chart installs the Core SRE control plane (MonoFS, Guardian, Doctor, lb-edge,
Agent, Valkey) on kind, k3d, k3s, or any managed cluster:

```bash
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.0 -n strata --create-namespace
```

From a checkout:

```bash
helm install strata ./deploy/helm/strata -n strata --create-namespace
```

See [docs/install.md](docs/install.md) for kind/k3d setup, values, ingress,
storage classes, and private-registry pulls.

### Legacy local-only bootstrap

The commands below build every image from source and are intended for
contributors working on the platform, not for installing Strata.

Prerequisites: Docker with BuildKit, `kind`, `kubectl`, `curl`, Go 1.26+, and
OpenSSL. Node 22 is only needed if you rebuild the Guardian UI. The Agent uses
a local Ollama model by default (`gemma4:e4b`, or the first model you override
with `STRATA_LLM_MODEL`); any OpenAI-compatible endpoint works through
`STRATA_LLM_BASE_URL`.

All paths below start from the public `strata` checkout. `scripts/clone.sh` is
idempotent, and `dev-kind-up.sh` calls it automatically if the sibling
repositories are missing.

### One command: local kind cluster

```bash
git clone https://github.com/radryc/strata.git
cd strata
./scripts/bootstrap.sh up
```

Equivalent to `./scripts/dev-kind-up.sh`. It builds MonoFS (router, server,
fetcher, logquery, search), Guardian, Doctor (ingest, query, sentinel), LB Edge,
the Agent, and the sample application from the public checkouts, starts them in
a local kind cluster, deploys Authentik for SSO, ingests and indexes the
`monofs`, `guardian`, and `doctor` repositories, and onboards the example
application partition.

| URL | What |
|---|---|
| <http://127.0.0.1:28090> | Guardian UI (Authentik login) |
| <http://127.0.0.1:28080> | Doctor UI (Authentik login) |
| <http://127.0.0.1:28081> | MonoFS UI (Authentik login) |
| <http://localhost:3000> | Agent UI |
| <http://127.0.0.1:29020> | Authentik |
| <http://127.0.0.1:18088> | Example application |
| <http://127.0.0.1:28088> | Example application through LB Edge |
| <http://127.0.0.1:18081> | LB Edge registry (`/services`) |

Guardian, Doctor, and MonoFS all authenticate through Authentik and redirect
anonymous browsers to its login page. The development Authentik admin is
`akadmin` / `password` (`admin@example.com`), which the repo-managed access
policy grants admin across the platform partitions once it is published. Create
another user and set the password with:

```bash
./scripts/create-authentik-user.sh \
  --username alice --email alice@example.com \
  --password 'choose-a-password' \
  --grant maintainer --partition onboarding-app
```

See [docs/access-and-login.md](docs/access-and-login.md) for Authentik on
Kubernetes and **Amazon Cognito** on AWS.

See [docs/local-kind.md](docs/local-kind.md) for details and teardown.

### Existing Kubernetes cluster

```bash
export STRATA_IMAGE_PREFIX=ghcr.io/your-org/strata
./scripts/bootstrap.sh k8s --build --push
```

See [docs/kubernetes.md](docs/kubernetes.md).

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
