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
| `monofs/` | `monofs` | `monofs-server` (node-a alias), `node-b`, `node-c`, `monofs-router` (router-a alias), `router-b`, `monofs-fetcher` (fetcher-a alias), `fetcher-b`, `monofs-s3` |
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

MonoFS defaults to a distributed raft layout in the chart: three storage nodes
(`node-a`, `node-b`, `node-c`), two routers (`router-a`, `router-b`), two
fetchers (`fetcher-a`, `fetcher-b`), and a bundled path-style S3 emulator
(`monofs-s3`). The partition observes those workloads; adjust
`monofs.nodeCount`/`routerCount`/`fetcherCount` in Helm values and this bundle
if you change the replica counts. `monofs-server`, `monofs-router`, and
`monofs-fetcher` are compatibility alias Services.

If MonoFS or Guardian itself should become Guardian-owned later, remove the
workload from the Helm chart and drop `observeExisting` from that bundle;
Guardian can then create and manage it instead of adopting it.
