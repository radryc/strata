#!/usr/bin/env sh
# Push the Core SRE partition bundle into Guardian's MonoFS store.
#
# Runs inside the strata-bootstrap image (or on a host with guardianctl) after
# the control-plane Helm release is up.
set -eu

: "${GUARDIAN_MONOFS_ROUTER:?GUARDIAN_MONOFS_ROUTER is required}"
: "${GUARDIAN_MONOFS_TOKEN:?GUARDIAN_MONOFS_TOKEN is required}"

STRATA_NAMESPACE="${STRATA_NAMESPACE:-strata}"
STRATA_IMAGE_REGISTRY="${STRATA_IMAGE_REGISTRY:-ghcr.io/radryc/strata}"
STRATA_IMAGE_TAG="${STRATA_IMAGE_TAG:-latest}"
STRATA_SECRET_NAME="${STRATA_SECRET_NAME:-strata-secrets}"
SOURCE_DIR="${1:-/partitions/core-sre}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cp -a "$SOURCE_DIR"/. "$WORK"/

find "$WORK" -type f -name '*.yaml' -exec sed -i \
  -e "s|__IMAGE_REGISTRY__|$STRATA_IMAGE_REGISTRY|g" \
  -e "s|__IMAGE_TAG__|$STRATA_IMAGE_TAG|g" \
  -e "s|__SECRET_NAME__|$STRATA_SECRET_NAME|g" \
  -e "s|namespace: strata|namespace: $STRATA_NAMESPACE|g" {} +

export GUARDIAN_MONOFS_ALLOW_PLAINTEXT="${GUARDIAN_MONOFS_ALLOW_PLAINTEXT:-true}"
export GUARDIAN_ALLOW_UNKEYED_ARCHIVE="${GUARDIAN_ALLOW_UNKEYED_ARCHIVE:-true}"

echo "==> pushing core-sre partition (namespace=$STRATA_NAMESPACE tag=$STRATA_IMAGE_TAG)"
guardianctl --monofs-router "$GUARDIAN_MONOFS_ROUTER" --monofs-token "$GUARDIAN_MONOFS_TOKEN" \
  partition push --dir "$WORK" --break-glass

echo "==> reconciling core-sre"
guardianctl --monofs-router "$GUARDIAN_MONOFS_ROUTER" --monofs-token "$GUARDIAN_MONOFS_TOKEN" \
  partition reconcile --partition core-sre --force-apply || true

echo "==> core-sre partition pushed"
