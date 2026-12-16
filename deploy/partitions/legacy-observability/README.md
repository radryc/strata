# legacy-observability partition

Guardian-owned legacy observability plane on top of the Helm control plane
(renamed from the old `core-sre` partition).

| Asset | What |
|---|---|
| `k8s-top` | Polls the Kubernetes metrics API and exports OTLP to Doctor |
| `prometheus` | Scrapes Guardian, MonoFS router, Doctor, and annotated pods |
| `grafana` | Doctor datasources (metrics, logs, traces, alerts), core dashboards, Authentik SSO, `admin` / `GRAFANA_ADMIN_PASSWORD` fallback |

The partition is pushed by the Helm post-install Job
(`legacyObservability.enabled=true`, deprecated alias `coreSre.enabled`, image
`strata-bootstrap`). You can also push it by hand:

```bash
export GUARDIAN_MONOFS_ROUTER=127.0.0.1:19090
export GUARDIAN_MONOFS_TOKEN="$(kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.MONOFS_TOKEN}' | base64 -d)"
export GUARDIAN_MONOFS_ALLOW_PLAINTEXT=true
export STRATA_NAMESPACE=strata
export STRATA_IMAGE_REGISTRY=ghcr.io/radryc/strata
export STRATA_IMAGE_TAG=v0.1.0
export STRATA_LEGACY_DIR=./deploy/partitions/legacy-observability
export STRATA_LEGACY_OBSERVABILITY=true
export STRATA_PLATFORM_PARTITIONS=""
export STRATA_GENERATED_PARTITIONS=""

kubectl -n strata port-forward svc/monofs-router 19090:9090 &
kubectl -n strata port-forward svc/monofs-server 9000:9000 &
./deploy/bootstrap/push-partitions.sh
```

## Security notes

- Grafana SSO users are auto-assigned the read-only `Viewer` role. Do not
  assign `Editor` to untrusted SSO users: Grafana alerting contact-point tests
  can issue server-side requests into the cluster (SSRF).
- Prometheus lifecycle endpoints (`/-/reload`, `/-/quit`) are disabled. The
  Prometheus API is still unauthenticated by default in this reference
  deployment; put it behind an authenticating proxy or restrict its ingress
  before exposing it outside a trusted network.

## Notes

- Cluster-scoped RBAC (`strata-legacy-observability`) is owned by the Helm chart; the
  partition only applies namespaced Deployments/Services/ConfigMaps.
- All chart-managed partitions, including this one, are members of the Guardian
  virtual set `Core SRE`.
- `k8s-top` requires `metrics-server` (managed clusters usually have it; kind
  does not). It authenticates to Doctor with `DOCTOR_OTLP_HEADERS`, which the
  chart adds to `strata-secrets`.
- The chart now deploys a central OpenTelemetry collector at
  `otel-collector.otel.svc.cluster.local:4317/4318`; `k8s-top` still exports
  directly to Doctor (`doctor-ingest:4317`) with its bearer header.
- The partition targets namespace `strata`; the push script rewrites
  `namespace: strata` when `STRATA_NAMESPACE` differs.
