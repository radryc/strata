# Strata documentation

Start here:

| Guide | Use it when |
|---|---|
| [getting-started.md](getting-started.md) | **You want a guided walkthrough from install to first app** |
| [post-quantum.md](post-quantum.md) | **You want full post-quantum encryption details (ML-KEM-768/1024 TLS, ML-KEM DEK wrapping, ML-DSA-65 signatures, backups, K8s & AWS rollout)** |
| [architecture.md](architecture.md) | You want the repository layout, platform topology, and bootstrap flow |
| [architecture/](architecture/README.md) | You want the deep, code-grounded architecture of every public component |
| [local-kind.md](local-kind.md) | **Legacy**: old shell kind stack. Use [install.md](install.md) and `strata up`. |
| [kubernetes.md](kubernetes.md) | **Legacy**: use `strata up --cluster existing` instead. |
| [access-and-login.md](access-and-login.md) | Login/users (some sections reflect the legacy bootstrap) |
| [aws.md](aws.md) | You want the control plane on AWS ECS/Fargate |
| [onboarding-application.md](onboarding-application.md) | You want to deploy an app from its own repository |
| [bootstrap-partition.md](bootstrap-partition.md) | **Legacy** partition template; app onboarding is in [onboarding-application.md](onboarding-application.md). |
| [hardening.md](hardening.md) | You want production security hardening settings (PQC, auth, TLS, SSRF, PII, audit) |

The quickest path:

```bash
make strata
./bin/strata up
./scripts/strata-demo.py          # web dashboard; add --cli for terminal menu
```

The old shell bootstrap (`scripts/bootstrap.sh`, `dev-kind-up.sh`, `bootstrap/`)
is retired; see [install.md](install.md) for the supported install path.
