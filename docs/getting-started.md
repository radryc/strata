# Get started with Strata

This guide takes you from a clean machine to a running Strata stack you can
explore, then points to the path for deploying real workloads.

New to the project? Read the [Strata README](../README.md) first for what Strata
is and the six planes it connects.

## What you'll end up with

A local `kind` (or `k3d`) cluster running the full platform:

- **MonoFS** — virtual monorepo, platform state, OCI images, telemetry storage
- **Guardian** — declarative deployment control plane
- **Doctor** — privacy-first OTLP observability backend
- **LB-Edge** — L4 traffic routing and drains
- **Agent** — approval-gated platform assistant
- **Authentik** — SSO identity provider
- **Kestrel** — workspace app
- **Atlas** — capacity management (enabled by default by `strata up`)
- **Grafana + Prometheus** — legacy observability add-on

## Prerequisites

- Docker (enough resources for a multi-service local cluster)
- `kubectl` and Helm 3.12+
- `kind` (or `k3d` for k3s parity)
- Go 1.24+ (to build the `strata` CLI)

## 1. Install locally

```bash
git clone https://github.com/radryc/strata.git
cd strata
make strata-up
```

`make strata-up` checks the prerequisites above and, if any are missing, asks
before downloading and installing them. It then builds `./bin/strata` and runs
`./bin/strata up`. Use `make deps-check` to only report what is missing, or
`make deps` to check and install without starting the cluster.

`strata up` creates the `strata-dev` kind cluster (binding host ports 80/443),
installs `ingress-nginx`, deploys the Helm chart, and enables Atlas defaults.

For k3s parity (Traefik ingress, ServiceLB, local-path storage):

```bash
./bin/strata up --cluster k3d
```

Add the local hostnames to `/etc/hosts`:

```bash
echo "127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local \
  agent.strata.local lb.strata.local fcb.strata.local fencepost.strata.local \
  grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local \
  atlas.strata.local atlas-gateway.strata.local \
  3000.lb.strata.local 8080.lb.strata.local 8082.lb.strata.local 8083.lb.strata.local \
  8090.lb.strata.local 9090.lb.strata.local 18080.lb.strata.local 28088.lb.strata.local" \
  | sudo tee -a /etc/hosts
```

> First boot runs Authentik migrations, which can take 1–2 minutes.
> `authentik.strata.local` may return `503` until they finish.

## 2. Open the platform

| URL | Service | Login |
| --- | --- | --- |
| <http://authentik.strata.local> | Authentik IdP | `akadmin` / `password` (dev default) |
| <http://monofs.strata.local> | MonoFS UI | Authentik SSO |
| <http://doctor.strata.local/atlas> | Doctor UI | Authentik SSO |
| <http://kestrel.strata.local> | Kestrel | Authentik SSO |
| <http://guardian.strata.local> | Guardian UI | Direct |
| <http://agent.strata.local> | Agent UI | Authentik OIDC / token |
| <http://lb.strata.local> | LB Edge dashboard | Direct (local) |
| <http://fcb.strata.local> | FCB on-call console | Authentik SSO |
| <http://fencepost.strata.local> | Fencepost VPN console | `FENCEPOST_ADMIN_TOKEN` (`strata status --vpn`) |
| `<port>.lb.strata.local` | App behind LB Edge port | Varies by app |
| <http://atlas.strata.local> | Atlas API | `ATLAS_TOKEN` / OIDC |
| <http://grafana.strata.local> | Grafana | `admin` / password from `strata-secrets` |

Log in once at Authentik, then open MonoFS, Doctor, or Kestrel. Retrieve the
Grafana password with:

```bash
kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.GRAFANA_ADMIN_PASSWORD}' | base64 -d
```

## 3. Take the guided tour

The tour exercises the platform's real CLIs and APIs one feature at a time —
deployments, observability, alerting, backups, chaos, capacity, and more — with
UI checkpoints for each step:

```bash
./scripts/strata-demo.py        # browser dashboard on :19099
./scripts/strata-demo.py --cli  # terminal menu
./scripts/strata-demo.py --list # see all steps
```

Use `--step <name>` to run one feature or `--all --yes` for the full CLI run.

## 4. Deploy an application

Add a `guardian/partitions/<name>` bundle to your app repository and import it
with `guardianctl repo import` or the Guardian UI.

- Walkthrough: [onboarding-application.md](onboarding-application.md)
- Examples: [`examples/`](../examples)

## 5. Move to production

A local cluster is for evaluation. For a real cluster or cloud control plane:

- [Helm install guide](install.md)
- [Production Installation Guide](https://github.com/radryc/hub/blob/main/PRODUCTION.md)
- [Security hardening](hardening.md)
- [Post-quantum encryption](post-quantum.md)

## Understand the system

- [Architecture overview](architecture.md) — topology, components, bootstrap flow
- [Architecture deep dives](architecture/README.md) — code-grounded component design
- [stratasre.com/architecture](https://stratasre.com/architecture/) — visual system and capacity-plane topology

## Clean up

```bash
./bin/strata status
./bin/strata down                   # uninstall the release
./bin/strata down --delete-cluster  # also delete local strata-* clusters
```
