#!/usr/bin/env sh
# Post-install/post-upgrade bootstrap for the Strata Helm chart.
#
# One script handles every partition source so the bootstrap image only needs
# a single entrypoint:
#   1. seed the Atlas default CapacityPoolSet (when enabled),
#   2. push observe-only platform bundles (guardian, monofs, atlas, ...),
#   3. push the legacy observability bundle,
#   4. push chart-rendered, Guardian-owned partition ConfigMaps.
set -eu

: "${GUARDIAN_MONOFS_ROUTER:?GUARDIAN_MONOFS_ROUTER is required}"
: "${GUARDIAN_MONOFS_TOKEN:?GUARDIAN_MONOFS_TOKEN is required}"

NAMESPACE="${STRATA_NAMESPACE:-strata}"
REGISTRY="${STRATA_IMAGE_REGISTRY:-ghcr.io/radryc/strata}"
TAG="${STRATA_IMAGE_TAG:-latest}"
SECRET_NAME="${STRATA_SECRET_NAME:-strata-secrets}"
PUSHER="${STRATA_GUARDIAN_PUSHER_NAME:-k8s-main}"
CLUSTER="${STRATA_GUARDIAN_CLUSTER:-prod-aws-eu-1}"

LEGACY_ENABLED="${STRATA_LEGACY_OBSERVABILITY:-${STRATA_CORE_SRE:-true}}"
LEGACY_DIR="${STRATA_LEGACY_DIR:-/partitions/legacy-observability}"
PLATFORM_DIR="${STRATA_PLATFORM_DIR:-/partitions/platform}"
PLATFORM_PARTS="${STRATA_PLATFORM_PARTITIONS:-}"
GENERATED_DIR="${STRATA_GENERATED_DIR:-/partitions/generated}"
GENERATED_PARTS="${STRATA_GENERATED_PARTITIONS:-}"
ACCESS_POLICY_SEED="${STRATA_ACCESS_POLICY_SEED:-false}"
ACCESS_POLICY_FILE="${STRATA_ACCESS_POLICY_FILE:-/partitions/access/default.yaml}"

export GUARDIAN_MONOFS_ALLOW_PLAINTEXT="${GUARDIAN_MONOFS_ALLOW_PLAINTEXT:-true}"
export GUARDIAN_ALLOW_UNKEYED_ARCHIVE="${GUARDIAN_ALLOW_UNKEYED_ARCHIVE:-true}"

gctl() {
  guardianctl --monofs-router "$GUARDIAN_MONOFS_ROUTER" --monofs-token "$GUARDIAN_MONOFS_TOKEN" "$@"
}

new_workdir() {
  work="$(mktemp -d)"
  mkdir -p "$work/intents" "$work/payloads"
  printf '%s' "$work"
}

render_yaml() {
  # Payload manifests remain Helm/Kubernetes YAML; HCL partition manifests get
  # compile-time values through terraform.tfvars instead.
  work="$1"
  find "$work" -type f -name '*.yaml' -exec sed -i \
    -e "s|__IMAGE_REGISTRY__|$REGISTRY|g" \
    -e "s|__IMAGE_TAG__|$TAG|g" \
    -e "s|__NAMESPACE__|$NAMESPACE|g" \
    -e "s|__SECRET_NAME__|$SECRET_NAME|g" {} +
}

write_hcl_vars() {
  work="$1"
  cat >"$work/terraform.tfvars" <<TFVARS
image_registry = "$REGISTRY"
image_tag = "$TAG"
namespace = "$NAMESPACE"
target_pusher = "$PUSHER"
cluster = "$CLUSTER"
TFVARS
}

push_bundle() {
  name="$1"
  work="$2"
  echo "==> pushing $name partition (namespace=$NAMESPACE tag=$TAG)"
  if ! gctl partition push --dir "$work" --break-glass; then
    echo "error: failed to push partition $name" >&2
    rm -rf "$work"
    exit 1
  fi
  rm -rf "$work"
  PUSHED="${PUSHED:-} $name"
}

reconcile_pushed() {
  for part in ${PUSHED:-}; do
    echo "==> reconciling $part"
    gctl partition reconcile --partition "$part" --force-apply || true
  done
  PUSHED=""
}

atlas_put() {
  path="$1"
  body="$2"
  headers="$(mktemp)"
  tmp_in="$(mktemp)"
  printf '%s' "$body" >"$tmp_in"

  code="$(curl -sS -o /dev/null -D "$headers" -w '%{http_code}' \
    -H "Authorization: Bearer ${ATLAS_TOKEN}" "${atlas_url}${path}")"
  version=""
  if [ "$code" = "200" ]; then
    version="$(tr -d '\r' <"$headers" | awk 'tolower($1) == "x-atlas-versionid:" { print $2 }' | tail -n 1)"
  fi
  if [ -n "$version" ]; then
    curl -fsS -o /dev/null -X PUT \
      -H "Authorization: Bearer ${ATLAS_TOKEN}" \
      -H "Content-Type: application/json" \
      -H "If-Match: ${version}" \
      --data-binary "@${tmp_in}" "${atlas_url}${path}"
  else
    curl -fsS -o /dev/null -X PUT \
      -H "Authorization: Bearer ${ATLAS_TOKEN}" \
      -H "Content-Type: application/json" \
      --data-binary "@${tmp_in}" "${atlas_url}${path}"
  fi
  rm -f "$headers" "$tmp_in"
}

seed_atlas_default_poolset() {
  : "${ATLAS_URL:?ATLAS_URL is required}"
  : "${ATLAS_TOKEN:?ATLAS_TOKEN is required}"
  : "${STRATA_ATLAS_DEFAULT_POOLS_JSON:?STRATA_ATLAS_DEFAULT_POOLS_JSON is required}"

  poolset="${STRATA_ATLAS_DEFAULT_POOLSET_NAME:-default}"
  tenant="${STRATA_ATLAS_DEFAULT_POOLSET_TENANT:-default}"
  priority_csv="${STRATA_ATLAS_DEFAULT_POOLSET_PRIORITY:-reserved,on-prem,spot,on-demand,api}"
  atlas_url="${ATLAS_URL%/}"

  i=0
  until curl -fsS --max-time 3 "${atlas_url}/readyz" >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge 90 ]; then
      echo "error: atlasd did not become ready at ${atlas_url}" >&2
      exit 1
    fi
    sleep 2
  done

  printf '%s' "$STRATA_ATLAS_DEFAULT_POOLS_JSON" | jq -e 'type == "array" and length > 0' >/dev/null

  names="$(printf '%s' "$STRATA_ATLAS_DEFAULT_POOLS_JSON" | jq -r '.[].name' | tr '\n' ' ')"
  now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  for pool in $names; do
    pool_obj="$(printf '%s' "$STRATA_ATLAS_DEFAULT_POOLS_JSON" | jq -c --arg name "$pool" --arg poolset "$poolset" '
      .[] | select(.name == $name) |
      {
        apiVersion: "atlas/v1alpha1",
        kind: "CapacityPool",
        metadata: { name: $name, labels: { "strata.default-pool-set": $poolset } },
        spec: {
          kind: "kubernetes",
          cloud: (.cloud // "unspecified"),
          region: (.region // "unspecified"),
          marketTier: (.marketTier // "reserved"),
          residencyTags: (.residencyTags // []),
          complianceTags: (.complianceTags // []),
          kubernetes: {
            pusherRef: .pusherRef,
            clusterName: .clusterName,
            ingressEndpoint: .ingressEndpoint,
            tlsSAN: .tlsSAN
          },
          capacityCeiling: (.capacityCeiling // { cpuMillicores: 0, memoryBytes: 0 }),
          enabled: (if has("enabled") then .enabled else true end)
        }
      }')"
    if [ -z "$pool_obj" ] || [ "$pool_obj" = "null" ]; then
      echo "error: pool ${pool} missing from STRATA_ATLAS_DEFAULT_POOLS_JSON" >&2
      exit 1
    fi
    atlas_put "/v1/pools/${pool}" "$pool_obj"

    rate_obj="$(printf '%s' "$STRATA_ATLAS_DEFAULT_POOLS_JSON" | jq -c --arg name "$pool" --arg now "$now" '
      .[] | select(.name == $name) |
      (.rate // {}) as $rate |
      {
        apiVersion: "atlas/v1alpha1",
        kind: "PoolRate",
        metadata: { name: ("rate-" + $name) },
        spec: {
          pool: $name,
          currency: ($rate.currency // "USD"),
          vcpuHourlyUsd: ($rate.vcpuHourlyUsd // 0),
          memoryGiBHourlyUsd: ($rate.memoryGiBHourlyUsd // 0),
          accelHourlyUsd: ($rate.accelHourlyUsd // 0),
          inputPer1MTokensUsd: ($rate.inputPer1MTokensUsd // 0),
          outputPer1MTokensUsd: ($rate.outputPer1MTokensUsd // 0),
          egressUsdPerGbTo: ($rate.egressUsdPerGbTo // {}),
          source: "bootstrap",
          updatedAt: $now
        }
      }')"
    atlas_put "/v1/rates/${pool}" "$rate_obj"
  done

  priority_json="$(printf '%s' "$priority_csv" | jq -R 'split(",") | map(gsub("^\\s+|\\s+$"; "")) | map(select(length > 0))')"
  pools_json="$(printf '%s' "$STRATA_ATLAS_DEFAULT_POOLS_JSON" | jq -c '[.[].name]')"
  poolset_obj="$(jq -cn --arg name "$poolset" --arg tenant "$tenant" --argjson pools "$pools_json" --argjson priority "$priority_json" '{
    apiVersion: "atlas/v1alpha1",
    kind: "CapacityPoolSet",
    metadata: { name: $name, labels: { "strata.default": "true" } },
    spec: { tenant: $tenant, pools: $pools, poolPriority: $priority }
  }')"
  atlas_put "/v1/poolsets/${poolset}" "$poolset_obj"
  echo "==> seeded Atlas default pool set ${poolset} (${names})"
}

seed_default_access_policy() {
  [ "$ACCESS_POLICY_SEED" = "true" ] || return 0
  if [ ! -f "$ACCESS_POLICY_FILE" ]; then
    echo "==> skipping default access policy (no policy file at $ACCESS_POLICY_FILE)"
    return 0
  fi
  if gctl store read --path /.access/envs/dev.yaml >/dev/null 2>&1; then
    echo "==> keeping existing access policy (/.access/envs/dev.yaml)"
    return 0
  fi
  echo "==> publishing default access policy (/.access/envs/dev.yaml)"
  if ! gctl access publish --file "$ACCESS_POLICY_FILE" --env dev; then
    echo "error: failed to publish default access policy" >&2
    exit 1
  fi
}

if [ "${STRATA_ATLAS_DEFAULT_POOLSET_ENABLED:-false}" = "true" ]; then
  seed_atlas_default_poolset
fi

seed_default_access_policy

if [ "$LEGACY_ENABLED" = "true" ]; then
  work="$(new_workdir)"
  cp -a "$LEGACY_DIR"/. "$work"/
  render_yaml "$work"
  write_hcl_vars "$work"
  find "$work" -type f -name '*.yaml' -exec sed -i \
    -e "s|namespace: strata|namespace: $NAMESPACE|g" {} +
  push_bundle legacy-observability "$work"
  reconcile_pushed
fi

if [ -n "$PLATFORM_PARTS" ]; then
  for part in $PLATFORM_PARTS; do
    src="$PLATFORM_DIR/$part"
    if [ ! -d "$src" ]; then
      echo "==> skipping $part (no bundle at $src)"
      continue
    fi
    work="$(new_workdir)"
    cp -a "$src"/. "$work"/
    render_yaml "$work"
    write_hcl_vars "$work"
    if [ -n "${STRATA_PLATFORM_CAPACITY_POOLSET:-}" ]; then
      capacity_block="$(mktemp)"
      cat >"$capacity_block" <<BLOCK
    capacity {
      pool_set = "${STRATA_PLATFORM_CAPACITY_POOLSET}"
      home_pool = "${STRATA_PLATFORM_CAPACITY_HOME_POOL:-}"
      strategy = "${STRATA_PLATFORM_CAPACITY_STRATEGY:-locality-first-waterfall}"
      min_warm_per_spill_pool = ${STRATA_PLATFORM_CAPACITY_MIN_WARM:-0}
      max_hourly_spend_usd = ${STRATA_PLATFORM_CAPACITY_MAX_SPEND:-0}
      version_skew_policy = "${STRATA_PLATFORM_CAPACITY_VERSION_SKEW:-strict}"
    }
BLOCK
      for cfg in "$work"/partition.hcl; do
        [ -f "$cfg" ] || continue
        awk -v blockfile="$capacity_block" '
          BEGIN { while ((getline line < blockfile) > 0) block = block line ORS }
          /^  defaults \{[[:space:]]*$/ { print; printf "%s", block; next }
          { print }
        ' "$cfg" >"$cfg.tmp" && mv "$cfg.tmp" "$cfg"
      done
      for intent in "$work"/intents/*.hcl; do
        [ -f "$intent" ] || continue
        awk '/^[[:space:]]*target_pusher[[:space:]]*=/ { next } /^[[:space:]]*cluster[[:space:]]*=/ { next } { print }' "$intent" >"$intent.tmp" && mv "$intent.tmp" "$intent"
      done
      rm -f "$capacity_block"
    fi
    push_bundle "$part" "$work"
  done
  reconcile_pushed
fi

if [ -n "$GENERATED_PARTS" ]; then
  for part in $GENERATED_PARTS; do
    src="$GENERATED_DIR/$part"
    if [ ! -f "$src/config.hcl" ] || [ ! -f "$src/intent.hcl" ] || [ ! -f "$src/payload.yaml" ]; then
      echo "==> skipping generated $part (bundle incomplete at $src)"
      continue
    fi
    work="$(new_workdir)"
    cp "$src/config.hcl" "$work/partition.hcl"
    cp "$src/intent.hcl" "$work/intents/platform.hcl"
    cp "$src/payload.yaml" "$work/payloads/platform.yaml"
    render_yaml "$work"
    push_bundle "$part" "$work"
  done
  reconcile_pushed
fi
