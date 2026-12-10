#!/usr/bin/env bash
# Shared helpers for the public Strata bootstrap scripts.
set -euo pipefail

STRATA_ROOT="${STRATA_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
STRATA_STATE_DIR="${STRATA_STATE_DIR:-$STRATA_ROOT/.strata}"
STRATA_ENV_FILE="${STRATA_ENV_FILE:-$STRATA_STATE_DIR/dev.env}"
STRATA_NAMESPACE="${STRATA_NAMESPACE:-strata}"
STRATA_KIND_CLUSTER="${STRATA_KIND_CLUSTER:-strata-dev}"
STRATA_IMAGE_PREFIX="${STRATA_IMAGE_PREFIX:-strata}"
STRATA_IMAGE_TAG="${STRATA_IMAGE_TAG:-dev}"
STRATA_APP_IMAGE="${STRATA_APP_IMAGE:-$STRATA_IMAGE_PREFIX/onboarding-app:$STRATA_IMAGE_TAG}"
STRATA_APP_PARTITION="${STRATA_APP_PARTITION:-onboarding-app}"

# LB Edge operator drains + SSO. KVS is the preferred durable store.
LB_DRAIN_STORE="${LB_DRAIN_STORE:-kvs}"
LB_KVS_ADDR="${LB_KVS_ADDR:-monofs-server.${STRATA_NAMESPACE}.svc.cluster.local:9000}"
LB_DRAIN_PREFIX="${LB_DRAIN_PREFIX:-/lb/operator-drains/v1}"
LB_DRAIN_TTL="${LB_DRAIN_TTL:-24h}"
LB_CONTROL_GROUPS="${LB_CONTROL_GROUPS:-platform-admins,sre,authentik Admins}"
LB_OIDC_ISSUER="${LB_OIDC_ISSUER:-${MONOFS_OIDC_ISSUER:-}}"
LB_OIDC_AUDIENCE="${LB_OIDC_AUDIENCE:-${MONOFS_OIDC_AUDIENCE:-}}"
LB_OIDC_CLIENT_ID="${LB_OIDC_CLIENT_ID:-${MONOFS_OIDC_CLIENT_ID:-}}"
LB_OIDC_CLIENT_SECRET="${LB_OIDC_CLIENT_SECRET:-${MONOFS_OIDC_CLIENT_SECRET:-}}"
LB_OIDC_REDIRECT_URL="${LB_OIDC_REDIRECT_URL:-http://localhost:18081/auth/callback}"
LB_OIDC_AUTH_URL="${LB_OIDC_AUTH_URL:-${MONOFS_OIDC_AUTH_URL:-}}"
LB_OIDC_TOKEN_URL="${LB_OIDC_TOKEN_URL:-}"
LB_OIDC_END_SESSION_URL="${LB_OIDC_END_SESSION_URL:-${MONOFS_OIDC_END_SESSION_URL:-}}"
if [[ -n "$LB_OIDC_ISSUER" ]]; then
  LB_AUTH_REQUIRE="${LB_AUTH_REQUIRE:-true}"
else
  LB_AUTH_REQUIRE="${LB_AUTH_REQUIRE:-false}"
fi
export LB_DRAIN_STORE LB_KVS_ADDR LB_DRAIN_PREFIX LB_DRAIN_TTL LB_CONTROL_GROUPS \
  LB_OIDC_ISSUER LB_OIDC_AUDIENCE LB_OIDC_CLIENT_ID LB_OIDC_CLIENT_SECRET \
  LB_OIDC_REDIRECT_URL LB_OIDC_AUTH_URL LB_OIDC_TOKEN_URL LB_OIDC_END_SESSION_URL \
  LB_AUTH_REQUIRE

# Doctor Sentinel notification defaults. FCB is the built-in receiver, but it
# needs an fcm-bridge backend; when none is configured the built-in fallback is
# left disabled so a plain `bootstrap up` stays self-contained. Set
# DOCTOR_SENTINEL_FCB_BACKEND_URL (and optionally its secret) to enable it, or
# set DOCTOR_SENTINEL_DEFAULT_RECEIVER explicitly to override or disable it.
DOCTOR_SENTINEL_DELIVERY_ENABLED="${DOCTOR_SENTINEL_DELIVERY_ENABLED:-false}"
DOCTOR_SENTINEL_FCB_BACKEND_URL="${DOCTOR_SENTINEL_FCB_BACKEND_URL:-}"
DOCTOR_SENTINEL_FCB_DEFAULT_TOPIC="${DOCTOR_SENTINEL_FCB_DEFAULT_TOPIC:-}"
DOCTOR_SENTINEL_FCB_TIMEOUT="${DOCTOR_SENTINEL_FCB_TIMEOUT:-10s}"
if [[ -n "$DOCTOR_SENTINEL_FCB_BACKEND_URL" ]]; then
  DOCTOR_SENTINEL_DEFAULT_RECEIVER="${DOCTOR_SENTINEL_DEFAULT_RECEIVER-fcb}"
  DOCTOR_SENTINEL_FCB_ENABLED="${DOCTOR_SENTINEL_FCB_ENABLED:-true}"
else
  DOCTOR_SENTINEL_DEFAULT_RECEIVER="${DOCTOR_SENTINEL_DEFAULT_RECEIVER-}"
  DOCTOR_SENTINEL_FCB_ENABLED="${DOCTOR_SENTINEL_FCB_ENABLED:-false}"
fi
export DOCTOR_SENTINEL_DELIVERY_ENABLED DOCTOR_SENTINEL_DEFAULT_RECEIVER \
  DOCTOR_SENTINEL_FCB_ENABLED DOCTOR_SENTINEL_FCB_BACKEND_URL \
  DOCTOR_SENTINEL_FCB_DEFAULT_TOPIC DOCTOR_SENTINEL_FCB_TIMEOUT

STRATA_PREFETCH_MODE="${STRATA_PREFETCH_MODE:-off}"
STRATA_PREFETCH_LLM_MODE="${STRATA_PREFETCH_LLM_MODE:-local}"
if [[ -z "${STRATA_VALKEY_ENABLED:-}" ]]; then
  if [[ "$STRATA_PREFETCH_MODE" == "active" ]]; then
    STRATA_VALKEY_ENABLED="true"
  else
    STRATA_VALKEY_ENABLED="false"
  fi
fi
if [[ "$STRATA_PREFETCH_MODE" == "shadow" || "$STRATA_PREFETCH_MODE" == "active" ]]; then
  PREFETCH_ENABLED="true"
else
  PREFETCH_ENABLED="false"
fi
if [[ "$STRATA_VALKEY_ENABLED" == "true" ]]; then
  PREFETCH_CACHE_L2_URL="valkey://valkey.${STRATA_NAMESPACE}.svc.cluster.local:6379"
else
  PREFETCH_CACHE_L2_URL=""
fi
export STRATA_PREFETCH_MODE STRATA_PREFETCH_LLM_MODE STRATA_VALKEY_ENABLED \
  PREFETCH_ENABLED PREFETCH_CACHE_L2_URL

log()  { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die()  { printf 'error: %s\n' "$*" >&2; exit 1; }

require() {
  local tool="$1" hint="${2:-}"
  command -v "$tool" >/dev/null 2>&1 || die "$tool is required${hint:+ ($hint)}"
}

ensure_dir() { mkdir -p "$1"; }

load_env() {
  ensure_dir "$STRATA_STATE_DIR"
  if [[ -f "$STRATA_ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    set -a; source "$STRATA_ENV_FILE"; set +a
  fi
}

save_env() {
  ensure_dir "$STRATA_STATE_DIR"
  umask 077
  {
    printf 'MONOFS_TOKEN=%s\n' "$MONOFS_TOKEN"
    printf 'MONOFS_ENCRYPTION_KEY=%s\n' "$MONOFS_ENCRYPTION_KEY"
    printf 'STRATA_TLS_PQC=%s\n' "${STRATA_TLS_PQC:-preferred}"
    printf 'STRATA_PQ_DIR=%s\n' "${STRATA_PQ_DIR:-$STRATA_STATE_DIR/pq}"
    printf 'MONOFS_PQ_REQUIRE_COMMIT_SIG=%s\n' "${MONOFS_PQ_REQUIRE_COMMIT_SIG:-false}"
    printf 'DOCTOR_INGEST_AUTH_TOKEN=%s\n' "$DOCTOR_INGEST_AUTH_TOKEN"
    printf 'DOCTOR_PRIVACY_HMAC_KEY=%s\n' "$DOCTOR_PRIVACY_HMAC_KEY"
    printf 'DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET=%s\n' "${DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET:-}"
    printf 'AGENT_API_TOKEN=%s\n' "$AGENT_API_TOKEN"
    printf 'AGENT_SESSION_SECRET=%s\n' "$AGENT_SESSION_SECRET"
    printf 'NIGHTWATCH_PROXY_TOKEN=%s\n' "$NIGHTWATCH_PROXY_TOKEN"
    printf 'VALKEY_PASSWORD=%s\n' "$VALKEY_PASSWORD"
    printf 'STRATA_NAMESPACE=%s\n' "$STRATA_NAMESPACE"
    printf 'STRATA_KIND_CLUSTER=%s\n' "$STRATA_KIND_CLUSTER"
    printf 'STRATA_IMAGE_PREFIX=%s\n' "$STRATA_IMAGE_PREFIX"
    printf 'STRATA_IMAGE_TAG=%s\n' "$STRATA_IMAGE_TAG"
    printf 'STRATA_APP_IMAGE=%s\n' "$STRATA_APP_IMAGE"
  } >"$STRATA_ENV_FILE"
}

ensure_secrets() {
  load_env
  [[ -n "${MONOFS_TOKEN:-}" ]] || MONOFS_TOKEN="$(openssl rand -hex 32)"
  [[ -n "${MONOFS_ENCRYPTION_KEY:-}" ]] || MONOFS_ENCRYPTION_KEY="$(openssl rand -hex 32)"
  [[ -n "${DOCTOR_INGEST_AUTH_TOKEN:-}" ]] || DOCTOR_INGEST_AUTH_TOKEN="$(openssl rand -hex 32)"
  [[ -n "${DOCTOR_PRIVACY_HMAC_KEY:-}" ]] || DOCTOR_PRIVACY_HMAC_KEY="$(openssl rand -hex 32)"
  [[ -n "${DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET:-}" ]] || DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET="$(openssl rand -hex 32)"
  [[ -n "${AGENT_API_TOKEN:-}" ]] || AGENT_API_TOKEN="$(openssl rand -hex 32)"
  [[ -n "${AGENT_SESSION_SECRET:-}" ]] || AGENT_SESSION_SECRET="$(openssl rand -hex 32)"
  [[ -n "${NIGHTWATCH_PROXY_TOKEN:-}" ]] || NIGHTWATCH_PROXY_TOKEN="$(openssl rand -hex 32)"
  [[ -n "${VALKEY_PASSWORD:-}" ]] || VALKEY_PASSWORD="$(openssl rand -hex 24)"
  [[ -n "${STRATA_TLS_PQC:-}" ]] || STRATA_TLS_PQC="preferred"
  [[ -n "${MONOFS_PQ_REQUIRE_COMMIT_SIG:-}" ]] || MONOFS_PQ_REQUIRE_COMMIT_SIG="false"
  STRATA_PQ_DIR="${STRATA_PQ_DIR:-$STRATA_STATE_DIR/pq}"
  save_env
  export MONOFS_TOKEN MONOFS_ENCRYPTION_KEY DOCTOR_INGEST_AUTH_TOKEN DOCTOR_PRIVACY_HMAC_KEY \
    DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET \
    AGENT_API_TOKEN AGENT_SESSION_SECRET NIGHTWATCH_PROXY_TOKEN VALKEY_PASSWORD \
    STRATA_TLS_PQC MONOFS_PQ_REQUIRE_COMMIT_SIG STRATA_PQ_DIR
  ensure_pq_secrets
}

# pq_helper runs the monofs-pqkey CLI from the host, the Go checkout, or the
# monofs-router image (which bundles the binary). It never echoes secrets.
pq_helper() {
  if command -v monofs-pqkey >/dev/null 2>&1; then
    monofs-pqkey "$@"
    return
  fi
  if command -v go >/dev/null 2>&1 && [[ -d "$STRATA_ROOT/../monofs/cmd/monofs-pqkey" ]]; then
    (cd "$STRATA_ROOT/../monofs" && go run ./cmd/monofs-pqkey "$@")
    return
  fi
  if command -v docker >/dev/null 2>&1; then
    local image="$STRATA_IMAGE_PREFIX/monofs-router:$STRATA_IMAGE_TAG"
    if docker image inspect "$image" >/dev/null 2>&1; then
      docker run --rm -v "$STRATA_PQ_DIR:/pq" "$image" monofs-pqkey "$@"
      return
    fi
  fi
  return 1
}

# ensure_pq_secrets generates the ML-KEM/ML-DSA bundle used by the bootstrap
# manifests. Existing keys are reused so a restart cannot orphan wrapped data.
ensure_pq_secrets() {
  if [[ "${STRATA_PQ_DISABLE:-false}" == "true" ]]; then
    warn "STRATA_PQ_DISABLE=true: at-rest keys stay plaintext (not post-quantum)"
    return 0
  fi
  mkdir -p "$STRATA_PQ_DIR"
  chmod 700 "$STRATA_PQ_DIR" 2>/dev/null || true
  local kem="$STRATA_PQ_DIR/at-rest.kem.json"
  local pub="$STRATA_PQ_DIR/at-rest.kem.pub.json"
  local wrapped="$STRATA_PQ_DIR/at-rest.dek.wrapped"
  local wrapped_b64="$STRATA_PQ_DIR/at-rest.dek.wrapped.b64"
  local signing="$STRATA_PQ_DIR/client-signing.json"
  local client_pub="$STRATA_PQ_DIR/client.pub.json"
  local verifier="$STRATA_PQ_DIR/verifier.json"

  if [[ ! -s "$kem" || ! -s "$pub" ]]; then
    pq_helper gen-kem -id strata-at-rest -out "$kem" -pub-out "$pub" >/dev/null || {
      die "could not generate post-quantum KEM keys; install Go/monofs-pqkey, or set STRATA_PQ_DISABLE=true to opt out"
    }
    chmod 600 "$kem"
  fi
  if [[ ! -s "$wrapped" ]]; then
    pq_helper wrap-dek -pub "$pub" -dek-hex "$MONOFS_ENCRYPTION_KEY" -out "$wrapped" >/dev/null || {
      die "could not wrap the at-rest DEK with ML-KEM; install Go/monofs-pqkey, or set STRATA_PQ_DISABLE=true to opt out"
    }
    chmod 600 "$wrapped"
  fi
  if [[ ! -s "$wrapped_b64" ]]; then
    base64 -w0 "$wrapped" >"$wrapped_b64"
    chmod 600 "$wrapped_b64"
  fi
  if [[ ! -s "$signing" || ! -s "$client_pub" ]]; then
    pq_helper gen-signing -id strata-client -out "$signing" -pub-out "$client_pub" >/dev/null || {
      die "could not generate post-quantum signing keys; install Go/monofs-pqkey, or set STRATA_PQ_DISABLE=true to opt out"
    }
    chmod 600 "$signing"
  fi
  if [[ ! -s "$verifier" ]]; then
    pq_helper verifier -out "$verifier" "$client_pub" >/dev/null || {
      die "could not build the post-quantum verifier set; install Go/monofs-pqkey, or set STRATA_PQ_DISABLE=true to opt out"
    }
    chmod 644 "$verifier"
  fi
}

ensure_siblings() {
  local missing=0
  for repo in monofs guardian doctor kvs prefetcher sse; do
    if [[ ! -d "$STRATA_ROOT/../$repo" ]]; then
      warn "missing sibling checkout: $STRATA_ROOT/../$repo"
      missing=1
    fi
  done
  if (( missing )); then
    log "cloning the public repositories into $(dirname "$STRATA_ROOT")"
    "$STRATA_ROOT/scripts/clone.sh" "$(dirname "$STRATA_ROOT")"
  fi
}

require_siblings() {
  for repo in monofs guardian doctor kvs prefetcher sse; do
    [[ -d "$STRATA_ROOT/../$repo" ]] || die "missing $repo checkout next to $STRATA_ROOT (run scripts/clone.sh)"
  done
}

sed_replacement() {
  printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'
}

render_template() {
  local source="$1" dest="$2"
  sed \
    -e "s|__IMAGE_PREFIX__|$(sed_replacement "$STRATA_IMAGE_PREFIX")|g" \
    -e "s|__IMAGE_TAG__|$(sed_replacement "$STRATA_IMAGE_TAG")|g" \
    -e "s|__APP_IMAGE__|$(sed_replacement "$STRATA_APP_IMAGE")|g" \
    -e "s|__NAMESPACE__|$(sed_replacement "$STRATA_NAMESPACE")|g" \
    -e "s|__HOST_GATEWAY__|$(sed_replacement "${STRATA_HOST_GATEWAY:-127.0.0.1}")|g" \
    -e "s|__LLM_BASE_URL__|$(sed_replacement "${STRATA_LLM_BASE_URL:-http://127.0.0.1:11434}")|g" \
    -e "s|__LLM_MODEL__|$(sed_replacement "${STRATA_LLM_MODEL:-gemma4:e4b}")|g" \
    -e "s|__STRATA_TLS_PQC__|$(sed_replacement "${STRATA_TLS_PQC:-preferred}")|g" \
    -e "s|__MONOFS_PQ_REQUIRE_COMMIT_SIG__|$(sed_replacement "${MONOFS_PQ_REQUIRE_COMMIT_SIG:-false}")|g" \
    -e "s|__DOCTOR_SENTINEL_DEFAULT_RECEIVER__|$(sed_replacement "$DOCTOR_SENTINEL_DEFAULT_RECEIVER")|g" \
    -e "s|__DOCTOR_SENTINEL_DELIVERY_ENABLED__|$(sed_replacement "$DOCTOR_SENTINEL_DELIVERY_ENABLED")|g" \
    -e "s|__DOCTOR_SENTINEL_FCB_ENABLED__|$(sed_replacement "$DOCTOR_SENTINEL_FCB_ENABLED")|g" \
    -e "s|__DOCTOR_SENTINEL_FCB_BACKEND_URL__|$(sed_replacement "$DOCTOR_SENTINEL_FCB_BACKEND_URL")|g" \
    -e "s|__DOCTOR_SENTINEL_FCB_DEFAULT_TOPIC__|$(sed_replacement "$DOCTOR_SENTINEL_FCB_DEFAULT_TOPIC")|g" \
    -e "s|__DOCTOR_SENTINEL_FCB_TIMEOUT__|$(sed_replacement "$DOCTOR_SENTINEL_FCB_TIMEOUT")|g" \
    -e "s|__PREFETCH_ENABLED__|$(sed_replacement "$PREFETCH_ENABLED")|g" \
    -e "s|__PREFETCH_MODE__|$(sed_replacement "$STRATA_PREFETCH_MODE")|g" \
    -e "s|__PREFETCH_LLM_MODE__|$(sed_replacement "$STRATA_PREFETCH_LLM_MODE")|g" \
    -e "s|__PREFETCH_CACHE_L2_URL__|$(sed_replacement "$PREFETCH_CACHE_L2_URL")|g" \
    -e "s|__LB_DRAIN_STORE__|$(sed_replacement "$LB_DRAIN_STORE")|g" \
    -e "s|__LB_KVS_ADDR__|$(sed_replacement "$LB_KVS_ADDR")|g" \
    -e "s|__LB_KVS_TOKEN__|$(sed_replacement "${LB_KVS_TOKEN:-${MONOFS_TOKEN:-}}")|g" \
    -e "s|__LB_DRAIN_PREFIX__|$(sed_replacement "$LB_DRAIN_PREFIX")|g" \
    -e "s|__LB_DRAIN_TTL__|$(sed_replacement "$LB_DRAIN_TTL")|g" \
    -e "s|__LB_AUTH_REQUIRE__|$(sed_replacement "$LB_AUTH_REQUIRE")|g" \
    -e "s|__LB_OIDC_ISSUER__|$(sed_replacement "$LB_OIDC_ISSUER")|g" \
    -e "s|__LB_OIDC_AUDIENCE__|$(sed_replacement "$LB_OIDC_AUDIENCE")|g" \
    -e "s|__LB_OIDC_CLIENT_ID__|$(sed_replacement "$LB_OIDC_CLIENT_ID")|g" \
    -e "s|__LB_OIDC_CLIENT_SECRET__|$(sed_replacement "$LB_OIDC_CLIENT_SECRET")|g" \
    -e "s|__LB_OIDC_REDIRECT_URL__|$(sed_replacement "$LB_OIDC_REDIRECT_URL")|g" \
    -e "s|__LB_OIDC_AUTH_URL__|$(sed_replacement "$LB_OIDC_AUTH_URL")|g" \
    -e "s|__LB_OIDC_TOKEN_URL__|$(sed_replacement "$LB_OIDC_TOKEN_URL")|g" \
    -e "s|__LB_OIDC_END_SESSION_URL__|$(sed_replacement "$LB_OIDC_END_SESSION_URL")|g" \
    -e "s|__LB_CONTROL_GROUPS__|$(sed_replacement "$LB_CONTROL_GROUPS")|g" \
    "$source" >"$dest"
}

render_tree() {
  local source_dir="$1" dest_dir="$2"
  rm -rf "$dest_dir"
  mkdir -p "$dest_dir"
  while IFS= read -r -d '' file; do
    local rel="${file#"$source_dir"/}"
    local dest="$dest_dir/$rel"
    mkdir -p "$(dirname "$dest")"
    render_template "$file" "$dest"
  done < <(find "$source_dir" -type f -print0)
}

apply_secrets() {
  kubectl -n "$STRATA_NAMESPACE" create secret generic strata-secrets \
    --from-literal="MONOFS_TOKEN=$MONOFS_TOKEN" \
    --from-literal="MONOFS_ENCRYPTION_KEY=$MONOFS_ENCRYPTION_KEY" \
    --from-literal="DOCTOR_INGEST_AUTH_TOKEN=$DOCTOR_INGEST_AUTH_TOKEN" \
    --from-literal="DOCTOR_PRIVACY_HMAC_KEY=$DOCTOR_PRIVACY_HMAC_KEY" \
    --from-literal="DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET=${DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET:-}" \
    --from-literal="AGENT_API_TOKEN=$AGENT_API_TOKEN" \
    --from-literal="AGENT_SESSION_SECRET=$AGENT_SESSION_SECRET" \
    --from-literal="NIGHTWATCH_PROXY_TOKEN=$NIGHTWATCH_PROXY_TOKEN" \
    --from-literal="VALKEY_PASSWORD=$VALKEY_PASSWORD" \
    --from-literal="LB_OIDC_CLIENT_SECRET=${LB_OIDC_CLIENT_SECRET:-}" \
    --dry-run=client -o yaml | kubectl apply -f -

  if [[ -s "${STRATA_PQ_DIR:-}/at-rest.kem.json" ]]; then
    kubectl -n "$STRATA_NAMESPACE" create secret generic strata-pq \
      --from-file="at-rest.kem.json=$STRATA_PQ_DIR/at-rest.kem.json" \
      --from-file="at-rest.dek.wrapped.b64=$STRATA_PQ_DIR/at-rest.dek.wrapped.b64" \
      --from-file="verifier.json=$STRATA_PQ_DIR/verifier.json" \
      --from-file="client-signing.json=$STRATA_PQ_DIR/client-signing.json" \
      --dry-run=client -o yaml | kubectl apply -f -
  fi
}

apply_manifests() {
  local source="$1"
  shift || true
  local rendered="$STRATA_STATE_DIR/rendered-k8s"
  if [[ -d "$source" ]]; then
    render_tree "$source" "$rendered"
    kubectl apply -f "$rendered" "$@"
    return
  fi
  ensure_dir "$rendered"
  local dest="$rendered/$(basename "$source")"
  render_template "$source" "$dest"
  kubectl apply -f "$dest" "$@"
}

wait_rollout() {
  local name="$1" timeout="${2:-300s}"
  kubectl -n "$STRATA_NAMESPACE" rollout status "deployment/$name" --timeout="$timeout"
}

start_port_forward() {
  local name="$1" target="$2" local_port="$3" remote_port="$4"
  local pid_dir="$STRATA_STATE_DIR/pids"
  ensure_dir "$pid_dir"
  local pid_file="$pid_dir/$name.pid"
  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    if (exec 3<>"/dev/tcp/127.0.0.1/$local_port") 2>/dev/null; then
      exec 3>&- 3<&-
      log "port-forward $name already running (pid $(cat "$pid_file"))"
      return 0
    fi
    kill "$(cat "$pid_file")" 2>/dev/null || true
    rm -f "$pid_file"
  fi
  local log_file="$STRATA_STATE_DIR/logs/$name.log"
  ensure_dir "$(dirname "$log_file")"
  setsid kubectl -n "$STRATA_NAMESPACE" port-forward "$target" "$local_port:$remote_port" \
    >"$log_file" 2>&1 </dev/null &
  echo $! >"$pid_file"
  for _ in $(seq 1 60); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$local_port") 2>/dev/null; then
      exec 3>&- 3<&-
      log "port-forward $name ready on 127.0.0.1:$local_port"
      return 0
    fi
    sleep 0.5
  done
  warn "port-forward $name did not become ready; see $log_file"
  return 1
}

start_app_port_forward() {
  local name="onboarding-app" local_port="18088"
  local pid_dir="$STRATA_STATE_DIR/pids"
  ensure_dir "$pid_dir"
  local pid_file="$pid_dir/$name.pid"
  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    if (exec 3<>"/dev/tcp/127.0.0.1/$local_port") 2>/dev/null; then
      exec 3>&- 3<&-
      return 0
    fi
    kill "$(cat "$pid_file")" 2>/dev/null || true
    rm -f "$pid_file"
  fi
  local service
  service="$(kubectl -n "$STRATA_APP_PARTITION" get svc -l guardian.asset=app -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "$service" ]] || return 1
  local log_file="$STRATA_STATE_DIR/logs/$name.log"
  ensure_dir "$(dirname "$log_file")"
  setsid kubectl -n "$STRATA_APP_PARTITION" port-forward "svc/$service" "$local_port:8080" \
    >"$log_file" 2>&1 </dev/null &
  echo $! >"$pid_file"
  for _ in $(seq 1 60); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$local_port") 2>/dev/null; then
      exec 3>&- 3<&-
      log "onboarding app ready on http://127.0.0.1:$local_port"
      return 0
    fi
    sleep 0.5
  done
  return 1
}

stop_port_forwards() {
  local pid_dir="$STRATA_STATE_DIR/pids"
  [[ -d "$pid_dir" ]] || return 0
  for pid_file in "$pid_dir"/*.pid; do
    [[ -f "$pid_file" ]] || continue
    local pid
    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
    rm -f "$pid_file"
  done
}

build_guardianctl() {
  local bin="$STRATA_STATE_DIR/bin"
  ensure_dir "$bin"
  log "building guardianctl" >&2
  (cd "$STRATA_ROOT/../guardian" && go build -o "$bin/guardianctl" ./cmd/guardianctl)
  printf '%s\n' "$bin/guardianctl"
}

build_monofs_admin() {
  local bin="$STRATA_STATE_DIR/bin"
  ensure_dir "$bin"
  log "building monofs-admin" >&2
  (cd "$STRATA_ROOT/../monofs" && go build -o "$bin/monofs-admin" ./cmd/monofs-admin)
  printf '%s\n' "$bin/monofs-admin"
}

ingest_public_repo() {
  local admin="$1" url="$2" router="${3:-${MONOFS_DIRECT_ROUTER:-127.0.0.1:19090}}"
  log "ingesting $url into MonoFS"
  "$admin" ingest \
    --router "$router" \
    --source "$url" \
    --ingestion-type git \
    --fetch-type blob \
    --replicate-data=true \
    --token "${MONOFS_TOKEN:-}"
}

# Ingest the public platform repositories into MonoFS, register them with
# Guardian, and import their guardian/partitions/<name> bundles. The partitions
# observe the bootstrap-started workloads, so importing them does not create a
# second copy of MonoFS, Guardian, or Doctor.
register_platform_repositories() {
  local guardianctl="$1" router="$2"
  local repo registered admin
  if [[ -z "$router" ]]; then
    warn "no MonoFS router address; skipping platform repo ingestion/registration"
    return 0
  fi
  if [[ "$STRATA_NAMESPACE" != "strata" ]]; then
    warn "platform partitions target the default 'strata' namespace; custom STRATA_NAMESPACE requires editing the guardian/partitions manifests in monofs, guardian, and doctor"
  fi
  admin="$(build_monofs_admin)"

  for repo in monofs guardian doctor; do
    if ! ingest_public_repo "$admin" "https://github.com/radryc/$repo" "$router"; then
      warn "could not ingest https://github.com/radryc/$repo into MonoFS; platform partition will use the local checkout fallback"
    fi
    registered=false
    for _ in $(seq 1 30); do
      if "$guardianctl" --monofs-router "$router" --monofs-token "$MONOFS_TOKEN" \
        repo add \
        --name "$repo" \
        --pusher k8s-main \
        --partition "$repo" \
        --source "https://github.com/radryc/$repo" \
        --source-type git \
        --description "Strata platform: $repo" >/dev/null 2>&1; then
        registered=true
        break
      fi
      sleep 2
    done
    if ! $registered; then
      warn "could not register platform repo $repo (is the k8s-main pusher registered?)"
    fi
  done

  for repo in monofs guardian doctor; do
    if ! "$guardianctl" --monofs-router "$router" --monofs-token "$MONOFS_TOKEN" \
      repo import --name "$repo"; then
      warn "MonoFS import for $repo failed; trying the local checkout"
      "$guardianctl" --monofs-router "$router" --monofs-token "$MONOFS_TOKEN" \
        repo import --name "$repo" --source "$STRATA_ROOT/../$repo" ||
        warn "local repo import for $repo failed (no guardian/partitions/$repo?)"
    fi
  done
}

push_partition() {
  local guardianctl="$1" dir="$2"
  log "pushing partition bundle from $dir"
  if [[ "${STRATA_MONOFS_DIRECT:-false}" == "true" && -n "${MONOFS_TOKEN:-}" ]]; then
    "$guardianctl" --monofs-router "${MONOFS_DIRECT_ROUTER:-127.0.0.1:19090}" \
      --monofs-token "$MONOFS_TOKEN" partition push --dir "$dir"
    return
  fi
  local url="${GUARDIAN_URL:-http://127.0.0.1:18090}"
  "$guardianctl" --guardian-url "$url" partition push --dir "$dir"
}

print_ready() {
  if [[ "${STRATA_AUTH_MODE:-direct}" == "authentik" ]]; then
    cat <<EOF

Strata is running.

  Authentik   : http://127.0.0.1:29020  (akadmin / password)
  Guardian UI : http://127.0.0.1:28090
  Doctor UI   : http://127.0.0.1:28080
  MonoFS UI   : http://127.0.0.1:28081
  Agent       : http://localhost:3000
  Sample app  : http://127.0.0.1:18088
  App via LB  : http://127.0.0.1:28088
  LB registry : http://127.0.0.1:18081

  Guardian CLI: http://127.0.0.1:18090
EOF
  else
    cat <<EOF

Strata is running.

  Guardian UI : http://127.0.0.1:18090
  Doctor UI   : http://127.0.0.1:18080
  MonoFS UI   : http://127.0.0.1:18081
  Agent       : http://localhost:3000
  Sample app  : http://127.0.0.1:18088
  App via LB  : http://127.0.0.1:28088
  LB registry : http://127.0.0.1:18081
EOF
  fi
  cat <<EOF

  Kubernetes  : kubectl -n $STRATA_NAMESPACE get pods
  Logs        : kubectl -n $STRATA_NAMESPACE logs deploy/guardiand -f
  State       : $STRATA_STATE_DIR

  Teardown    : ./scripts/dev-kind-down.sh
EOF
}
