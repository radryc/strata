#!/usr/bin/env bash
# Strata k6 load runner.
#
# Usage:
#   PROFILE=smoke SCENARIO=smoke ./e2e/load/scripts/run-load.sh
#   SCENARIO=doctor-query PROFILE=baseline DURATION_SECONDS=60 RATE=100 ./e2e/load/scripts/run-load.sh
#   SCENARIO=all PROFILE=smoke ./e2e/load/scripts/run-load.sh
#
# Key=value arguments are accepted as an alternative to env vars, e.g.
#   ./e2e/load/scripts/run-load.sh scenario=doctor-query profile=baseline rate=50 duration_seconds=30
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$ROOT"

for arg in "$@"; do
  case "$arg" in
    scenario=*|profile=*|rate=*|duration_seconds=*|request=*|max_vus=*|peak_rate=*|stage_seconds=*|out=*)
      key="${arg%%=*}"
      value="${arg#*=}"
      export "$(printf '%s' "$key" | tr '[:lower:]' '[:upper:]')=$value"
      ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

PROFILE="${PROFILE:-smoke}"
SCENARIO="${SCENARIO:-smoke}"
export PROFILE SCENARIO
DOMAIN="${STRATA_E2E_DOMAIN:-${STRATA_LOAD_DOMAIN:-strata.local}}"
export STRATA_E2E_DOMAIN="$DOMAIN"

# Resolve tokens from the live strata-secrets (authoritative) with .strata/dev.env
# as an offline fallback. Never print secret values.
if [ -f "$ROOT/.strata/dev.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.strata/dev.env"
  set +a
fi
if command -v kubectl >/dev/null 2>&1; then
  if secret_json="$(kubectl -n strata get secret strata-secrets -o json 2>/dev/null)"; then
    # NUL-delimited key/value records keep multiline secret values (e.g. JSON
    # service-account keys) intact instead of treating each line as KEY=VALUE.
    while IFS= read -r -d '' key && IFS= read -r -d '' value; do
      [ -n "$key" ] || continue
      export "$key=$value"
    done < <(printf '%s' "$secret_json" | jq -j '.data | to_entries[] | .key, "\u0000", (.value | @base64d), "\u0000"' 2>/dev/null || true)
  fi
  if prom_json="$(kubectl -n strata get secret strata-prometheus-auth -o json 2>/dev/null)"; then
    PROM_USER="$(printf '%s' "$prom_json" | jq -r '.data.username // empty' | base64 -d 2>/dev/null || echo admin)"
    PROM_PASS="$(printf '%s' "$prom_json" | jq -r '.data.password // empty' | base64 -d 2>/dev/null || true)"
    export STRATA_LOAD_PROM_USER="${STRATA_LOAD_PROM_USER:-$PROM_USER}"
    export STRATA_LOAD_PROM_PASS="${STRATA_LOAD_PROM_PASS:-$PROM_PASS}"
  fi
fi

# Canonical env aliases for k6.
export GUARDIAN_ACCESS_POLICY_TOKEN="${GUARDIAN_ACCESS_POLICY_TOKEN:-${MONOFS_TOKEN:-}}"
export LB_EDGE_TOKEN="${LB_EDGE_TOKEN:-${MONOFS_TOKEN:-}}"
export STRATA_LOAD_RUN_ID="${STRATA_LOAD_RUN_ID:-${RUN_ID:-${SCENARIO}-$(date -u +%Y%m%dT%H%M%SZ)}}"
export TESTID="$STRATA_LOAD_RUN_ID"

export STRATA_LOAD_GUARDIAN_URL="${STRATA_LOAD_GUARDIAN_URL:-${STRATA_E2E_GUARDIAN_URL:-http://guardian.${DOMAIN}}}"
export STRATA_LOAD_DOCTOR_URL="${STRATA_LOAD_DOCTOR_URL:-${STRATA_E2E_DOCTOR_URL:-http://doctor.${DOMAIN}}}"
export STRATA_LOAD_MONOFS_URL="${STRATA_LOAD_MONOFS_URL:-${STRATA_E2E_MONOFS_URL:-http://monofs.${DOMAIN}}}"
export STRATA_LOAD_KESTREL_URL="${STRATA_LOAD_KESTREL_URL:-${STRATA_E2E_KESTREL_URL:-http://kestrel.${DOMAIN}}}"
export STRATA_LOAD_ATLAS_URL="${STRATA_LOAD_ATLAS_URL:-${STRATA_E2E_ATLAS_URL:-http://atlas.${DOMAIN}}}"
export STRATA_LOAD_ATLAS_GATEWAY_URL="${STRATA_LOAD_ATLAS_GATEWAY_URL:-${STRATA_E2E_ATLAS_GATEWAY_URL:-http://atlas-gateway.${DOMAIN}}}"
export STRATA_LOAD_AGENT_URL="${STRATA_LOAD_AGENT_URL:-${STRATA_E2E_AGENT_URL:-http://agent.${DOMAIN}}}"
export STRATA_LOAD_LB_URL="${STRATA_LOAD_LB_URL:-${STRATA_E2E_LB_URL:-${STRATA_E2E_LB_EDGE_URL:-http://lb-edge.${DOMAIN}}}}"
export STRATA_E2E_GUARDIAN_URL="$STRATA_LOAD_GUARDIAN_URL"
export STRATA_E2E_DOCTOR_URL="$STRATA_LOAD_DOCTOR_URL"
export STRATA_E2E_MONOFS_URL="$STRATA_LOAD_MONOFS_URL"
export STRATA_E2E_KESTREL_URL="$STRATA_LOAD_KESTREL_URL"
export STRATA_E2E_ATLAS_URL="$STRATA_LOAD_ATLAS_URL"
export STRATA_E2E_ATLAS_GATEWAY_URL="$STRATA_LOAD_ATLAS_GATEWAY_URL"
export STRATA_E2E_AGENT_URL="$STRATA_LOAD_AGENT_URL"
export STRATA_E2E_LB_URL="$STRATA_LOAD_LB_URL"

K6_BIN="${K6_BIN:-}"
if [ -z "$K6_BIN" ]; then
  if command -v k6 >/dev/null 2>&1; then K6_BIN="$(command -v k6)"
  elif [ -x "$HOME/.local/bin/k6" ]; then K6_BIN="$HOME/.local/bin/k6"
  else echo "k6 not found; install pinned k6 (see docs/testing/load-runbook.md)" >&2; exit 127
  fi
fi

RESULTS_ROOT="${STRATA_LOAD_RESULTS:-$ROOT/e2e/load/results}"
mkdir -p "$RESULTS_ROOT"

# Optional one-time browser session cookie for Guardian (cookie API paths) and
# Kestrel (OIDC-only). Failure is non-fatal: guardian falls back to M2M tokens and
# kestrel is skipped unless KESTREL_API_TOKEN/LOAD_KESTREL_COOKIE is provided.
if [ -z "${LOAD_GUARDIAN_COOKIE:-}" ] || [ -z "${LOAD_KESTREL_COOKIE:-}" ]; then
  case "$SCENARIO" in
    guardian|kestrel|composite|fault|all)
      if [ -x "$ROOT/e2e/ui/node_modules/.bin/playwright" ] || [ -d "$ROOT/e2e/ui/node_modules/playwright" ]; then
        if cookies="$(node "$SCRIPT_DIR/session-cookie.mjs" --apps guardian,kestrel 2>/dev/null)"; then
          export LOAD_GUARDIAN_COOKIE="${LOAD_GUARDIAN_COOKIE:-$(printf '%s' "$cookies" | jq -r '.guardian // empty')}"
          export LOAD_KESTREL_COOKIE="${LOAD_KESTREL_COOKIE:-$(printf '%s' "$cookies" | jq -r '.kestrel // empty')}"
        else
          echo "warning: could not establish browser cookies for load tests; guardian will use M2M endpoints and kestrel may be skipped" >&2
        fi
      fi
      ;;
  esac
fi

probe_url() {
  local url="$1" code
  code="$(curl -s -o /dev/null --max-time 3 -w '%{http_code}' "$url" 2>/dev/null || echo 000)"
  [ "$code" != "000" ] && [ "$code" -lt 500 ]
}

scenario_healthy() {
  local name="$1"
  case "$name" in
    smoke) probe_url "$STRATA_LOAD_GUARDIAN_URL/health" && probe_url "$STRATA_LOAD_MONOFS_URL/health" ;;
    guardian) probe_url "$STRATA_LOAD_GUARDIAN_URL/health" ;;
    doctor-query|doctor-alerting) curl -s -o /dev/null --max-time 3 -w '%{http_code}' -H "Authorization: Bearer ${DOCTOR_BREAK_GLASS_TOKEN:-}" "$STRATA_LOAD_DOCTOR_URL/healthz" | grep -q '^200$' ;;
    monofs-http) probe_url "$STRATA_LOAD_MONOFS_URL/health" ;;
    kestrel) probe_url "$STRATA_LOAD_KESTREL_URL/healthz" && [ -n "${LOAD_KESTREL_COOKIE:-}" ] ;;
    atlas-gateway) probe_url "$STRATA_LOAD_ATLAS_URL/healthz" && probe_url "$STRATA_LOAD_ATLAS_GATEWAY_URL/healthz" ;;
    lb-edge) probe_url "$STRATA_LOAD_LB_URL/healthz" ;;
    agent-ws) probe_url "$STRATA_LOAD_AGENT_URL/api/health" ;;
    composite) probe_url "$STRATA_LOAD_GUARDIAN_URL/health" && probe_url "$STRATA_LOAD_MONOFS_URL/health" && probe_url "$STRATA_LOAD_ATLAS_URL/healthz" && [ -n "${LOAD_KESTREL_COOKIE:-}" ] ;;
    fault) probe_url "$STRATA_LOAD_GUARDIAN_URL/health" && probe_url "$STRATA_LOAD_MONOFS_URL/health" ;;
    *) return 0 ;;
  esac
}

# Detect remote-write receiver; only add -o experimental-prometheus-rw when it is
# reachable. Current legacy Prometheus deployments may still need the
# legacy-observability partition reconciled (see docs/testing/load-runbook.md).
PROM_URL="${STRATA_LOAD_PROM_URL:-http://prometheus.${DOMAIN}}"
PROM_USER="${STRATA_LOAD_PROM_USER:-admin}"
PROM_PASS="${STRATA_LOAD_PROM_PASS:-}"
ENABLE_RW=0
if [ -n "${K6_PROMETHEUS_RW_SERVER_URL:-}" ]; then
  ENABLE_RW=1
elif [ -n "$PROM_PASS" ]; then
  rw_code="$(curl -s -o /dev/null --max-time 3 -w '%{http_code}' -u "${PROM_USER}:${PROM_PASS}" -X POST --data-binary '' "$PROM_URL/api/v1/write" 2>/dev/null || echo 000)"
  if [ "$rw_code" != "404" ] && [ "$rw_code" != "000" ]; then
    ENABLE_RW=1
    export K6_PROMETHEUS_RW_SERVER_URL="${K6_PROMETHEUS_RW_SERVER_URL:-$PROM_URL/api/v1/write}"
    export K6_PROMETHEUS_RW_USERNAME="${K6_PROMETHEUS_RW_USERNAME:-$PROM_USER}"
    export K6_PROMETHEUS_RW_PASSWORD="${K6_PROMETHEUS_RW_PASSWORD:-$PROM_PASS}"
  fi
elif [ "${STRATA_LOAD_FORCE_RW:-0}" = "1" ]; then
  ENABLE_RW=1
  export K6_PROMETHEUS_RW_SERVER_URL="${K6_PROMETHEUS_RW_SERVER_URL:-$PROM_URL/api/v1/write}"
fi
if [ "$ENABLE_RW" = "1" ]; then
  export K6_PROMETHEUS_RW_TREND_STATS="${K6_PROMETHEUS_RW_TREND_STATS:-p(95),p(99),max}"
  if [ "${K6_PROMETHEUS_RW_TREND_AS_NATIVE_HISTOGRAM:-}" = "true" ]; then export K6_PROMETHEUS_RW_TREND_AS_NATIVE_HISTOGRAM; fi
else
  echo "note: Prometheus remote-write receiver is not enabled; writing k6 summary + slow traces locally (see docs/testing/load-runbook.md to enable via legacy-observability partition)" >&2
fi

run_one() {
  local scenario="$1"
  local scenario_file="$ROOT/e2e/load/scenarios/${scenario}.js"
  if [ ! -f "$scenario_file" ]; then echo "unknown scenario: $scenario" >&2; return 2; fi
  local stamp run_dir start_iso end_iso status=0
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  run_dir="$RESULTS_ROOT/${stamp}-${scenario}"
  mkdir -p "$run_dir"
  start_iso="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  export SCENARIO="$scenario"
  echo "==> load scenario=${scenario} profile=${PROFILE} run_id=${STRATA_LOAD_RUN_ID} dir=${run_dir}"
  local args=("run" "--log-format" "raw" "--no-color")
  if [ "$ENABLE_RW" = "1" ]; then args+=("-o" "experimental-prometheus-rw"); fi
  args+=("$scenario_file")
  set +e
  (cd "$run_dir" && "$K6_BIN" "${args[@]}" 2>&1) | tee "$run_dir/k6.log"
  status=${PIPESTATUS[0]}
  set -e
  grep '^SLOW_TRACE ' "$run_dir/k6.log" 2>/dev/null | sed 's/^SLOW_TRACE //' > "$run_dir/slow-traces.ndjson" || true
  if [ ! -s "$run_dir/slow-traces.ndjson" ]; then : > "$run_dir/slow-traces.ndjson"; fi
  end_iso="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  jq -n \
    --arg runId "$STRATA_LOAD_RUN_ID" \
    --arg scenario "$scenario" \
    --arg profile "$PROFILE" \
    --arg start "$start_iso" \
    --arg end "$end_iso" \
    --arg testid "$TESTID" \
    --arg dir "$run_dir" \
    --arg promUrl "$PROM_URL" \
    --arg doctorUrl "$STRATA_LOAD_DOCTOR_URL" \
    --arg sampleRate "${TRACE_SAMPLE_RATE:-}" \
    --argjson rw "$ENABLE_RW" \
    '{runId:$runId, scenario:$scenario, profile:$profile, start:$start, end:$end, testid:$testid, dir:$dir, promUrl:$promUrl, doctorUrl:$doctorUrl, sampleRate:$sampleRate, remoteWriteEnabled:($rw==1), loadgen:"external"}' \
    > "$run_dir/run-metadata.json"
  echo "==> ${scenario} exit=${status} summary=${run_dir}/summary.json"
  return "$status"
}

if [ "$SCENARIO" = "all" ]; then
  ALL_SCENARIOS="${LOAD_ALL_SCENARIOS:-guardian doctor-query doctor-alerting monofs-http kestrel atlas-gateway lb-edge agent-ws composite}"
  overall=0
  ran=0
  for s in $ALL_SCENARIOS; do
    if ! scenario_healthy "$s"; then
      echo "==> skipping scenario=${s}: target URL or auth not reachable/configured (set *_URL or *_COOKIE env)" >&2
      continue
    fi
    ran=$((ran+1))
    if ! run_one "$s"; then overall=1; fi
  done
  if [ "$ran" = "0" ]; then echo "no scenarios reachable" >&2; exit 1; fi
  exit "$overall"
else
  if [ "${STRATA_LOAD_SKIP_REACHABILITY:-0}" != "1" ] && ! scenario_healthy "$SCENARIO"; then
    echo "error: scenario=${SCENARIO} target URL or required auth not reachable/configured (set STRATA_LOAD_SKIP_REACHABILITY=1 to run anyway)" >&2
    exit 1
  fi
  run_one "$SCENARIO"
fi
