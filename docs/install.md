# Install Strata with Helm

Phase 0 installs the **control plane** on any Kubernetes cluster:

- MonoFS (3 storage nodes, 2 routers, 2 fetchers, bundled S3-compatible object
  store, search, DuckDB logquery) — all replica counts are configurable in
  `values.yaml`
- Guardian (daemon + Kubernetes pusher)
- Doctor (ingest, query, rules, sentinel, oncall, status)
- lb-edge
- Agent (frontend + backend)
- Valkey L2 (optional, on by default)

legacy observability partitions, Authentik, and Kestrel are added in later phases. The
manifests are portable: no `hostPath`, `hostNetwork`, Docker socket, or host
port mappings.

Images are published multi-arch (`linux/amd64`, `linux/arm64`) to
`ghcr.io/radryc/strata/*` by `.github/workflows/release-images.yml`.

## Prerequisites

- Kubernetes 1.28+ (kind, k3d, k3s, DOKS, Civo, Scaleway, Vultr, OKE, …)
- `kubectl` and Helm 3.12+
- A default StorageClass (kind and k3s ship one)
- An IngressClass (Traefik, nginx, or your cloud ingress)

## Local: kind

```bash
kind create cluster --name strata-dev --config deploy/kind/cluster.yaml

kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml
kubectl -n ingress-nginx wait --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller --timeout=180s
```

## Local: k3d (k3s parity)

```bash
k3d cluster create --config deploy/k3d/cluster.yaml
```

Traefik, ServiceLB, and local-path are included.

## Install

From this repository:

```bash
helm install strata ./deploy/helm/strata \
  -n strata --create-namespace \
  --set ingress.className=nginx \
  --set ingress.hosts[0].host=guardian.strata.local \
  --set ingress.hosts[1].host=monofs.strata.local \
  --set ingress.hosts[2].host=doctor.strata.local
```

Atlas is dark-shipped in the chart (`atlas.enabled=false`). Enable it with
`--set atlas.enabled=true --set atlas.gatewayEnabled=true` (or use
`strata up`, which enables Atlas by default).

Or from the published OCI chart:

```bash
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.0 -n strata --create-namespace
```

On k3s/k3d the IngressClass is `traefik`; on kind with ingress-nginx it is
`nginx`. Leave `ingress.className` empty to use the cluster default.

> **First boot notice:** Authentik runs its database migrations on the first
> `authentik-server` start. Until the readiness probe passes (typically 1–2
> minutes on kind), `http://authentik.strata.local/` returns `503` from
> ingress-nginx. `strata up --local` waits for the Deployments and enters this
> wait phase automatically; a direct `helm install` should wait for
> `kubectl -n authentik rollout status deploy/authentik-server`.

Add the hosts to `/etc/hosts` for local access, or port-forward instead:

```bash
kubectl -n strata port-forward svc/guardiand 18090:8090
kubectl -n strata port-forward svc/monofs-router 18081:8080
kubectl -n strata port-forward svc/doctor-query 18080:18080
```

## Validate

```bash
helm lint deploy/helm/strata
helm template strata deploy/helm/strata -n strata >/tmp/strata.yaml

kubectl -n strata get pods
kubectl -n strata get ingress
```

## CLI (optional)

`strata` wraps the cluster + chart flow:

```bash
make strata            # or: go build -o bin/strata ./cmd/strata

./bin/strata up                       # kind + ingress-nginx + chart + Atlas
./bin/strata up --cluster k3d         # k3s parity (Traefik + local-path)
./bin/strata up --local               # build sibling images (incl. Atlas), load, install
./bin/strata up --kubeconfig ~/.kube/hetzner.yaml --cluster existing
./bin/strata up --atlas-mode active --atlas-gateway=true
./bin/strata status
./bin/strata down --delete-cluster
# Deletes every local Strata cluster (strata-dev, strata-region-b, ...).
# Scope to one cluster with: ./bin/strata down --delete-cluster --name strata-dev
```

Atlas flags: `--atlas` (default true; `--atlas=false` disables),
`--atlas-mode=observe|active`, `--atlas-gateway` (default true),
`--atlas-monofs-router` (empty uses in-cluster `monofs-router:9090`; `local`
uses the PVC filesystem fallback), `--atlas-default-poolset` (default true;
`--atlas-default-poolset=false` disables seeding/binding), and
`--atlas-poolset`, `--atlas-home-pool`, `--atlas-pool`,
`--atlas-cluster-name`, `--guardian-pusher`, `--guardian-cluster` for
multi-cluster overrides.

Post-quantum flags: `--tls-pqc=off|preferred|required` (default `preferred`,
sets `tls.pqc` across every workload) and `--pq-require-commit-sig` (sets
`monofs.pqRequireCommitSig=true`). In production, pre-create the `strata-pq`
Secret with `monofs-pqkey` and pass `--set pq.existingSecret=strata-pq` (see
[docs/post-quantum.md](post-quantum.md)).

atlasd is wired to Doctor's timeline
(`ATLAS_DOCTOR_URL`), Doctor proxies `/v1/atlas/*` for the UI, and ingress
hosts `atlas.strata.local` / `atlas-gateway.strata.local` are created.

### Atlas default pool set and multi-cluster fan-out

When `atlas.defaultPoolSet.enabled=true` (and `strata up` enables it by
default together with Atlas), the chart:

1. Seeds `CapacityPool` objects, bootstrap `PoolRate` objects, and a
   `CapacityPoolSet` (default name `default`) through the atlasd REST API in
   the post-install Job (`push-partitions.sh`). Pools come from
   `atlas.defaultPoolSet.pools`; the set contains every pool in that list.
2. Sets `GUARDIAN_ATLAS_POOLS_ENABLED=true` and `ATLAS_URL`/`ATLAS_TOKEN` on
   Guardiand so it resolves the pool set and fans each default Guardian-owned
   partition (`valkey`, `authentik`, `doctor`, `lb`, `agent`, `kestrel`,
   `backup`, `chaos`, `runbook`) out to every reachable pool.
3. Stamps each workload with `atlas.strata.io/managed`, `pool`, `pool-set`,
   `home`, and `guardian.strata.io/release-hash` labels. Home replicas use the
   partition manifest's normal replicas; spill pools bootstrap at
   `minWarmPerSpillPool` (set it to `1` to run one warm pod per default
   partition on the secondary cluster). Atlas agents own subsequent replica
   scaling; Guardian ignores `spec.replicas` drift for Atlas-managed workloads.

The chart's default pool list has one `aws-eu` pool. For a two-cluster setup
use the example files:

```bash
# Primary cluster (kind cluster strata-dev in this workspace)
./bin/strata up --cluster kind --name strata-dev \
  --values deploy/strata.multicluster-primary.example.yaml

# Secondary cluster registers a remote Guardian pusher that consumes the
# primary Guardian queue and an atlas-agent that reports supply to the primary
# atlasd. Replace the 172.18.0.x kind node IPs in the example files with the
# addresses from `docker inspect`.
./bin/strata up --cluster kind --name strata-region-b --skip-cluster \
  --atlas-default-poolset=false \
  --values deploy/strata.multicluster-secondary.example.yaml
```

The primary example enables `monofs.routerExternal` (NodePort 30091),
`monofs.nodeExternal` (NodePorts 30100+ so the remote pusher can dial storage
nodes through the router-advertised external addresses),
`atlas.grpcExternal` (NodePort 30089 for the remote `atlas-agent`), and
`atlas.replicaMonofsRouter` (mirrors `/atlas/v1` to the secondary MonoFS).
The secondary example disables local partition pushing
(`partitions.enabled=false`) while still rendering its local PVCs/secrets,
and configures `guardian.remotePushers` for `k8s-gcp-eu`.

Only sibling chart workloads should be fanned out across pools. The
observe-only platform partitions (`guardian`, `monofs`, `monofs-search`,
`atlas`, `atlas-gateway`, `opentelemetry`) adopt chart-managed Deployments and
stay local; leave `atlas.defaultPoolSet.bindPlatformPartitions=false` unless
every pool runs the full chart substrate. If a secondary cluster skips local
partition pushing, keep `doctor.rules.enabled=true` (or provide
`DOCTOR_RULES_API_TOKEN` in its Secret) because the primary-rendered Doctor
payload mounts that key, and keep `kestrel`/`backup`/`chaos`/`runbook`
enabled if you want their PVCs rendered there.

Use `--dry-run` to print the commands. `--local` expects the sibling repos
(`monofs`, `guardian`, `doctor`, `lb`, `agent`, `kestrel`, `k8s-top`, `sse`,
`kvs`, `prefetcher`, `cfg`, `sqlagregator`, `atlas`) next to this checkout, as
in the workspace layout.

## What Helm owns

The chart is the bootstrap layer only:

| Helm-managed | Why |
|---|---|
| MonoFS server/router/fetcher/search | storage substrate Guardian runs on |
| Guardian daemon + k8s pusher | control plane |
| `otel-collector` | central OTLP collector at `otel-collector.otel.svc.cluster.local:4317/4318` |
| Atlas control plane / gateway / agent | optional capacity plane when `atlas.enabled=true` |
| `strata-secrets` | shared credentials |
| Ingress resources + the `strata-partitions` Job | cluster wiring and partition push |

Everything else is a Guardian partition. The chart still renders the Kubernetes
manifests from `values.yaml` (images, env, OIDC, LLM settings), but stores them
in `strata-partition-<name>` ConfigMaps. The post-install Job mounts those
ConfigMaps and pushes them into Guardian; Guardian then applies and owns the
Deployments, Services, ConfigMaps, PVCs, and CronJobs.

| Partition | Owns | Pushed when |
|---|---|---|
| `valkey` | Valkey | `valkey.enabled=true` |
| `authentik` | Authentik namespace, Postgres, Redis, server, worker, blueprint, ingress | `authentik.enabled=true` |
| `doctor` | `doctor-ingest`, `doctor-query` (including Atlas UI + `/v1/atlas/*` proxy), `doctor-sentinel`, `doctor-oncall`, `doctor-status`, plus `doctor-rules` when enabled | always |
| `lb` | `lb-edge`, `lb-k8s-agent` | `lb.enabled=true` |
| `agent` | `lagent-backend`, `lagent-nightwatch`, `lagent-frontend` | `agent.enabled=true` |
| `kestrel` | `kestrel` + PVC | `kestrel.enabled=true` |
| `backup`, `chaos`, `runbook` | opt-in backup/drill CronJobs, Chaos worker, runbook worker | their existing flags |

The post-install Job pushes every partition and then force-applies it, so an
upgrade that removes chart-managed workloads deterministically recreates them
under Guardian instead of waiting for a hash-based diff. PersistentVolumeClaims
stay in the Helm release so moving a component into a partition never deletes
application data.

With `partitions.platform.enabled=true` (the default) the same Job also pushes
observe-only partitions for the Helm substrate: `guardian`, `monofs`,
`monofs-search`, and (when enabled) `atlas`, `atlas-gateway`, and
`opentelemetry`. They use `observeExisting` so they do not duplicate the
chart-managed Deployments. Set `partitions.platform.enabled=false` to keep
Guardian limited to `legacy-observability` and the owned partitions.

## Guided feature tour

After install, `scripts/strata-demo.py` walks every component and P0 SRE feature
with the real CLIs and APIs: Guardian partitions/control loop, distributed MonoFS
(upload + edit + re-ingest), Doctor (OTLP, RUM, profiles, errors), on-call,
status page, Sentinel log/trace alerting, metrics ACL, supply-chain
attestations/policy, runbooks, real chaos fault + recovery, FinOps/capacity,
FCB routing + signed ack callback, Kestrel issue/review workflow,
Agent/Nightwatch, and backup + restore drill + game-day CronJobs.

With no arguments it starts a local browser dashboard (stdlib HTTP server,
default `http://127.0.0.1:19099/`) for selecting steps, streaming output, and
reading the UI checklists. `--cli` keeps the terminal menu; `--all`/`--step`
stay scriptable. Every step prints **CHECK IN UI** blocks with concrete URLs
and verification bullets. The tour authors its ephemeral `strata-demo`
partition in Terraform/HCL (`partition.hcl` + `intents/platform.hcl`) and pushes
it through `guardianctl`; no Terraform/OpenTofu state is used. The two supported
authoring languages are Helm (Kubernetes packaging/templates) and Terraform/HCL
(Guardian partitions).

```bash
./scripts/strata-demo.py                    # browser dashboard
./scripts/strata-demo.py --cli              # terminal menu
./scripts/strata-demo.py --all --yes        # complete automated CLI tour
./scripts/strata-demo.py --step control     # one feature (repeatable)
./scripts/strata-demo.py --web --port 19099 --no-open
./scripts/strata-demo.py --list
make demo
```

`strata up --local` turns on backup/drill CronJobs, the chaos worker, the
standalone runbook worker, Sentinel delivery and Atlas cost blending so all
steps run on a fresh local cluster. On an existing release enable them with:

```bash
helm upgrade strata <chart> -n strata --reuse-values \
  --set backup.enabled=true --set backup.sources.monofs=true \
  --set backup.sources.kestrel=true --set chaos.enabled=true \
  --set runbook.worker.enabled=true \
  --set doctor.sentinel.deliveryEnabled=true \
  --set atlas.enabled=true --set atlas.gatewayEnabled=true
```

For automated UI regression tests, the Playwright harness under `e2e/ui/`
(`make e2e-ui`, see [`e2e/ui/README.md`](../e2e/ui/README.md)) covers the
Guardian, Doctor, MonoFS and Kestrel UIs: SSO login, auth walls, API contracts,
layout/overflow checks, accessibility snapshots, performance timings, failure
traces, and an optional AI visual review hook.

The tour writes the ephemeral `strata-demo` partition, demo MonoFS repos, demo
SLO/rule/alert groups, one backup/drill/game-day Job, on-call objects, a
status page, FCB receiver config/test alert, a cost batch, and sample
profile/RUM/error records. Use `--keep` to inspect the demo partition
afterwards, then `--step cleanup` to remove it (the status page, cost batch,
and demo MonoFS repos are additive and have no delete endpoint).

## legacy-observability partition

With `legacyObservability.enabled=true` (the default; deprecated alias
`coreSre.enabled` is still accepted) the chart runs a post-install Job that
pushes the `legacy-observability` partition through Guardian. Guardian then deploys:

| Asset | What |
|---|---|
| `k8s-top` | Kubernetes metrics exporter, OTLP to Doctor |
| `prometheus` | Scrapes Guardian, MonoFS router, Doctor, and annotated pods |
| `grafana` | Doctor datasources (metrics, logs, traces, alerts), Authentik SSO, `grafana.strata.local` |

`k8s-top` needs the Kubernetes metrics API. Managed clusters normally provide
it; kind does not. `strata up` installs a pinned `metrics-server` on kind
(skip it with `--skip-metrics-server`). When installing the chart directly,
install `metrics-server` once for local clusters:

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl -n kube-system patch deploy metrics-server --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
```

Verify:

```bash
kubectl -n strata get pods | grep -E 'k8s-top|prometheus|grafana'
kubectl -n strata port-forward svc/grafana 3000:3000
# open http://localhost:3000 (admin / GRAFANA_ADMIN_PASSWORD from strata-secrets)
```

`guardianctl partition list` shows `legacy-observability` plus the platform partitions; the
Guardian UI shows their assets and health. All chart-managed partitions declare
membership in the Guardian virtual set `Core SRE`.

### OpenTelemetry collector

`otelCollector.enabled=true` (default) deploys an OTLP collector at the
canonical in-cluster address used by Atlas, Guardian-injected Compute envs, and
chart workloads:

- gRPC: `otel-collector.otel.svc.cluster.local:4317`
- HTTP: `otel-collector.otel.svc.cluster.local:4318`
- health: `otel-collector.otel.svc.cluster.local:13133`

The collector runs in the release namespace (so it can read
`DOCTOR_INGEST_AUTH_TOKEN` from `strata-secrets`) and is aliased into the `otel`
namespace with an `ExternalName` Service. It forwards traces, metrics, and logs
to `doctor-ingest.<release-namespace>.svc.cluster.local:4317` with the ingest
bearer token. Atlas, Doctor services, Guardian, and the collector's injected
endpoint all use this path. MonoFS keeps `OTEL_SDK_DISABLED=true` because it is
Doctor's storage backend; exporting MonoFS traces/logs back through Doctor
would create a feedback loop.

Images: pin a working contrib build (the default is
`otel/opentelemetry-collector-contrib:0.121.0`; `0.116.0` failed with a missing
dynamic loader). `k8s-top`, LB, and Agent still export directly to Doctor with
per-workload bearer headers.

Verify:

```bash
kubectl -n strata get deploy otel-collector
kubectl -n otel get svc otel-collector
kubectl -n strata logs deploy/otel-collector --tail=20
```

### P0 backups (opt-in)

`backup.enabled=true` adds the P0-10 pipeline to the chart:

- `monofs-backup` CronJob (`backup.schedule`, daily by default) writes an
  encrypted manifest with checksums.
- `monofs-backup-drill` CronJob (`backup.drillSchedule`, weekly by default)
  verifies the newest manifests and records measured RTO reports.
- `strata-backup` PVC holds the backup and manifest directories.

Mount the live component volumes read-only with `backup.sources.monofs=true`
and/or `backup.sources.kestrel=true` on single-node clusters:

```yaml
backup:
  enabled: true
  sources:
    monofs: true
    kestrel: true
```

Extra paths can be passed as `name=/absolute/path` via `backup.units`.

### Chaos engineering and the runbook worker (opt-in)

`chaos.enabled=true` runs the P0-08 `guardian-chaos` worker against Chaos Mesh
CRDs (Chaos Mesh must already be installed; staging only unless
`chaos.allowProduction=true`).

`runbook.worker.enabled=true` runs a separate P0-06 `guardian-runbook` worker
alongside the in-process worker in `guardiand`; use it when you want queue
polling isolated from the control plane.

## Authentik + Kestrel

With `authentik.enabled=true` (default) the chart deploys Authentik
(server/worker, Postgres, Redis) in the `authentik` namespace. The included
blueprint provisions the `monofs` OAuth2 provider and the redirect URIs for
the chart hosts.

With `kestrel.enabled=true` (default) the chart deploys Kestrel with a 5 Gi
PVC and OIDC login through Authentik.

```bash
echo "127.0.0.1 authentik.strata.local kestrel.strata.local" | sudo tee -a /etc/hosts
# Authentik UI: http://authentik.strata.local  (akadmin / password by default)
# Kestrel:      http://kestrel.strata.local
```

Override the development credentials before exposing the chart:

```yaml
authentik:
  secretKey: <random>
  postgresPassword: <random>
  bootstrapPassword: <random>
  bootstrapEmail: you@example.com
  oidcClientSecret: <random>
kestrel:
  oidc:
    clientSecret: <same as authentik.oidcClientSecret>
```

For a quick Kestrel smoke test without Authentik, set
`authentik.enabled=false` and `kestrel.authMode=dev` (trusts
`X-Kestrel-Principal`; never expose it publicly).

## Access

When no access policy exists yet in the MonoFS store, the chart's post-install
Job seeds a minimal fail-closed policy at `/.access/envs/dev.yaml`. It grants
platform admin to the Authentik bootstrap account (`authentik.bootstrapEmail`)
and the configured Guardian admin groups, and is never overwritten once
published. Publish a policy from the external access repository to replace it
with real user grants.

Add the hosts once:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  agent.strata.local lb.strata.local fcb.strata.local fencepost.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local \
  atlas.strata.local atlas-gateway.strata.local \
  3000.lb.strata.local 8080.lb.strata.local 8082.lb.strata.local 8083.lb.strata.local \
  8090.lb.strata.local 9090.lb.strata.local 18080.lb.strata.local 28088.lb.strata.local" \
  | sudo tee -a /etc/hosts
```

| URL | Login |
|---|---|
| <http://authentik.strata.local> | `akadmin` / `password` (chart defaults) |
| <http://monofs.strata.local> | Authentik SSO |
| <http://doctor.strata.local/atlas> | Authentik SSO (Atlas Capacity page) |
| <http://atlas.strata.local> | `ATLAS_TOKEN` / OIDC (when `atlas.enabled=true`) |
| <http://atlas-gateway.strata.local> | `sk-strata-...` virtual key (when enabled) |
| <http://kestrel.strata.local> | Authentik SSO |
| <http://guardian.strata.local> | read-only UI |
| <http://lb.strata.local> | LB Edge dashboard (registry routes via `lb-edge`) |
| <http://fcb.strata.local> | FCB on-call console (Authentik SSO) |
| <http://fencepost.strata.local> | Fencepost VPN console (`FENCEPOST_ADMIN_TOKEN` from `strata status --vpn`) |
| <http://agent.strata.local> | Agent UI |
| `<port>.lb.strata.local` | App behind LB Edge external port (e.g. `3000`, `8082`) |
| <http://grafana.strata.local> | Authentik SSO; local fallback `admin` / `GRAFANA_ADMIN_PASSWORD` |
| <http://prometheus.strata.local> | none |

Log in at Authentik first, then open MonoFS/Doctor/Kestrel/Grafana; the
redirects use the `monofs` OAuth2 client. Grafana's local fallback password:

```bash
kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.GRAFANA_ADMIN_PASSWORD}' | base64 -d
```

Services without an Ingress:

```bash
kubectl -n strata port-forward svc/lagent-frontend 3000:3000    # Agent UI
kubectl -n strata port-forward svc/lb-edge 18081:18081          # LB Edge dashboard/registry
kubectl -n strata port-forward svc/monofs-router 8080:8080      # MonoFS UI on localhost:8080
kubectl -n strata port-forward svc/doctor-query 18080:18080     # Doctor on localhost:18080
```

`localhost:8080` only works after the MonoFS port-forward; the chart publishes
the ingress on host port 80, not 8080.

## Configuration

See `deploy/helm/strata/values.yaml`. The important knobs:

| Value | Meaning |
|---|---|
| `images.registry`, `images.tag` | GHCR prefix and release tag |
| `images.bootstrapTag` | Tag for the one-shot `strata-bootstrap` Job image; empty reuses `images.tag` |
| `images.pullSecrets` | Pull secret names for private GHCR packages |
| `monofs.nodeCount`, `routerCount`, `fetcherCount` | Distributed MonoFS replicas (defaults: 3 storage nodes, 2 routers, 2 fetchers) |
| `monofs.objectStorage.*` | Bundled path-style S3 emulator (`enabled`, `bucket`, `region`, `storageSize`, `endpoint` for external S3) |
| `monofs.storageClassName`, `storageSize`, `searchStorageSize` | Storage class and sizes (`""` = cluster default) |
| `monofs.logquery.enabled` | DuckDB sidecar; works on amd64 and arm64 |
| `features.search`, `features.prefetch*`, `valkey.enabled` | Feature toggles (on by default) |
| `lb.*` | lb-edge drain store, KVS address, OIDC, `host` (default `lb.strata.local`), and `portHosts` for `<port>.lb.strata.local` ingress rules |
| `lb.registryUrl` | Registry URL for Guardian's Traffic inventory; empty uses the chart `lb-edge` Service |
| `fcb.enabled`, `fcb.host`, `fcb.externalPort`, `fcb.storageSize` | FCB (`fcm-bridge`) notification receiver / on-call console partition, ingress host (default `fcb.strata.local`), LB external port (default `8082`), and state PVC size |
| `fcb.projectId` | GCP/Firebase project ID used by FCM HTTP v1 (default `strata-gcp-dev`). Also settable with `strata up --gcp-project <id>` or `STRATA_FCB_GCP_PROJECT_ID` / `GCP_PROJECT_ID` |
| `fcb.serviceAccountJson` | FCM HTTP v1 service-account JSON; pass with `--set-file fcb.serviceAccountJson=path/to/sa.json`. Also settable via `STRATA_FCB_SERVICE_ACCOUNT_JSON` for `strata up` |
| `guardian.requireUiAuth` | Require Guardian UI/API authentication (default `false` for the local chart; set `true` with OIDC in production) |
| `agent.llm.baseUrl`, `agent.llm.model` | OpenAI-compatible LLM endpoint |
| `legacyObservability.enabled` | Push the legacy-observability partition (k8s-top, Prometheus, Grafana); deprecated alias `coreSre.enabled` |
| `otelCollector.enabled`, `otelCollector.image`, `otelCollector.namespace` | Central OTLP collector (defaults: enabled, contrib `0.121.0`, `otel` alias namespace) |
| `otelCollector.doctorEndpoint`, `otelCollector.tenant` | Collector export target (default `doctor-ingest.<namespace>:4317`) and Doctor tenant |
| `partitions.enabled` | Master switch for the post-install partition push Job and generated partition ConfigMaps (set false on a secondary cluster whose partitions are fanned out by the primary) |
| `partitions.platform.enabled` | Push observe-only partitions for the Helm substrate (`guardian`, `monofs`, `monofs-search`, `atlas`, `atlas-gateway`, `opentelemetry` when enabled); owned component partitions are pushed regardless |
| `atlas.defaultPoolSet.*` | Seed the `default` Atlas pool set and bind default Guardian-owned partitions to it; set `pools` to multiple entries for multi-cluster fan-out (`minWarmPerSpillPool`, `bindPartitions`, `bindPlatformPartitions`) |
| `atlas.defaultPoolSet.pools[]` | Each entry creates a `CapacityPool` and bootstrap `PoolRate`: `name`, `cloud`, `region`, `marketTier`, `pusherRef`, `clusterName`, `ingressEndpoint`, `tlsSAN`, optional `capacityCeiling`/`rate` |
| `guardian.pusherName`, `guardian.clusterName` | Local Guardian pusher identity and cluster name matched against pool `pusherRef`/`clusterName` |
| `guardian.extraPushers` | Additional pusher names advertised by Guardiand (`GUARDIAN_PUSHERS`) for remote queues |
| `guardian.remotePushers[]` | Extra pusher Deployments in this cluster that consume another cluster's Guardian queue (`name`, `cluster`, `monofsRouter`, optional `useExternalAddresses` default true) |
| `monofs.routerExternal.enabled/nodePort`, `monofs.nodeExternal.enabled/host/nodePortBase` | Optional NodePort endpoints for cross-cluster pushers and Atlas replication mirrors |
| `atlas.grpcExternal.enabled/nodePort` | Optional NodePort Service exposing atlasd gRPC for remote agents |
| `authentik.enabled`, `authentik.*` | Authentik + OIDC provider |
| `kestrel.enabled`, `kestrel.authMode`, `kestrel.oidc.*` | Kestrel app + login |
| `ingress.*` | IngressClass, hosts, TLS |
| `secrets.existingSecret`, `secrets.create` | Use your own Secret, or let the chart create `strata-secrets` |

Secrets: the chart creates `strata-secrets` on first install and reuses the
existing values on upgrade (so the MonoFS encryption key never rotates). In
production, set `secrets.create=false` and `secrets.existingSecret=<name>`.

Required keys: `MONOFS_TOKEN`, `MONOFS_ENCRYPTION_KEY`, `DOCTOR_INGEST_AUTH_TOKEN`,
`DOCTOR_PRIVACY_HMAC_KEY`, `VALKEY_PASSWORD`, `LB_OIDC_CLIENT_SECRET`.

If the GHCR packages are private, either make them public or attach a pull
secret to the namespace's default ServiceAccount before installing:

```bash
kubectl create namespace strata
kubectl -n strata create secret docker-registry ghcr \
  --docker-server=ghcr.io --docker-username=<user> --docker-password=<token>
kubectl -n strata patch serviceaccount default \
  -p '{"imagePullSecrets":[{"name":"ghcr"}]}'
```

## Uninstall

```bash
./bin/strata down --delete-cluster      # uninstall + delete all local strata-* clusters
# or manually:
helm uninstall strata -n strata
kind delete cluster --name strata-dev   # or: k3d cluster delete strata-dev
```

`strata down --delete-cluster` without `--name` discovers and removes every
local kind/k3d cluster whose name starts with `strata-` (for example the
primary `strata-dev` and a multi-cluster `strata-region-b`). Pass `--name` to
delete just one cluster.

PVCs are retained by Kubernetes by default; delete them explicitly if you want
a clean slate.

## Not included yet

- Division tenants and Lollipop — onboarded through Guardian after install
