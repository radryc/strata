# Prepared bootstrap partition

> **Legacy bootstrap docs.** The shell bootstrap (`scripts/bootstrap.sh`,
> `dev-kind-up.sh`, `k8s-up.sh`, `bootstrap/`) has been retired and archived.
> Use [install.md](install.md) and `strata up` for the supported path. Commands and
> paths below are historical.


The public repository ships a prepared example app at:

```text
examples/onboarding-app/
├── .guardian/config.yaml
├── app/
└── README.md
```

It is deliberately free of private keys, account IDs, and registry credentials.
The chart owns the platform workloads; this example shows the application-owned
partition layout imported with `guardianctl repo import`.

## Customize it

Copy the directory into your application repository:

```bash
mkdir -p ../my-app/guardian/partitions
cp -R examples/onboarding-app ../my-app
```

Then:

1. rename the partition in `partition.hcl`;
2. set the image reference in `intents/app.hcl`;
3. adjust the namespace and resources;
4. add the matching `.guardian/config.yaml` (see the sample application);
5. push it with `guardianctl repo import --name my-app --source ../my-app` (or register the
   repository with `guardianctl repo add` + `repo import`).

## Secrets

Do not put private keys in the partition. Use a `Secret` asset with a
`secretRef`:

```yaml
- type: Secret
  name: db-password
  properties:
    secretRef: monofs-secret://my-app/db-password
```

The bootstrap generates only local development tokens for the platform itself
and stores them in `.strata/dev.env`, which is gitignored. Production secrets
belong in your secret manager or Kubernetes Secret, not in this repository.
