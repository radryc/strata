#!/usr/bin/env sh
# Push one Guardian partition per platform component (guardian, monofs, doctor,
# lb, agent, kestrel) from bundles baked into the strata-bootstrap image.
#
# Runs after the control-plane Helm release is up. The partitions use
# observeExisting Compute assets, so they adopt the chart-managed Deployments
# instead of creating a second copy.
set -eu

: "${GUARDIAN_MONOFS_ROUTER:?GUARDIAN_MONOFS_ROUTER is required}"
: "${GUARDIAN_MONOFS_TOKEN:?GUARDIAN_MONOFS_TOKEN is required}"

STRATA_NAMESPACE="${STRATA_NAMESPACE:-strata}"
STRATA_IMAGE_REGISTRY="${STRATA_IMAGE_REGISTRY:-ghcr.io/radryc/strata}"
STRATA_IMAGE_TAG="${STRATA_IMAGE_TAG:-latest}"
STRATA_SECRET_NAME="${STRATA_SECRET_NAME:-strata-secrets}"
STRATA_PLATFORM_DIR="${STRATA_PLATFORM_DIR:-/partitions/platform}"
STRATA_PLATFORM_PARTITIONS="${STRATA_PLATFORM_PARTITIONS:-guardian monofs monofs-search}"

export GUARDIAN_MONOFS_ALLOW_PLAINTEXT="${GUARDIAN_MONOFS_ALLOW_PLAINTEXT:-true}"
export GUARDIAN_ALLOW_UNKEYED_ARCHIVE="${GUARDIAN_ALLOW_UNKEYED_ARCHIVE:-true}"

gctl() {
  guardianctl --monofs-router "$GUARDIAN_MONOFS_ROUTER" --monofs-token "$GUARDIAN_MONOFS_TOKEN" "$@"
}

render() {
  src="$1"
  work="$2"
  cp -a "$src"/. "$work"/
  find "$work" -type f -name '*.yaml' -exec sed -i \
    -e "s|__IMAGE_REGISTRY__|$STRATA_IMAGE_REGISTRY|g" \
    -e "s|__IMAGE_TAG__|$STRATA_IMAGE_TAG|g" \
    -e "s|__NAMESPACE__|$STRATA_NAMESPACE|g" \
    -e "s|__SECRET_NAME__|$STRATA_SECRET_NAME|g" {} +
}

pushed=""
for part in $STRATA_PLATFORM_PARTITIONS; do
  src="$STRATA_PLATFORM_DIR/$part"
  if [ ! -d "$src" ]; then
    echo "==> skipping $part (no bundle at $src)"
    continue
  fi

  work="$(mktemp -d)"
  render "$src" "$work"
  echo "==> pushing $part partition (namespace=$STRATA_NAMESPACE tag=$STRATA_IMAGE_TAG)"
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

echo "==> platform partitions pushed:$pushed"
