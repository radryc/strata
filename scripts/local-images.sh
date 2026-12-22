#!/usr/bin/env bash
# Build the Strata images from the sibling checkouts and load them into the
# local kind/k3d cluster. Used by `strata up --local`.
#
# Layout: this script lives in <workspace>/strata/scripts; the sibling repos
# (monofs, guardian, doctor, lb, agent, kestrel, k8s-top, sse, kvs, prefetcher,
# sqlagregator, cfg, atlas) live in <workspace>.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE="$(dirname "$ROOT")"
REGISTRY="${STRATA_IMAGE_REGISTRY:-ghcr.io/radryc/strata}"
TAG="${STRATA_IMAGE_TAG:-dev}"
CLUSTER="${STRATA_CLUSTER:-kind}"
CLUSTER_NAME="${STRATA_CLUSTER_NAME:-strata-dev}"
KVS_REF="${KVS_REF:-a33057cf2ba3c1055eda8fe44a9b5d771c7e857f}"

export DOCKER_BUILDKIT=1

need() { [ -e "$WORKSPACE/$1" ] || { echo "missing sibling checkout: $WORKSPACE/$1" >&2; exit 1; }; }
for d in monofs guardian doctor lb agent kestrel k8s-top sse kvs prefetcher cfg sqlagregator atlas; do need "$d"; done

build() {
  local name="$1"
  shift
  local image="$REGISTRY/$name:$TAG"
  if [ "${STRATA_SKIP_BUILD:-0}" = "1" ]; then
    if docker image inspect "$image" >/dev/null 2>&1; then
      echo "==> using existing $image (skip build)"
      return 0
    fi
    echo "missing local image: $image" >&2
    echo "build it first or drop --skip-build" >&2
    exit 1
  fi
  echo "==> building $name"
  docker build "$@"
}

stage_exists() {
  local dockerfile="$1" stage="$2"
  [ -f "$dockerfile" ] && grep -Eq "^FROM[[:space:]].*[[:space:]]AS[[:space:]]${stage}[[:space:]]*$" "$dockerfile"
}

for t in server router fetcher client; do
  build "monofs-$t" --target "$t" --build-arg "KVS_REF=$KVS_REF" \
    --build-context "sse=$WORKSPACE/sse" -t "$REGISTRY/monofs-$t:$TAG" "$WORKSPACE/monofs"
done
build "monofs-search" -f "$WORKSPACE/monofs/Dockerfile.search" --build-arg "KVS_REF=$KVS_REF" \
  --build-context "sse=$WORKSPACE/sse" -t "$REGISTRY/monofs-search:$TAG" "$WORKSPACE/monofs"
build "monofs-logquery" -f "$WORKSPACE/monofs/Dockerfile.logquery" --build-arg "KVS_REF=$KVS_REF" \
  --build-context "sse=$WORKSPACE/sse" -t "$REGISTRY/monofs-logquery:$TAG" "$WORKSPACE/monofs"
build "monofs-backup" --target backup --build-arg "KVS_REF=$KVS_REF" \
  --build-context "sse=$WORKSPACE/sse" -t "$REGISTRY/monofs-backup:$TAG" "$WORKSPACE/monofs"

GUARDIAN_DOCKERFILE="$WORKSPACE/guardian/Dockerfile"
if stage_exists "$GUARDIAN_DOCKERFILE" guardiand; then
  build "guardiand" --target guardiand \
    --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
    -t "$REGISTRY/guardiand:$TAG" "$WORKSPACE/guardian"
else
  # Older guardian Dockerfiles put the guardiand stage last; build the default.
  build "guardiand" \
    --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
    -t "$REGISTRY/guardiand:$TAG" "$WORKSPACE/guardian"
fi
build "guardian-pusher-k8s" -f "$WORKSPACE/guardian/Dockerfile.pusher-k8s" \
  --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
  -t "$REGISTRY/guardian-pusher-k8s:$TAG" "$WORKSPACE/guardian"
for t in chaos runbook; do
  if stage_exists "$GUARDIAN_DOCKERFILE" "$t"; then
    build "guardian-$t" --target "$t" \
      --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
      -t "$REGISTRY/guardian-$t:$TAG" "$WORKSPACE/guardian"
  elif docker image inspect "$REGISTRY/guardian-$t:$TAG" >/dev/null 2>&1; then
    echo "==> guardian Dockerfile has no '$t' stage; using existing $REGISTRY/guardian-$t:$TAG" >&2
  else
    echo "warning: guardian Dockerfile has no '$t' stage and $REGISTRY/guardian-$t:$TAG is missing; skipping" >&2
  fi
done

for svc in doctor-ingest doctor-query doctor-rules doctor-sentinel doctor-oncall doctor-status doctor-cost; do
  build "$svc" --build-context "monofs=$WORKSPACE/monofs" --build-context "prefetcher=$WORKSPACE/prefetcher" \
    --build-arg "DOCTOR_SERVICE=$svc" -t "$REGISTRY/$svc:$TAG" "$WORKSPACE/doctor"
done

# Atlas builds against the local monofs proto package (for the live
# GuardianPath store) and monofs' sibling module replacements.
for t in atlasd atlas-agent atlas-gateway; do
  build "$t" --target "$t" --build-arg "TARGET=$t" \
    --build-context "monofs=$WORKSPACE/monofs" \
    --build-context "kvs=$WORKSPACE/kvs" \
    --build-context "cfg=$WORKSPACE/cfg" \
    --build-context "sse=$WORKSPACE/sse" \
    --build-context "sqlagregator=$WORKSPACE/sqlagregator" \
    -t "$REGISTRY/$t:$TAG" "$WORKSPACE/atlas"
done

build "lb-edge" --build-context "kvs=$WORKSPACE/kvs" --build-context "monofs=$WORKSPACE/monofs" \
  -t "$REGISTRY/lb-edge:$TAG" "$WORKSPACE/lb"
# FCB (fcm-bridge) lives in the internal notfify companion checkout. Build it
# when present; otherwise the loader skips it with a warning.
if [ -d "$WORKSPACE/notfify/fcm-bridge" ]; then
  build "fcm-bridge" -t "$REGISTRY/fcm-bridge:$TAG" "$WORKSPACE/notfify/fcm-bridge"
elif [ "${STRATA_SKIP_BUILD:-0}" = "1" ] && docker image inspect "$REGISTRY/fcm-bridge:$TAG" >/dev/null 2>&1; then
  echo "==> using existing $REGISTRY/fcm-bridge:$TAG (skip build)"
else
  echo "warning: missing sibling checkout: $WORKSPACE/notfify/fcm-bridge; skipping fcm-bridge image" >&2
fi
if [ -d "$WORKSPACE/fencepost" ]; then
  build "fencepost-control" -f "$WORKSPACE/fencepost/deploy/docker/control.Dockerfile" \
    -t "$REGISTRY/fencepost-control:$TAG" "$WORKSPACE/fencepost"
  build "fencepost-connector" -f "$WORKSPACE/fencepost/deploy/docker/connector.Dockerfile" \
    -t "$REGISTRY/fencepost-connector:$TAG" "$WORKSPACE/fencepost"
  build "fencepost-console" -f "$WORKSPACE/fencepost/deploy/docker/console.Dockerfile" \
    -t "$REGISTRY/fencepost-console:$TAG" "$WORKSPACE/fencepost"
elif [ "${STRATA_SKIP_BUILD:-0}" = "1" ]; then
  echo "warning: no sibling fencepost checkout; fencepost images will not be built/loaded" >&2
else
  echo "warning: no sibling fencepost checkout at $WORKSPACE/fencepost; skipping fencepost images" >&2
fi
build "kestrel" -t "$REGISTRY/kestrel:$TAG" "$WORKSPACE/kestrel"
build "k8s-top" -t "$REGISTRY/k8s-top:$TAG" "$WORKSPACE/k8s-top"
build "s3-emulator" -f "$ROOT/deploy/s3-emulator/Dockerfile" \
  -t "$REGISTRY/s3-emulator:$TAG" "$ROOT"

build "lagent-frontend" -t "$REGISTRY/lagent-frontend:$TAG" "$WORKSPACE/agent/frontend"
build "lagent-backend" --build-context "prefetcher=$WORKSPACE/prefetcher" \
  --build-arg "MONOFS_CLIENT_IMAGE=$REGISTRY/monofs-client:$TAG" \
  -t "$REGISTRY/lagent-backend:$TAG" "$WORKSPACE/agent/backend"
build "lagent-sandbox" -t "$REGISTRY/lagent-sandbox:$TAG" "$WORKSPACE/agent/sandbox"
build "lagent-monofs-mounter" \
  --build-arg "MONOFS_CLIENT_IMAGE=$REGISTRY/monofs-client:$TAG" \
  -f "$WORKSPACE/agent/sandbox/Dockerfile.mounter" \
  -t "$REGISTRY/lagent-monofs-mounter:$TAG" "$WORKSPACE/agent/sandbox"

# The bootstrap image ships guardianctl + the legacy-observability and platform partition bundles. The repo
# Dockerfile expects the public checkout at the build-context root; adapt the
# COPY paths for the workspace layout.
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
sed 's|COPY deploy/|COPY strata/deploy/|g' "$ROOT/deploy/bootstrap/Dockerfile" > "$TMP/Dockerfile"
build "strata-bootstrap" -f "$TMP/Dockerfile" -t "$REGISTRY/strata-bootstrap:$TAG" "$WORKSPACE"

IMAGES=(
  monofs-server monofs-router monofs-fetcher monofs-search monofs-logquery monofs-client monofs-backup
  guardiand guardian-pusher-k8s guardian-chaos guardian-runbook
  doctor-ingest doctor-query doctor-rules doctor-sentinel doctor-oncall doctor-status doctor-cost
  lb-edge fcm-bridge kestrel k8s-top s3-emulator lagent-frontend lagent-backend lagent-sandbox lagent-monofs-mounter strata-bootstrap
  atlasd atlas-agent atlas-gateway fencepost-control fencepost-connector fencepost-console
)

LOAD_IMAGES=()
for img in "${IMAGES[@]}"; do
  if docker image inspect "$REGISTRY/$img:$TAG" >/dev/null 2>&1; then
    LOAD_IMAGES+=("$img")
  else
    echo "warning: image not present, skipping load: $REGISTRY/$img:$TAG" >&2
  fi
done

# External upstream image used by the chart's central OTel collector. It is
# not prefixed with $REGISTRY, so load it separately when it exists locally.
OTEL_COLLECTOR_IMAGE="${OTEL_COLLECTOR_IMAGE:-otel/opentelemetry-collector-contrib:0.121.0}"

load_external_image() {
  local image="$1"
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "warning: $image not present locally; the cluster will pull it or use an existing copy" >&2
    return 0
  fi
  case "$CLUSTER" in
    kind)
      # The multi-arch upstream manifest can make `kind load` fail with a
      # missing digest; save/import the single-platform image directly.
      local tar
      tar="$(mktemp --suffix=.tar)"
      docker save "$image" -o "$tar"
      for node in $(kind get nodes --name "$CLUSTER_NAME"); do
        docker exec -i "$node" ctr --namespace=k8s.io images import - < "$tar" >/dev/null
      done
      rm -f "$tar"
      ;;
    k3d)
      k3d image import -c "$CLUSTER_NAME" "$image"
      ;;
  esac
}

case "$CLUSTER" in
  kind)
    for img in "${LOAD_IMAGES[@]}"; do
      kind load docker-image "$REGISTRY/$img:$TAG" --name "$CLUSTER_NAME"
    done
    load_external_image "$OTEL_COLLECTOR_IMAGE"
    ;;
  k3d)
    if [ ${#LOAD_IMAGES[@]} -eq 0 ]; then
      echo "no images to import" >&2
      exit 1
    fi
    args=()
    for img in "${LOAD_IMAGES[@]}"; do args+=("$REGISTRY/$img:$TAG"); done
    k3d image import -c "$CLUSTER_NAME" "${args[@]}"
    load_external_image "$OTEL_COLLECTOR_IMAGE"
    ;;
  existing)
    echo "warning: STRATA_CLUSTER=existing; push the images to $REGISTRY instead of loading them" >&2
    ;;
  *)
    echo "unknown STRATA_CLUSTER: $CLUSTER" >&2
    exit 1
    ;;
esac

echo "==> local images ready ($REGISTRY, tag $TAG)"
