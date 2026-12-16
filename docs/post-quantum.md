# Post-Quantum Encryption Architecture

Strata natively protects data in transit, keys at rest, source pushes, and disaster-recovery backups against **harvest-now-decrypt-later (HNDL)** attacks and future cryptographically relevant quantum computers. Post-quantum cryptography is built into Strata's shared transport and storage libraries using NIST-standardized algorithms (**FIPS 203 ML-KEM**, **FIPS 204 ML-DSA**, and **FIPS 202 SHA3-256**) paired with classical primitives in hybrid constructions so security holds unless *both* the classical and post-quantum assumptions are broken simultaneously.

---

## Cryptographic Primitives & Standards

| Layer | Algorithm / Construction | Standard | Purpose |
| :--- | :--- | :--- | :--- |
| **TLS 1.3 Key Exchange** | `X25519MLKEM768` (default top preference), `SecP256r1MLKEM768`, `SecP384r1MLKEM1024` | NIST **FIPS 203** (ML-KEM-768 / ML-KEM-1024) + RFC 7748 / FIPS 186-5 | Ephemeral hybrid forward secrecy protecting gRPC and HTTP traffic against harvest-now-decrypt-later |
| **At-Rest Key Transport (DEK Wrapping)** | Hybrid `X25519 + ML-KEM-768` (`KEMKeyProvider` / `HybridKEMKeyProvider`) with SHA3-256 transcript + `HKDF-SHA3-256` + `AES-256-GCM` | NIST **FIPS 203** + SP 800-56C / FIPS 197 | Wraps 32-byte archive and backup DEKs without exposing plaintext `MONOFS_ENCRYPTION_KEY` in container environments |
| **Commit & Manifest Signatures** | Hybrid `Ed25519 + ML-DSA-65` over length-prefixed, domain-separated `SHA3-256` transcripts | NIST **FIPS 204** (ML-DSA-65) + RFC 8032 | Authenticates MonoFS source pushes and backup manifests; both classical and PQ halves must verify (`ModeHybrid`) |
| **Payload & Archive AEAD** | `AES-256-GCM` (`HKDF-SHA3-256` per-message key from 32B random salt + 12B nonce) and `ChaCha20-Poly1305` (`PKGRv2`) | FIPS 197 / RFC 8439 | 256-bit symmetric confidentiality & integrity (Grover-resistant 128-bit post-quantum security margin) |
| **Content Addressing & Hashing** | `SHA3-256` (`sha3-256:<hex>`), 256-bit `HMAC-SHA256` (`sse` & Doctor PII tokenization) | NIST **FIPS 202** | Quantum-resistant hashing & deterministic privacy tokenization |

---

## End-to-End Post-Quantum Data Flow

```mermaid
flowchart LR
    Client["CLI / FUSE / Browser / Agent<br/>(STRATA_TLS_PQC=preferred|required)"]
    PKI["monofs-pqkey / strata-pq Secret<br/>X25519+ML-KEM-768 & Ed25519+ML-DSA-65"]
    Router["MonoFS Router<br/>TLS 1.3 ML-KEM · Verify ML-DSA-65"]
    Nodes["MonoFS Storage Nodes & KVS<br/>TLS 1.3 ML-KEM · Raft/gRPC"]
    Fetcher["MonoFS Fetcher & Packager<br/>Unwrap DEK via ML-KEM-768<br/>PKGRv2 / AES-256-GCM / ChaCha20"]
    Control["Guardian · Doctor · LB-Edge · Atlas · Kestrel<br/>TLS 1.3 X25519MLKEM768 / ML-KEM-1024"]
    Backup["monofs-backup<br/>--encryption pq-mlkem · ML-DSA-65 Manifests"]

    PKI -->|"client-signing.json"| Client
    PKI -->|"at-rest.kem.json + dek.wrapped + verifier.json"| Router
    PKI -->|"at-rest.kem.json + dek.wrapped"| Fetcher
    PKI -->|"pq-seal / --pq-signing-key"| Backup

    Client -->|"TLS 1.3 X25519MLKEM768 + ML-DSA-65 commit sig"| Router
    Router <-->|"TLS 1.3 X25519MLKEM768"| Nodes
    Router <-->|"TLS 1.3 X25519MLKEM768"| Fetcher
    Control <-->|"TLS 1.3 X25519MLKEM768"| Router
    Fetcher -->|"Encrypted .pack archives (S3/GCS)"| Backup
```

---

## Component Coverage Matrix

| Component / Library | Transport PQC (`STRATA_TLS_PQC`) | At-Rest / Application PQC | Implementation |
| :--- | :--- | :--- | :--- |
| **`tlsx` (shared Go TLS/mTLS + CLI)** | `X25519MLKEM768`, `SecP256r1MLKEM768`, `SecP384r1MLKEM1024` (`preferred` default when TLS active; `required` rejects classical-only) | Generates per-service configs with `STRATA_TLS_PQC=preferred` via `tlsx env` / `mtls.env` | [`tlsx/tls.go`](https://github.com/radryc/tlsx/blob/main/tls.go), [`tlsx/env.go`](https://github.com/radryc/tlsx/blob/main/env.go) |
| **MonoFS** (`router`, `server`, `fetcher`, `search`, `registry`, `logquery`, `client`) | Active via `internal/transport` + `internal/pqcrypto/tls.go` | Hybrid `X25519+ML-KEM-768` DEK wrapping; hybrid `Ed25519+ML-DSA-65` source-push verification (`MONOFS_PQ_REQUIRE_COMMIT_SIG`); `HKDF-SHA3-256` + `AES-256-GCM` envelopes; `SHA3-256` digests | [`monofs/internal/pqcrypto`](https://github.com/radryc/monofs/tree/main/internal/pqcrypto), [`monofs/cmd/monofs-pqkey`](https://github.com/radryc/monofs/tree/main/cmd/monofs-pqkey) |
| **Guardian** (`guardiand`, `guardianctl`, `pusher-k8s`, `pusher-aws`, `pusher-gcp`) | Active via `internal/tlsxutil` + `monofs/pkg/pqtls` | `guardianctl dev setup/init/deploy` provisions `shared/secrets/pq/` via `EnsurePQSecrets`; `InjectMTLS` propagates `STRATA_TLS_PQC` | [`guardian/internal/tlsxutil`](https://github.com/radryc/guardian/blob/main/internal/tlsxutil/tlsxutil.go), [`guardian/internal/bootstrap/pq.go`](https://github.com/radryc/guardian/blob/main/internal/bootstrap/pq.go) |
| **Doctor** (`ingest`, `query`, `rules`, `sentinel`, `oncall`, `status`) | Active via `internal/tlsconfig` + `monofs/pkg/pqtls` | 256-bit pre-WAL PII/PCI `HMAC-SHA256` tokenization; `AES-256-GCM` federation token shards; encrypted MonoFS telemetry chunks | [`doctor/internal/tlsconfig`](https://github.com/radryc/doctor/blob/main/internal/tlsconfig/tlsconfig.go) |
| **LB-Edge** (`lb-edge`, `lb-registry`) | Active via `internal/tlsutil` + `monofs/pkg/pqtls` | Control-plane KVS mTLS + data-plane TLS termination | [`lb/internal/tlsutil`](https://github.com/radryc/lb/blob/main/internal/tlsutil/tlsutil.go) |
| **KVS** (embedded Raft store) | Active via `internal/pqtls` across Raft & gRPC | Protects Guardian, MonoFS, and LB-Edge state replication | [`kvs/internal/pqtls`](https://github.com/radryc/kvs/blob/main/internal/pqtls/pqtls.go) |
| **Atlas** (`atlasd`, `atlas-agent`, `atlas-gateway`, MonoFS store) | Active via `internal/tlsconfig` + `monofs/pkg/pqtls` across gRPC, HTTP, and MonoFS dials | Mirrors `/atlas/v1` state over hybrid ML-KEM TLS | [`atlas/internal/tlsconfig`](https://github.com/radryc/atlas/blob/main/internal/tlsconfig/tlsconfig.go) |
| **Kestrel** (workspace service) | Active via `internal/tlsconfig` (stdlib Go 1.26) on HTTP listener and outbound on-call client | Session & API transport protected with hybrid ML-KEM TLS 1.3 | [`kestrel/internal/tlsconfig`](https://github.com/radryc/kestrel/blob/main/internal/tlsconfig/tlsconfig.go) |
| **Agent** (Python backend + Nightwatch) | `STRATA_TLS_PQC=off\|preferred\|required` in `app/security/tls.py`; enforces TLS 1.3, configures `X25519MLKEM768` groups when OpenSSL 3.5+ is present, fails closed in `required` mode | Signs workspace commits via `MONOFS_PQ_SIGNING_KEY_JSON` (`client-signing.json`) | [`agent/backend/app/security/tls.py`](https://github.com/radryc/agent/blob/main/backend/app/security/tls.py) |
| **Packager & `cfg`** | N/A (library) | `HybridKEMKeyProvider` & `HybridKEMKeyRingProvider` (`X25519+ML-KEM-768` + `HKDF-SHA3-256` + `AES-256-GCM`) for `PKGRv2` envelope wrapping & rotation; 256-bit `ChaCha20-Poly1305` archive encryption | [`packager/pipeline/pqkem.go`](https://github.com/radryc/packager/blob/main/pipeline/pqkem.go) |
| **`sse` (Searchable Encryption)** | N/A (library) | 256-bit `HMAC-SHA256` tenant search tokens (`sse.GenerateKey`) | [`sse/keys.go`](https://github.com/radryc/sse/blob/main/keys.go) |
| **`monofs-backup` (Backup & DR)** | `STRATA_TLS_PQC` on backup CronJobs | `--encryption pq-mlkem` (`SealBlobPQ`/`OpenBlobPQ` via `pq-seal`/`pq-open`) and hybrid `Ed25519+ML-DSA-65` manifest signing (`--pq-signing-key`, `--pq-verify-keys`) | [`monofs/pkg/backup/pqcrypto.go`](https://github.com/radryc/monofs/blob/main/pkg/backup/pqcrypto.go) |
| **Kubernetes Helm & `strata` CLI** | `tls.pqc` (`preferred` default; `--tls-pqc=required`) wired to every workload | `pq.*` chart values (`strata-pq` Secret or `pq.existingSecret`); `monofs-pqkey` shipped in `strata-bootstrap`; `--pq-require-commit-sig` | [`deploy/helm/strata/values.yaml`](../deploy/helm/strata/values.yaml), [`cmd/strata/main.go`](../cmd/strata/main.go) |
| **AWS ECS CDK** | `tlsPqc` prop/context (`preferred` default) on `StrataStack` and `ObservabilityStack` | `pqSecretArn` injects Secrets Manager keys (`at-rest.kem.json`, `at-rest.dek.wrapped.b64`, `verifier.json`) into MonoFS router/fetcher | [`aws/lib/strata-stack.ts`](https://github.com/radryc/aws/blob/main/lib/strata-stack.ts) |

---

## Configuration & CLI Reference

### Transport Policy (`STRATA_TLS_PQC`)

`STRATA_TLS_PQC` is independent of `STRATA_TLS_MODE` (`off | optional | required`):

| Value | Behavior when TLS is enabled (`optional` or `required`) |
| :--- | :--- |
| `preferred` *(default)* | Sets `MinVersion = TLS 1.3` and places `X25519MLKEM768`, `SecP256r1MLKEM768`, and `SecP384r1MLKEM1024` ahead of classical `X25519` and `P-256` for seamless rolling upgrades. |
| `required` | Sets `MinVersion = TLS 1.3` and **restricts** key exchange exclusively to `X25519MLKEM768`, `SecP256r1MLKEM768`, and `SecP384r1MLKEM1024`. Classical-only peers are rejected at the TLS handshake. |
| `off` | Disables post-quantum curve overrides (classical TLS behavior). |

> **Important:** `STRATA_TLS_MODE` defaults to `off` for zero-friction local development. To enforce post-quantum transport encryption in production, set **`STRATA_TLS_MODE=required`** alongside **`STRATA_TLS_PQC=required`**.

### At-Rest & Commit-Signing Variables

| Variable | Services | Purpose |
| :--- | :--- | :--- |
| `MONOFS_PQ_KEM_KEY_JSON` / `MONOFS_PQ_KEM_KEY_FILE` | `monofs-router`, `monofs-fetcher` | Hybrid `X25519 + ML-KEM-768` private decapsulation key |
| `MONOFS_PQ_WRAPPED_DEK_B64` / `MONOFS_PQ_WRAPPED_DEK_FILE` | `monofs-router`, `monofs-fetcher` | ML-KEM-wrapped 32-byte at-rest DEK (`WrappedDEK`) |
| `MONOFS_PQ_VERIFY_KEYS_JSON` / `MONOFS_PQ_VERIFY_KEYS_FILE` | `monofs-router` | Allowed hybrid `Ed25519 + ML-DSA-65` client public keys |
| `MONOFS_PQ_SIGNING_KEY_JSON` / `MONOFS_PQ_SIGNING_KEY_FILE` | `monofs-client`, `agent` | Hybrid `Ed25519 + ML-DSA-65` signing key for source pushes |
| `MONOFS_PQ_REQUIRE_COMMIT_SIG` | `monofs-router` | `true` rejects source pushes without a valid hybrid signature |

---

## Production Rollout Guide

### 1. Provision Post-Quantum Keys (`monofs-pqkey`)

Generate the hybrid `X25519 + ML-KEM-768` at-rest wrapping bundle and `Ed25519 + ML-DSA-65` commit-signing keys:

```bash
# 1. Generate X25519 + ML-KEM-768 keypair and wrap a fresh 32-byte archive DEK
monofs-pqkey gen-kem -id prod-at-rest -out at-rest.kem.json -pub-out at-rest.kem.pub.json
monofs-pqkey wrap-dek -pub at-rest.kem.pub.json -out at-rest.dek.wrapped
base64 -w0 at-rest.dek.wrapped > at-rest.dek.wrapped.b64

# 2. Generate hybrid Ed25519 + ML-DSA-65 client signing key & router verifier set
monofs-pqkey gen-signing -id prod-client-1 -out client-signing.json -pub-out client.pub.json
monofs-pqkey verifier -out verifier.json client.pub.json
```

### 2. Deploy on Kubernetes (Helm / `strata` CLI)

Create the `strata-pq` Secret from the generated bundle, then install or upgrade with strict post-quantum enforcement:

```bash
kubectl -n strata create secret generic strata-pq \
  --from-file=at-rest.kem.json=at-rest.kem.json \
  --from-file=at-rest.dek.wrapped.b64=at-rest.dek.wrapped.b64 \
  --from-file=verifier.json=verifier.json \
  --from-file=client-signing.json=client-signing.json

# Install or upgrade with strict post-quantum TLS and mandatory hybrid commit signatures
./bin/strata up --cluster existing --kubeconfig ~/.kube/cluster.yaml \
  --tls-pqc required --pq-require-commit-sig
```

Or via Helm directly:

```bash
helm upgrade --install strata oci://ghcr.io/radryc/charts/strata \
  -n strata --create-namespace \
  --set tls.pqc=required \
  --set pq.existingSecret=strata-pq \
  --set monofs.pqRequireCommitSig=true \
  -f strata.yaml
```

### 3. Deploy on AWS ECS (CDK)

Store `at-rest.kem.json`, `at-rest.dek.wrapped.b64`, and `verifier.json` as a JSON secret in AWS Secrets Manager, then pass its ARN and strict PQC context flags:

```bash
cdk deploy StrataStack ObservabilityStack \
  -c tlsPqc=required \
  -c pqSecretArn=arn:aws:secretsmanager:eu-west-1:123456789012:secret:strata-pq-xxxxxx \
  -c pqRequireCommitSig=true
```

### 4. Encrypt & Sign Backups (`monofs-backup`)

```bash
# Seal backup artifacts with X25519 + ML-KEM-768
monofs-backup pq-seal --pub at-rest.kem.pub.json --in backup.tar.zst --out backup.tar.zst.pq --aad nightly

# Build & sign a backup manifest with Ed25519 + ML-DSA-65
monofs-backup manifest --dir /backup --id prod-20261215 \
  --encryption pq-mlkem --key-id prod-at-rest \
  --pq-signing-key client-signing.json \
  --out /backup/manifests/prod-20261215.json \
  --unit monofs-meta=checkpoints

# Verify both unit checksums and the hybrid ML-DSA-65 manifest signature
monofs-backup verify --manifest /backup/manifests/prod-20261215.json --dir /backup --pq-verify-keys verifier.json
```

---

## Cryptographic Boundaries

Strata documents security boundaries honestly rather than overclaiming:

1. **X.509 Peer Certificates:** Hybrid TLS (`X25519MLKEM768` / `SecP256r1MLKEM768` / `SecP384r1MLKEM1024`) protects session confidentiality against harvest-now-decrypt-later today. X.509 certificate authentication chains still rely on ECDSA/Ed25519/RSA until Go `crypto/x509`, SPIFFE, and cluster PKI issuers (cert-manager / Vault) standardize ML-DSA X.509 certificates. At the application layer, hybrid `Ed25519 + ML-DSA-65` commit and manifest signatures provide quantum-resistant authentication now.
2. **Python Agent OpenSSL Runtime:** The Agent Python service enforces TLS 1.3 and configures hybrid ML-KEM groups when running on OpenSSL 3.5+ (`SSLContext.set_groups`). On older OpenSSL runtimes (`< 3.5`), `STRATA_TLS_PQC=preferred` logs a warning and preserves TLS 1.3, while **`STRATA_TLS_PQC=required` fails closed at startup** rather than silently downgrading.
3. **Legacy CAS Keys:** Existing `_blobs/<sha256>` keys retain SHA-256 addressing for backward-compatible reads while new `pqcrypto` content addressing supports `sha3-256:<hex>`.
