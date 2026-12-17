#!/usr/bin/env bash
# Capture Go pprof profiles from opted-in Strata services through localhost
# port-forwards. Debug endpoints are never exposed via ingress.
#
# Usage:
#   e2e/load/scripts/capture-pprof.sh --service doctor-ingest --run-dir /tmp/run [--duration 15]
#   e2e/load/scripts/capture-pprof.sh --all-available --run-dir /tmp/run
#   e2e/load/scripts/capture-pprof.sh --service monofs-router --watch-prom URL [--threshold 1.5]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
SERVICE=""
ALL=0
RUN_DIR=""
DURATION=15
WATCH_PROM=""
THRESHOLD="1.5"

while [ $# -gt 0 ]; do
  case "$1" in
    --service) SERVICE="${2:-}"; shift 2 ;;
    --all-available) ALL=1; shift ;;
    --run-dir) RUN_DIR="${2:-}"; shift 2 ;;
    --duration) DURATION="${2:-15}"; shift 2 ;;
    --watch-prom) WATCH_PROM="${2:-}"; shift 2 ;;
    --threshold) THRESHOLD="${2:-1.5}"; shift 2 ;;
    --help|-h)
      cat <<'EOF'
Capture pprof from opted-in Strata services via localhost port-forward only.
  --service NAME         doctor-ingest | doctor-query | monofs-router | monofs-server | monofs-fetcher | monofs-search
  --all-available        capture from every service whose debug port is reachable/opted-in
  --run-dir DIR          output directory (default /tmp/strata-pprof/<timestamp>)
  --duration SECONDS     CPU profile duration (default 15, max 30)
  --watch-prom URL       poll Prometheus query and capture when threshold is breached (optional)
Services without a debug listener (guardian, atlas, kestrel, lb) require a gated localhost debug listener first (Phase 0).
EOF
      exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="${RUN_DIR:-/tmp/strata-pprof/$STAMP}"
mkdir -p "$RUN_DIR"
DURATION=$(( DURATION > 30 ? 30 : (DURATION < 1 ? 1 : DURATION) ))
NAMESPACE="${STRATA_NAMESPACE:-strata}"

# service|namespace|target-kind|target-name|remote-port|local-port|requires-env-body|notes
TARGETS=(
  "doctor-ingest|$NAMESPACE|deploy|doctor-ingest|6060|16060||debug pprof listener"
  "doctor-query|$NAMESPACE|deploy|doctor-query|6060|16061||separate localhost debug listener (public /debug/pprof returns 404)"
  "monofs-router|$NAMESPACE|svc|monofs-router|8080|16062||/debug/pprof/* on router"
  "monofs-server|$NAMESPACE|svc|monofs-server|9100|16063|MONOFS_DIAGNOSTICS_PPROF=true|only when diagnostics pprof enabled"
  "monofs-fetcher|$NAMESPACE|svc|monofs-fetcher|9200|16064|MONOFS_DIAGNOSTICS_PPROF=true|only when diagnostics pprof enabled"
  "monofs-search|$NAMESPACE|svc|monofs-search|9100|16065|MONOFS_DIAGNOSTICS_PPROF=true|only when diagnostics pprof enabled"
)

capture_one() {
  local name="$1" ns="$2" kind="$3" target="$4" rport="$5" lport="$6" notes="$7"
  local out="$RUN_DIR/$name"
  mkdir -p "$out"
  local pf_log="$out/port-forward.log"
  kubectl -n "$ns" port-forward "$kind/$target" "$lport:$rport" >"$pf_log" 2>&1 &
  local pf_pid=$!
  trap 'kill "$pf_pid" 2>/dev/null || true' RETURN
  local ready=0
  for _ in $(seq 1 20); do
    if curl -fsS --max-time 1 "http://127.0.0.1:$lport/debug/pprof/" >/dev/null 2>&1; then ready=1; break; fi
    sleep 0.25
  done
  if [ "$ready" != "1" ]; then
    echo "skip $name: debug endpoint not reachable on localhost ($notes)" >&2
    kill "$pf_pid" 2>/dev/null || true
    return 0
  fi
  echo "capturing $name ($notes) -> $out"
  curl -fsS --max-time $((DURATION + 10)) "http://127.0.0.1:$lport/debug/pprof/profile?seconds=$DURATION" -o "$out/cpu.pb.gz" || true
  curl -fsS --max-time 10 "http://127.0.0.1:$lport/debug/pprof/heap" -o "$out/heap.pb.gz" || true
  curl -fsS --max-time 10 "http://127.0.0.1:$lport/debug/pprof/goroutine?debug=2" -o "$out/goroutine.txt" || true
  curl -fsS --max-time 10 "http://127.0.0.1:$lport/debug/pprof/mutex?debug=1" -o "$out/mutex.txt" || true
  curl -fsS --max-time 10 "http://127.0.0.1:$lport/debug/pprof/block?debug=1" -o "$out/block.txt" || true
  kill "$pf_pid" 2>/dev/null || true
  wait "$pf_pid" 2>/dev/null || true
}

if [ -n "$WATCH_PROM" ]; then
  echo "watching $WATCH_PROM for p99 breach; stopping after first capture (time-boxed)" >&2
  while true; do
    # Query is intentionally generic; override via PPROF_WATCH_QUERY.
    q="${PPROF_WATCH_QUERY:-histogram_quantile(0.99, sum by (le) (rate(doctor_query_http_duration_seconds_bucket[1m])))}"
    val="$(curl -fsS --max-time 3 "${WATCH_PROM}/api/v1/query?query=$(printf '%s' "$q" | jq -sRr @uri)" 2>/dev/null | jq -r '.data.result[0].value[1] // empty' 2>/dev/null || true)"
    if [ -n "$val" ] && awk -v v="$val" -v t="$THRESHOLD" 'BEGIN{exit !(v>t)}'; then
      echo "p99/probe $val exceeded threshold $THRESHOLD; capturing" >&2
      break
    fi
    sleep 5
  done
fi

if [ "$ALL" = "1" ]; then
  for entry in "${TARGETS[@]}"; do
    IFS='|' read -r name ns kind target rport lport req notes <<< "$entry"
    if [ "$name" = "doctor-query" ] || [ "$name" = "doctor-ingest" ] || [ "$name" = "monofs-router" ]; then
      capture_one "$name" "$ns" "$kind" "$target" "$rport" "$lport" "$notes"
    fi
  done
elif [ -n "$SERVICE" ]; then
  found=0
  for entry in "${TARGETS[@]}"; do
    IFS='|' read -r name ns kind target rport lport req notes <<< "$entry"
    if [ "$name" = "$SERVICE" ]; then
      found=1
      capture_one "$name" "$ns" "$kind" "$target" "$rport" "$lport" "$notes"
    fi
  done
  if [ "$found" != "1" ]; then echo "unknown service: $SERVICE" >&2; exit 2; fi
else
  echo "specify --service NAME or --all-available" >&2; exit 2
fi
echo "pprof artifacts: $RUN_DIR"
