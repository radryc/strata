# Onboard an application from its own repository

> **Legacy bootstrap docs.** The shell bootstrap (`scripts/bootstrap.sh`,
> `dev-kind-up.sh`, `k8s-up.sh`, `bootstrap/`) has been retired and archived.
> Use [install.md](install.md) and `strata up` for the supported path. Commands and
> paths below are historical.


Strata expects each application to own a **dedicated partition** inside its
repository. Guardian reads that partition, compiles it, and reconciles it to the
target pusher (Kubernetes or AWS).

This keeps the application repository self-contained: application code, CI, and
the deployment contract live together.

## Repository layout

```text
my-app/
├── .guardian/config.yaml                     # repo registration
├── app/                                      # application source
│   ├── Dockerfile
│   └── ...
├── .github/workflows/strata-deploy.yml       # optional CI
└── guardian/partitions/my-app/               # dedicated partition
    ├── partition.hcl
    ├── intents/
    │   └── app.hcl
    └── payloads/                             # optional config/scripts
```

The partition name must match the directory name and the `partition` field in
`.guardian/config.yaml`.

## 1. Create `.guardian/config.yaml`

```yaml
apiVersion: guardian/v1alpha1
kind: RepoConfig
pusher:
  name: k8s-main
  description: Kubernetes cluster used by this application
repo:
  name: my-app
  partition: my-app
  source: .
  description: My application managed by Guardian
```

For AWS, set the pusher to the AWS pusher registered in Guardian, for example
`aws-123456789012`, and add the target account/region to the intent.

## 2. Create the partition

`guardian/partitions/my-app/partition.hcl`:

```hcl
partition "my-app" {
  metadata {
    labels = {
      role = "application"
    }
  }
  deletion_policy = "destroy"
  reconciliation {
    mode     = "auto"
    interval = "1m"
  }
  defaults {
    probes {
      enabled    = true
      interval   = "30s"
      timeout    = "3s"
      retries    = 2
      http_paths = ["/healthz"]
    }
  }
}
```

`guardian/partitions/my-app/intents/app.hcl`:

```hcl
intent "app" {
  intent_type   = "standard"
  target_pusher = "k8s-main"
  target {
    cluster   = "k8s-main"
    namespace = "my-app"
  }
  asset "app" {
    type = "Compute"
    properties = {
      image           = "ghcr.io/your-org/my-app:sha-<commit>"
      imagePullPolicy = "IfNotPresent"
      env             = { PORT = "8080" }
      ports = [{
        containerPort = 8080
        name          = "http"
        protocol      = "TCP"
        servicePort   = 8080
      }]
      resources = {
        limits   = { cpu = "250m", memory = "256Mi" }
        requests = { cpu = "50m", memory = "64Mi" }
      }
    }
  }
  asset "app-health" {
    type       = "Probe"
    depends_on = ["app"]
    properties = {
      target   = "app"
      type     = "http"
      path     = "/healthz"
      port     = 8080
      interval = "30s"
      timeout  = "3s"
      retries  = 2
    }
  }
}
```

No credentials belong in the repository. If the application needs a secret,
add a `Secret` asset with `secretRef` (for example
`monofs-secret://my-app/db-password`) and create the referenced secret through
Guardian or your secret manager.

## 3. Build and publish the image

Any registry works. Example:

```bash
docker build -t ghcr.io/your-org/my-app:"sha-$(git rev-parse --short HEAD)" ./app
docker push ghcr.io/your-org/my-app:"sha-$(git rev-parse --short HEAD)"
```

Commit the same image reference in `intents/app.hcl`, or use an HCL `variable`
with a `terraform.tfvars` value rendered in CI before pushing the partition.

## 4. Onboard the repository

### Local kind / existing cluster

Point `guardianctl` at MonoFS, then import the app's partition bundle:

```bash
export GUARDIAN_MONOFS_ROUTER=127.0.0.1:19090
export GUARDIAN_MONOFS_TOKEN="$(kubectl -n strata get secret strata-secrets \
  -o jsonpath='{.data.MONOFS_TOKEN}' | base64 -d)"
export GUARDIAN_MONOFS_ALLOW_PLAINTEXT=true

guardianctl repo import --name my-app --source ../my-app --partition my-app
```

Use the equivalent router/token for a remote cluster (or the Guardian UI). The
sample app lives under `examples/onboarding-app`; import it the same way.

For an AWS pusher, set the pusher name in `.guardian/config.yaml` and the
account/region in the intent. `--pusher` is only needed with `--register`.

### Manifest-only path

If you do not want to register a repository, push the partition directly.
With OIDC enforced, use the MonoFS token path so no browser session is needed:

```bash
guardianctl --monofs-router monofs.example.com:9090 \
  --monofs-token "$MONOFS_TOKEN" partition push \
  --dir ../my-app/guardian/partitions/my-app
```

## 5. CI example

```yaml
name: Deploy with Strata

on:
  push:
    branches: [main]

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - run: |
          IMAGE="ghcr.io/${{ github.repository }}:sha-${GITHUB_SHA::8}"
          docker build -t "$IMAGE" ./app
          docker push "$IMAGE"
          sed -i "s|image           = .*|image           = \"$IMAGE\"|" guardian/partitions/my-app/intents/app.hcl
      - name: Push partition
        env:
          MONOFS_ROUTER: ${{ secrets.MONOFS_ROUTER }}
          MONOFS_TOKEN: ${{ secrets.MONOFS_TOKEN }}
        run: |
          go install github.com/radryc/guardian/cmd/guardianctl@latest
          guardianctl --monofs-router "$MONOFS_ROUTER" \
            --monofs-token "$MONOFS_TOKEN" partition push \
            --dir guardian/partitions/my-app
```

Use a dedicated Guardian service token or OIDC workload identity in CI. Do not
store a human SSO session.

## 6. Verify

```bash
guardianctl --guardian-url "$GUARDIAN_URL" partition status --partition my-app
guardianctl --guardian-url "$GUARDIAN_URL" intent status --partition my-app --intent app
kubectl -n my-app get deploy,svc,pods
```

Guardian exposes drift and apply failures in the UI and through `intent status`.

## What the bootstrap prepared for you

`examples/onboarding-app/` is a ready-to-render example repository with a
`.guardian/config.yaml`. It contains no private keys or account IDs, so it is
safe to copy and commit.

The sample application under `examples/onboarding-app/` is the same layout as a
real application repository and can be copied as a starting point.
