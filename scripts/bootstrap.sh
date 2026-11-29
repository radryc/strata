#!/usr/bin/env bash
# Public Strata bootstrap dispatcher.
#
#   ./scripts/bootstrap.sh up                 # local kind developer stack
#   ./scripts/bootstrap.sh down               # tear down kind
#   ./scripts/bootstrap.sh k8s [flags]        # deploy to current kubeconfig
#   ./scripts/bootstrap.sh k8s-down           # remove from current cluster
#   ./scripts/bootstrap.sh aws [flags]        # deploy the AWS CDK stack
#   ./scripts/bootstrap.sh onboard --repo DIR # register an app repository
#   ./scripts/bootstrap.sh authentik           # re-apply local Authentik SSO
#
# Predictive metric cache & Valkey L2 flags (optional, can appear after command):
#   --prefetch=off|shadow|active               (env: STRATA_PREFETCH_MODE, default off)
#   --valkey=on|off                            (env: STRATA_VALKEY_ENABLED; auto-on when --prefetch=active)
#   --prefetch-llm=local|external|hybrid       (env: STRATA_PREFETCH_LLM_MODE, default local)
#
# Doctor Sentinel uses FCB as its built-in default notification receiver.
# Pass --default-receiver NAME after the command to override or disable it
# (--default-receiver= disables it), or set the same DOCTOR_SENTINEL_DEFAULT_RECEIVER
# environment variable. FCB only activates when DOCTOR_SENTINEL_FCB_BACKEND_URL is
# set; the bootstrap generates DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET in .strata/dev.env.
#
# The older demo-divisions harness can still be reached explicitly:
#   STRATA_DEMO_DIR=../demo-divisions ./scripts/bootstrap.sh demo up
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CMD="${1:-help}"
shift || true

# Consume the global Doctor Sentinel default-receiver override before dispatch.
# Sub-commands see the value through DOCTOR_SENTINEL_DEFAULT_RECEIVER and can
# still receive their own flags unchanged.
BOOTSTRAP_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --default-receiver)
      [[ $# -ge 2 ]] || { printf 'error: --default-receiver requires a value\n' >&2; exit 2; }
      export DOCTOR_SENTINEL_DEFAULT_RECEIVER="$2"
      shift 2
      ;;
    --default-receiver=*)
      export DOCTOR_SENTINEL_DEFAULT_RECEIVER="${1#*=}"
      shift
      ;;
    --prefetch)
      [[ $# -ge 2 ]] || { printf 'error: --prefetch requires a value\n' >&2; exit 2; }
      export STRATA_PREFETCH_MODE="$2"
      shift 2
      ;;
    --prefetch=*)
      export STRATA_PREFETCH_MODE="${1#*=}"
      shift
      ;;
    --valkey)
      [[ $# -ge 2 ]] || { printf 'error: --valkey requires a value\n' >&2; exit 2; }
      [[ "$2" == "on" || "$2" == "true" ]] && export STRATA_VALKEY_ENABLED="true" || export STRATA_VALKEY_ENABLED="false"
      shift 2
      ;;
    --valkey=*)
      _v="${1#*=}"
      [[ "$_v" == "on" || "$_v" == "true" ]] && export STRATA_VALKEY_ENABLED="true" || export STRATA_VALKEY_ENABLED="false"
      shift
      ;;
    --prefetch-llm)
      [[ $# -ge 2 ]] || { printf 'error: --prefetch-llm requires a value\n' >&2; exit 2; }
      export STRATA_PREFETCH_LLM_MODE="$2"
      shift 2
      ;;
    --prefetch-llm=*)
      export STRATA_PREFETCH_LLM_MODE="${1#*=}"
      shift
      ;;
    *)
      BOOTSTRAP_ARGS+=("$1")
      shift
      ;;
  esac
done
if (( ${#BOOTSTRAP_ARGS[@]} > 0 )); then
  set -- "${BOOTSTRAP_ARGS[@]}"
else
  set --
fi

case "$CMD" in
  up)          exec "$ROOT/scripts/dev-kind-up.sh" "$@" ;;
  down)        exec "$ROOT/scripts/dev-kind-down.sh" "$@" ;;
  k8s)         exec "$ROOT/scripts/k8s-up.sh" "$@" ;;
  k8s-down)    exec "$ROOT/scripts/k8s-down.sh" "$@" ;;
  aws)         exec "$ROOT/scripts/aws-up.sh" "$@" ;;
  onboard)     exec "$ROOT/scripts/onboard-app.sh" "$@" ;;
  authentik)   exec "$ROOT/scripts/dev-kind-authentik.sh" "$@" ;;
  demo)
    DEMO_DIR="${STRATA_DEMO_DIR:-$ROOT/../demo-divisions}"
    DEMO="$DEMO_DIR/demo.sh"
    [[ -x "$DEMO" ]] || {
      printf 'error: demo harness not found at %s\n' "$DEMO" >&2
      printf 'Set STRATA_DEMO_DIR or use the public commands: up, k8s, aws.\n' >&2
      exit 1
    }
    exec "$DEMO" "$@"
    ;;
  help|-h|--help)
    awk 'NR>1 && /^#/ { print; next } NR>1 && /^$/ { if (seen) exit; next } NR>1 { exit } { seen=1 }' "$0"
    ;;
  *)
    printf 'unknown command: %s\n\n' "$CMD" >&2
    sed -n '2,18p' "$0" >&2
    exit 2
    ;;
esac
