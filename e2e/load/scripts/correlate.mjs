#!/usr/bin/env node
/**
 * Correlate a k6 run directory with Prometheus resource/service metrics and
 * Doctor trace waterfalls, emitting bottleneck-report.md.
 *
 * Usage:
 *   node e2e/load/scripts/correlate.mjs --run e2e/load/results/<run> \
 *     [--prom-url http://127.0.0.1:39091] [--doctor-url http://doctor.strata.local] \
 *     [--out <run>/bottleneck-report.md] [--top 10]
 */
import fs from "node:fs";
import path from "node:path";
import { buildAuth, buildUrls } from "../../lib/env.mjs";

const args = process.argv.slice(2);
function arg(name, fallback = "") {
  const idx = args.indexOf(`--${name}`);
  return idx >= 0 ? args[idx + 1] : fallback;
}
const runDir = path.resolve(arg("run", ""));
if (!runDir || !fs.existsSync(runDir)) {
  console.error("usage: correlate.mjs --run <run-dir> [--prom-url URL] [--doctor-url URL] [--out FILE] [--top N]");
  process.exit(2);
}
const { urls } = buildUrls();
const auth = buildAuth();
const promUrl = (arg("prom-url") || process.env.STRATA_LOAD_PROM_URL || urls.prometheus).replace(/\/+$/, "");
const promUser = arg("prom-user", process.env.STRATA_LOAD_PROM_USER || auth.tokens.prometheusUser || "admin");
const promPass = arg("prom-pass", process.env.STRATA_LOAD_PROM_PASS || auth.tokens.prometheusPassword || "");
const doctorUrl = (arg("doctor-url") || process.env.STRATA_LOAD_DOCTOR_URL || urls.doctor).replace(/\/+$/, "");
const doctorToken = arg("doctor-token", process.env.DOCTOR_BREAK_GLASS_TOKEN || auth.tokens.doctor || "");
const tenant = arg("tenant", process.env.STRATA_LOAD_TENANT || "default");
const outPath = path.resolve(arg("out", path.join(runDir, "bottleneck-report.md")));
const topN = Number(arg("top", "10"));

const readJson = (file, fallback = null) => {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return fallback; }
};
const summary = readJson(path.join(runDir, "summary.json"), {});
const metadata = readJson(path.join(runDir, "run-metadata.json"), {});
const slowTraces = fs.existsSync(path.join(runDir, "slow-traces.ndjson"))
  ? fs.readFileSync(path.join(runDir, "slow-traces.ndjson"), "utf8").split(/\r?\n/).filter(Boolean).map((line) => {
      try { return JSON.parse(line); } catch { return null; }
    }).filter(Boolean)
  : [];
const scenario = metadata.scenario || summary.scenario || path.basename(runDir);
const profile = metadata.profile || summary.profile || "unknown";
const start = metadata.start || summary.generatedAt || new Date().toISOString();
const end = metadata.end || summary.generatedAt || new Date().toISOString();
const promHeaders = promUser ? { Authorization: `Basic ${Buffer.from(`${promUser}:${promPass}`).toString("base64")}` } : {};

async function promQueryRange(expr, step = "5s") {
  const startSec = Math.floor(new Date(start).getTime() / 1000);
  const endSec = Math.max(startSec + 5, Math.floor(new Date(end).getTime() / 1000));
  const url = `${promUrl}/api/v1/query_range?query=${encodeURIComponent(expr)}&start=${startSec}&end=${endSec}&step=${step}`;
  try {
    const res = await fetch(url, { headers: promHeaders });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch { /* ignore */ }
    if (!res.ok || json?.status !== "success") return { expr, status: `error ${res.status}`, series: 0, values: [] };
    const result = json.data?.result || [];
    const vals = [];
    for (const series of result) {
      for (const pt of series.values || []) vals.push(Number(pt[1]));
    }
    const finite = vals.filter((n) => Number.isFinite(n));
    return {
      expr,
      status: result.length ? "ok" : "no-data",
      series: result.length,
      min: finite.length ? Math.min(...finite) : null,
      max: finite.length ? Math.max(...finite) : null,
      last: finite.length ? finite[finite.length - 1] : null,
      values: finite,
    };
  } catch (err) {
    return { expr, status: `unreachable: ${err.message}`, series: 0, values: [] };
  }
}

const resourceQueries = [
  ["pod CPU throttling (container_cpu_cfs_throttled_seconds_total)", "sum by (pod) (rate(container_cpu_cfs_throttled_seconds_total{namespace=\"strata\"}[1m]))"],
  ["pod memory working set", "sum by (pod) (container_memory_working_set_bytes{namespace=\"strata\"})"],
  ["pod restarts", "sum by (pod) (kube_pod_container_status_restarts_total{namespace=\"strata\"})"],
  ["Go goroutines", "sum(go_goroutines{namespace=\"strata\"})"],
  ["process resident memory", "sum(process_resident_memory_bytes{namespace=\"strata\"})"],
  ["doctor query HTTP p99", "histogram_quantile(0.99, sum by (le) (rate(doctor_query_http_duration_seconds_bucket[1m])))"],
  ["monofs server op p99", "histogram_quantile(0.99, sum by (le) (rate(monofs_server_op_duration_seconds_bucket[1m])))"],
  ["monofs router gRPC p99", "histogram_quantile(0.99, sum by (le) (rate(monofs_router_grpc_duration_seconds_bucket[1m])))"],
  ["kvs read p99", "histogram_quantile(0.99, sum by (le) (rate(kvs_read_duration_seconds_bucket[1m])))"],
  ["doctor ingest accepted", "sum(rate(doctor_ingest_records_accepted[1m]))"],
  ["OTel collector queue size", "max(otelcol_exporter_queue_size)"],
  ["OTel collector send failures", "sum(rate(otelcol_exporter_send_failed_spans[1m]))"],
];
const k6Testid = metadata.testid || summary.testid || metadata.runId || summary.runId || "";
if (k6Testid) {
  const safe = String(k6Testid).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  resourceQueries.push(
    ["k6 endpoint p99 (remote-write)", `max(k6_endpoint_duration_p99{testid="${safe}"})`],
    ["k6 endpoint p95 (remote-write)", `max(k6_endpoint_duration_p95{testid="${safe}"})`],
    ["k6 HTTP failed rate (remote-write)", `sum(k6_http_req_failed_rate{testid="${safe}"})`],
  );
}
const promResults = [];
for (const [name, expr] of resourceQueries) {
  promResults.push({ name, ...(await promQueryRange(expr)) });
}

async function doctorFetch(pathname) {
  const res = await fetch(`${doctorUrl}${pathname}`, {
    headers: { Authorization: `Bearer ${doctorToken}`, Accept: "application/json" },
  });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch { /* ignore */ }
  return { status: res.status, json, text };
}

function analyzeSpans(spans) {
  const byId = new Map(spans.map((s) => [s.span_id, s]));
  const children = new Map();
  for (const s of spans) {
    if (!s.parent_span_id) continue;
    if (!children.has(s.parent_span_id)) children.set(s.parent_span_id, []);
    children.get(s.parent_span_id).push(s);
  }
  const duration = (s) => {
    const a = new Date(s.start_time).getTime();
    const b = new Date(s.end_time).getTime();
    return Number.isFinite(a) && Number.isFinite(b) ? Math.max(0, b - a) : 0;
  };
  const analyzed = spans.map((s) => {
    const dur = duration(s);
    const childDur = (children.get(s.span_id) || []).reduce((sum, c) => sum + duration(c), 0);
    return {
      span_id: s.span_id,
      parent_span_id: s.parent_span_id,
      name: s.name || s.span_name || "(unknown)",
      service: s.service || s.service_name || "(unknown)",
      duration_ms: Math.round(dur * 100) / 100,
      self_ms: Math.round(Math.max(0, dur - childDur) * 100) / 100,
      attributes: s.attributes || {},
    };
  });
  return analyzed.sort((a, b) => b.self_ms - a.self_ms);
}

const traceOutliers = [];
const seenTraceIds = new Set();
for (const entry of slowTraces.slice(0, Math.max(topN * 2, 20))) {
  if (!entry.trace_id || seenTraceIds.has(entry.trace_id)) continue;
  seenTraceIds.add(entry.trace_id);
  const res = await doctorFetch(`/v1/traces/${encodeURIComponent(entry.trace_id)}?tenant=${encodeURIComponent(tenant)}`);
  if (res.status === 200 && Array.isArray(res.json?.spans)) {
    traceOutliers.push({ ...entry, spans: analyzeSpans(res.json.spans), doctor_url: `${doctorUrl}/#/traces?trace_id=${encodeURIComponent(entry.trace_id)}` });
  } else {
    traceOutliers.push({ ...entry, spans: [], doctor_url: `${doctorUrl}/#/traces?trace_id=${encodeURIComponent(entry.trace_id)}`, trace_error: `trace lookup returned ${res.status}` });
  }
  if (traceOutliers.length >= topN) break;
}
let recentSamples = [];
if (!traceOutliers.length) {
  const recent = await doctorFetch(`/v1/traces/recent?tenant=${encodeURIComponent(tenant)}&limit=5`);
  if (recent.status === 200 && Array.isArray(recent.json?.traces)) {
    for (const t of recent.json.traces.slice(0, 3)) {
      const res = await doctorFetch(`/v1/traces/${encodeURIComponent(t.trace_id)}?tenant=${encodeURIComponent(tenant)}`);
      if (res.status === 200 && Array.isArray(res.json?.spans)) {
        recentSamples.push({ trace_id: t.trace_id, service: t.service, spans: analyzeSpans(res.json.spans), doctor_url: `${doctorUrl}/#/traces?trace_id=${encodeURIComponent(t.trace_id)}` });
      }
    }
  }
}

const counts = summary.counts || {};
const failedThresholds = summary.failedThresholds || [];
const md = [];
md.push(`# Bottleneck report — ${scenario} (${profile})`, "");
md.push(`- Generated: ${new Date().toISOString()}`);
md.push(`- Run ID: \`${metadata.runId || summary.runId || "unknown"}\` · testid: \`${metadata.testid || summary.testid || "unknown"}\``);
md.push(`- Window: ${start} → ${end}`);
md.push(`- Loadgen placement: ${metadata.loadgen || "external"} · sample rate: ${metadata.sampleRate ?? summary.sampleRate ?? ""}`);
md.push(`- Summary thresholds: **${summary.passed === false || failedThresholds.length ? "FAIL" : "PASS"}**${failedThresholds.length ? ` — ${failedThresholds.join("; ")}` : ""}`);
md.push(`- k6: checks ${counts.checks_pass ?? "?"} pass / ${counts.checks_fail ?? "?"} fail · endpoint errors ${counts.endpoint_errors_rate ?? "?"} · p95 ${counts.endpoint_duration_p95 ?? "?"}ms · p99 ${counts.endpoint_duration_p99 ?? "?"}ms · iterations ${counts.iterations ?? "?"} · dropped ${counts.dropped_iterations ?? 0}`);
md.push(`- Remote-write enabled: ${metadata.remoteWriteEnabled ? "yes" : "no"} · Prometheus: ${promUrl} · Doctor: ${doctorUrl}`, "");

md.push("## Prometheus correlation window", "");
md.push("| Signal | Status | Series | Min | Max | Last |");
md.push("| --- | --- | ---: | ---: | ---: | ---: |");
const fmt = (n) => (n === null || n === undefined || Number.isNaN(n) ? "" : (Math.abs(n) >= 100 ? n.toFixed(1) : n.toFixed(4)));
for (const r of promResults) {
  md.push(`| ${r.name} | ${r.status} | ${r.series} | ${fmt(r.min)} | ${fmt(r.max)} | ${fmt(r.last)} |`);
}
md.push("");

const describe = (label, items) => {
  if (!items.length) {
    md.push(`${label}: no slow/error traces captured (tail_ms threshold = ${process.env.TAIL_MS || 250}ms; rerun focused with TRACE_SAMPLE_RATE=1 to capture guaranteed outliers).`, "");
    return;
  }
  md.push(`${label}:`, "");
  items.forEach((item, idx) => {
    md.push(`### ${idx + 1}. trace \`${item.trace_id || "recent"}\`${item.endpoint ? ` — ${item.endpoint}` : ""} ${item.status ? `status=${item.status}` : ""}${item.duration_ms ? ` duration=${item.duration_ms}ms` : ""}`);
    md.push(`- Open: ${item.doctor_url}`);
    if (item.trace_error) md.push(`- Trace lookup: ${item.trace_error}`);
    if (item.spans?.length) {
      md.push("", "| Self ms | Duration ms | Service | Span | Parent |", "| ---: | ---: | --- | --- | --- |");
      for (const s of item.spans.slice(0, 8)) md.push(`| ${s.self_ms} | ${s.duration_ms} | ${s.service} | ${s.name} | ${s.parent_span_id || "-"} |`);
      md.push("");
    }
  });
};
md.push("## Top slow/error trace outliers", "");
describe("Outliers", traceOutliers);
if (!traceOutliers.length) {
  md.push("## Recent trace samples (fallback)", "");
  describe("Samples", recentSamples);
}

md.push("## Quick triage", "");
md.push("| Symptom | First check | Next evidence |");
md.push("| --- | --- | --- |");
md.push("| High p99, low service CPU | Downstream span durations, locks, queue waits | pprof mutex/block/goroutine, child spans |");
md.push("| High CPU + throttling | Pod CPU usage vs limits, container_cpu_cfs_throttled_seconds_total | CPU profile, resource limits |");
md.push("| Ingest 429/ResourceExhausted | Doctor ingest buffer/WAL, collector queue | Collector :8888 metrics, rejected metrics |");
md.push("| Client p99 >> server span p95 | Ingress/LB/network, loadgen | k6 http_req timing breakdown, loadgen CPU |");
md.push("| Dropped iterations / no steady RPS | maxVUs too low, loadgen CPU | Raise maxVUs/loadgen resources |");
md.push("");

fs.writeFileSync(outPath, md.join("\n"));
console.log(`Wrote ${outPath}`);
console.log(`Thresholds: ${summary.passed === false || failedThresholds.length ? "FAIL" : "PASS"} · slow traces: ${slowTraces.length} · outliers analyzed: ${traceOutliers.length} · prometheus signals: ${promResults.filter((r) => r.status === "ok").length}/${promResults.length}`);
