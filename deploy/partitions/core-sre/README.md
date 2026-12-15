# Core SRE partition

Guardian-owned observability plane on top of the Helm control plane.

| Asset | What |
|---|---|
| `k8s-top` | Polls the Kubernetes metrics API and exports OTLP to Doctor |
| `prometheus` | Scrapes Guardian, MonoFS router, Doctor, and annotated pods |
| `grafana` | Doctor datasources (metrics, logs, traces, alerts), core dashboards, Authentik SSO, `admin` / `GRAFANA_ADMIN_PASSWORD` fallback |

The partition is pushed by the Helm post-install Job
(`coreSre.enabled=true`, image `strata-bootstrap`). You can also push it by
hand:

```bash
export GUARDIAN_MONOFS_ROUTER=127.0.0.1:19090
export GUARDIAN_MONOFS_TOKEN="$(kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.MONOFS_TOKEN}' | base64 -d)"
export GUARDIAN_MONOFS_ALLOW_PLAINTEXT=true
export STRATA_NAMESPACE=strata
export STRATA_IMAGE_REGISTRY=ghcr.io/radryc/strata
export STRATA_IMAGE_TAG=v0.1.0

kubectl -n strata port-forward svc/monofs-router 19090:9090 &
kubectl -n strata port-forward svc/monofs-server 9000:9000 &
./deploy/bootstrap/push-core-sre.sh ./deploy/partitions/core-sre
```

## Notes

- Cluster-scoped RBAC (`strata-core-sre`) is owned by the Helm chart; the
  partition only applies namespaced Deployments/Services/ConfigMaps.
- `k8s-top` requires `metrics-server` (managed clusters usually have it; kind
  does not). It authenticates to Doctor with `DOCTOR_OTLP_HEADERS`, which the
  chart adds to `strata-secrets`.
- The OpenTelemetry collector is deferred: the published
  `otel/opentelemetry-collector-contrib` images tested had a missing dynamic
  loader. `k8s-top` exports directly to Doctor (`doctor-ingest:4317`) until a
  working image is pinned.
- The partition targets namespace `strata`; the push script rewrites
  `namespace: strata` when `STRATA_NAMESPACE` differs.
