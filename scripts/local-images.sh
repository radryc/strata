#!/usr/bin/env bash
# Build the Strata images from the sibling checkouts and load them into the
# local kind/k3d cluster. Used by `strata up --local`.
#
# Layout: this script lives in <workspace>/strata/scripts; the sibling repos
# (monofs, guardian, doctor, lb, agent, kestrel, k8s-top, sse, kvs, prefetcher,
# sqlagregator, cfg) live in <workspace>.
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
for d in monofs guardian doctor lb agent kestrel k8s-top sse kvs prefetcher cfg sqlagregator; do need "$d"; done

build() {
  echo "==> building $1"
  shift
  docker build "$@"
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

build "guardiand" --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
  -t "$REGISTRY/guardiand:$TAG" "$WORKSPACE/guardian"
build "guardian-pusher-k8s" -f "$WORKSPACE/guardian/Dockerfile.pusher-k8s" \
  --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
  -t "$REGISTRY/guardian-pusher-k8s:$TAG" "$WORKSPACE/guardian"
for t in chaos runbook; do
  build "guardian-$t" --target "$t" \
    --build-context "monofs=$WORKSPACE/monofs" --build-context "kvs=$WORKSPACE/kvs" \
    -t "$REGISTRY/guardian-$t:$TAG" "$WORKSPACE/guardian"
done

for svc in doctor-ingest doctor-query doctor-rules doctor-sentinel doctor-oncall doctor-status doctor-cost; do
  build "$svc" --build-context "monofs=$WORKSPACE/monofs" --build-context "prefetcher=$WORKSPACE/prefetcher" \
    --build-arg "DOCTOR_SERVICE=$svc" -t "$REGISTRY/$svc:$TAG" "$WORKSPACE/doctor"
done

build "lb-edge" --build-context "kvs=$WORKSPACE/kvs" --build-context "monofs=$WORKSPACE/monofs" \
  -t "$REGISTRY/lb-edge:$TAG" "$WORKSPACE/lb"
build "kestrel" -t "$REGISTRY/kestrel:$TAG" "$WORKSPACE/kestrel"
build "k8s-top" -t "$REGISTRY/k8s-top:$TAG" "$WORKSPACE/k8s-top"

build "lagent-frontend" -t "$REGISTRY/lagent-frontend:$TAG" "$WORKSPACE/agent/frontend"
build "lagent-backend" --build-context "prefetcher=$WORKSPACE/prefetcher" \
  --build-arg "MONOFS_CLIENT_IMAGE=$REGISTRY/monofs-client:$TAG" \
  -t "$REGISTRY/lagent-backend:$TAG" "$WORKSPACE/agent/backend"

# The bootstrap image ships guardianctl + the Core SRE and platform partition bundles. The repo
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
  lb-edge kestrel k8s-top lagent-frontend lagent-backend strata-bootstrap
)

case "$CLUSTER" in
  kind)
    for img in "${IMAGES[@]}"; do
      kind load docker-image "$REGISTRY/$img:$TAG" --name "$CLUSTER_NAME"
    done
    ;;
  k3d)
    args=()
    for img in "${IMAGES[@]}"; do args+=("$REGISTRY/$img:$TAG"); done
    k3d image import -c "$CLUSTER_NAME" "${args[@]}"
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
