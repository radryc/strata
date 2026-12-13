# Install Strata with Helm

Phase 0 installs the **control plane** on any Kubernetes cluster:

- MonoFS (server, router, fetcher, search, DuckDB logquery)
- Guardian (daemon + Kubernetes pusher)
- Doctor (ingest, query, rules, sentinel, oncall, status)
- lb-edge
- Agent (frontend + backend)
- Valkey L2 (optional, on by default)

Core SRE partitions, Authentik, and Kestrel are added in later phases. The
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

Or from the published OCI chart:

```bash
helm install strata oci://ghcr.io/radryc/charts/strata \
  --version 0.1.0 -n strata --create-namespace
```

On k3s/k3d the IngressClass is `traefik`; on kind with ingress-nginx it is
`nginx`. Leave `ingress.className` empty to use the cluster default.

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

./bin/strata up                       # kind + ingress-nginx + chart
./bin/strata up --cluster k3d         # k3s parity (Traefik + local-path)
./bin/strata up --local               # build sibling images, load, install
./bin/strata up --kubeconfig ~/.kube/hetzner.yaml --cluster existing
./bin/strata status
./bin/strata down --delete-cluster
```

Use `--dry-run` to print the commands. `--local` expects the sibling repos
(`monofs`, `guardian`, `doctor`, `lb`, `agent`, `kestrel`, `k8s-top`, `sse`,
`kvs`, `prefetcher`) next to this checkout, as in the workspace layout.

## What Helm owns

The chart is the bootstrap layer only:

| Helm-managed | Why |
|---|---|
| MonoFS server/router/fetcher/search | storage substrate Guardian runs on |
| Guardian daemon + k8s pusher | control plane |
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
| `doctor` | `doctor-ingest`, `doctor-query`, `doctor-sentinel`, `doctor-oncall`, `doctor-status`, plus `doctor-rules` when enabled | always |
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
observe-only partitions for the Helm substrate: `guardian`, `monofs`, and
`monofs-search`. They use `observeExisting` so they do not duplicate the
chart-managed Deployments. Set `partitions.platform.enabled=false` to keep
Guardian limited to `core-sre` and the owned partitions.

## Guided feature tour

After install, `scripts/strata-demo.py` walks every major feature with the real
CLIs and APIs (Guardian partitions and drift, MonoFS storage, Doctor traces and
SLOs, LB routes and drains, Agent/Nightwatch, backups). It manages its own
port-forwards and cleans up the demo partition, SLO, rule group, and Job.

```bash
./scripts/strata-demo.py                # interactive menu
./scripts/strata-demo.py --all --yes    # complete automated tour
./scripts/strata-demo.py --list
make demo
```

The tour writes only the ephemeral `strata-demo` partition, a tiny uploaded
MonoFS repo, a demo SLO/rule group, and one backup Job. Use `--keep` to inspect
the demo partition afterwards, then `--step cleanup` to remove it.

## Core SRE partition

With `coreSre.enabled=true` (the default) the chart runs a post-install Job
that pushes the `core-sre` partition through Guardian. Guardian then deploys:

| Asset | What |
|---|---|
| `k8s-top` | Kubernetes metrics exporter, OTLP to Doctor |
| `prometheus` | Scrapes Guardian, MonoFS router, Doctor, and annotated pods |
| `grafana` | Prometheus datasource, `grafana.strata.local` |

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

`guardianctl partition list` shows `core-sre` plus the platform partitions; the
Guardian UI shows their assets and health.

The OpenTelemetry collector is deferred: the published
`otel/opentelemetry-collector-contrib` images evaluated in the smoke test had a
missing dynamic loader (`exec /otelcol-contrib: no such file or directory`).
`k8s-top` exports directly to Doctor's OTLP endpoint until a working image is
pinned.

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

Add the hosts once:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local" \
  | sudo tee -a /etc/hosts
```

| URL | Login |
|---|---|
| <http://authentik.strata.local> | `akadmin` / `password` (chart defaults) |
| <http://monofs.strata.local> | Authentik SSO |
| <http://doctor.strata.local> | Authentik SSO |
| <http://kestrel.strata.local> | Authentik SSO |
| <http://grafana.strata.local> | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| <http://guardian.strata.local> | read-only UI |
| <http://prometheus.strata.local> | none |

Log in at Authentik first, then open MonoFS/Doctor/Kestrel; the redirects use
the `monofs` OAuth2 client. Grafana's password:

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
| `monofs.storageClassName`, `storageSize`, `searchStorageSize` | Storage class and sizes (`""` = cluster default) |
| `monofs.logquery.enabled` | DuckDB sidecar; works on amd64 and arm64 |
| `features.search`, `features.prefetch*`, `valkey.enabled` | Feature toggles (on by default) |
| `lb.*` | lb-edge drain store, KVS address, OIDC |
| `lb.registryUrl` | Registry URL for Guardian's Traffic inventory; empty uses the chart `lb-edge` Service |
| `guardian.requireUiAuth` | Require Guardian UI/API authentication (default `false` for the local chart; set `true` with OIDC in production) |
| `agent.llm.baseUrl`, `agent.llm.model` | OpenAI-compatible LLM endpoint |
| `coreSre.enabled` | Push the Core SRE partition (k8s-top, Prometheus, Grafana) |
| `partitions.platform.enabled` | Push observe-only partitions for the Helm substrate (`guardian`, `monofs`, `monofs-search`); owned component partitions are pushed regardless |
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
helm uninstall strata -n strata
kind delete cluster --name strata-dev   # or: k3d cluster delete strata-dev
```

PVCs are retained by Kubernetes by default; delete them explicitly if you want
a clean slate.

## Not included yet

- Division tenants and Lollipop — onboarded through Guardian after install
