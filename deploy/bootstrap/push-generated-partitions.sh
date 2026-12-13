#!/usr/bin/env sh
# Push the chart-rendered, Guardian-owned workload partitions. The Helm chart
# mounts one ConfigMap per partition at $STRATA_GENERATED_DIR/<name> with flat
# keys (config.yaml, intent.yaml, payload.yaml); this script expands them into a
# normal partition bundle and pushes it.
set -eu

: "${GUARDIAN_MONOFS_ROUTER:?GUARDIAN_MONOFS_ROUTER is required}"
: "${GUARDIAN_MONOFS_TOKEN:?GUARDIAN_MONOFS_TOKEN is required}"

STRATA_NAMESPACE="${STRATA_NAMESPACE:-strata}"
STRATA_IMAGE_REGISTRY="${STRATA_IMAGE_REGISTRY:-ghcr.io/radryc/strata}"
STRATA_IMAGE_TAG="${STRATA_IMAGE_TAG:-latest}"
STRATA_SECRET_NAME="${STRATA_SECRET_NAME:-strata-secrets}"
STRATA_GENERATED_DIR="${STRATA_GENERATED_DIR:-/partitions/generated}"
STRATA_GENERATED_PARTITIONS="${STRATA_GENERATED_PARTITIONS:-}"

export GUARDIAN_MONOFS_ALLOW_PLAINTEXT="${GUARDIAN_MONOFS_ALLOW_PLAINTEXT:-true}"
export GUARDIAN_ALLOW_UNKEYED_ARCHIVE="${GUARDIAN_ALLOW_UNKEYED_ARCHIVE:-true}"

gctl() {
  guardianctl --monofs-router "$GUARDIAN_MONOFS_ROUTER" --monofs-token "$GUARDIAN_MONOFS_TOKEN" "$@"
}

[ -n "$STRATA_GENERATED_PARTITIONS" ] || exit 0

pushed=""
for part in $STRATA_GENERATED_PARTITIONS; do
  src="$STRATA_GENERATED_DIR/$part"
  if [ ! -f "$src/config.yaml" ] || [ ! -f "$src/intent.yaml" ] || [ ! -f "$src/payload.yaml" ]; then
    echo "==> skipping generated $part (bundle incomplete at $src)"
    continue
  fi

  work="$(mktemp -d)"
  mkdir -p "$work/intents" "$work/payloads"
  cp "$src/config.yaml" "$work/config.yaml"
  cp "$src/intent.yaml" "$work/intents/platform.yaml"
  cp "$src/payload.yaml" "$work/payloads/platform.yaml"

  find "$work" -type f -name '*.yaml' -exec sed -i \
    -e "s|__IMAGE_REGISTRY__|$STRATA_IMAGE_REGISTRY|g" \
    -e "s|__IMAGE_TAG__|$STRATA_IMAGE_TAG|g" \
    -e "s|__NAMESPACE__|$STRATA_NAMESPACE|g" \
    -e "s|__SECRET_NAME__|$STRATA_SECRET_NAME|g" {} +

  echo "==> pushing generated $part partition (namespace=$STRATA_NAMESPACE tag=$STRATA_IMAGE_TAG)"
  if ! gctl partition push --dir "$work" --break-glass; then
    echo "error: failed to push partition $part" >&2
    rm -rf "$work"
    exit 1
  fi
  rm -rf "$work"
  pushed="$pushed $part"
done

for part in $pushed; do
  echo "==> reconciling $part"
  gctl partition reconcile --partition "$part" --force-apply || true
done

echo "==> generated partitions pushed:$pushed"
