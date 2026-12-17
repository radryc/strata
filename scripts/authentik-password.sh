#!/usr/bin/env bash
# Print the local Authentik admin (bootstrap) password from the cluster secret.
set -euo pipefail

namespace="${AUTHENTIK_NAMESPACE:-authentik}"
secret="${AUTHENTIK_SECRET_NAME:-authentik}"
key="${AUTHENTIK_PASSWORD_KEY:-AUTHENTIK_BOOTSTRAP_PASSWORD}"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "usage: $(basename "$0")"
  echo "Prints the Authentik bootstrap password from secret ${namespace}/${secret} (${key})."
  echo "Override with AUTHENTIK_NAMESPACE, AUTHENTIK_SECRET_NAME, or AUTHENTIK_PASSWORD_KEY."
  exit 0
fi

encoded="$(kubectl -n "$namespace" get secret "$secret" -o "jsonpath={.data.${key}}" 2>/dev/null || true)"
if [[ -z "$encoded" ]]; then
  echo "error: key ${key} not found in secret ${namespace}/${secret}" >&2
  exit 1
fi

printf '%s' "$encoded" | base64 -d
printf '\n'
