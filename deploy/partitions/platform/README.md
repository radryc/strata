# Platform partitions

Observe-only partitions for the two components Helm still owns: MonoFS (the
storage substrate) and Guardian (the control plane). Each bundle adopts the
chart-managed Deployment with `observeExisting: true`, so pushing these
partitions never duplicates or fights the Helm release. What you get in the
Guardian UI is one row per substrate component with its own assets, drift
report, and health probes.

| Directory | Partition | Assets |
|---|---|---|
| `guardian/` | `guardian` | `guardiand`, `guardian-pusher-k8s` |
| `monofs/` | `monofs` | `monofs-server`, `monofs-router`, `monofs-fetcher` (single node) |
| `monofs-search/` | `monofs-search` | `monofs-search` |

Everything else — Valkey, Authentik, Doctor, LB, Agent, Kestrel, backups,
chaos, and the runbook worker — is **owned** by Guardian through chart-rendered
partition bundles (`files/partitions/*.yaml` in the Helm chart). Those are
pushed by the same post-install Job and do not appear in this directory.

Push the observe-only partitions by hand (after port-forwarding the router and
server):

```bash
export GUARDIAN_MONOFS_ROUTER=127.0.0.1:19090
export GUARDIAN_MONOFS_TOKEN="$(kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.MONOFS_TOKEN}' | base64 -d)"
export GUARDIAN_MONOFS_ALLOW_PLAINTEXT=true
export STRATA_NAMESPACE=strata
export STRATA_IMAGE_REGISTRY=ghcr.io/radryc/strata
export STRATA_IMAGE_TAG=v0.1.0
export STRATA_PLATFORM_PARTITIONS="guardian monofs monofs-search"

./deploy/bootstrap/push-platform-partitions.sh
```

MonoFS is single-node in the chart (`monofs-server` Deployment + one PVC). The
old distributed raft layout is not part of this bundle, so the partition does
not expect `node-a`/`node-b` StatefulSets.

If MonoFS or Guardian itself should become Guardian-owned later, remove the
workload from the Helm chart and drop `observeExisting` from that bundle;
Guardian can then create and manage it instead of adopting it.
