#!/usr/bin/env node
/**
 * L3 observability trace-propagation canary (make e2e-otel).
 *
 * Injects a unique W3C traceparent into representative requests, polls Doctor
 * trace lookup until spans arrive, asserts parent/child trace continuity, and
 * verifies Grafana Doctor Traces + Prometheus datasource reachability.
 */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { chromium } from "../ui/node_modules/playwright/index.mjs";
import { establishSession, cookieHeaderForUrl } from "../ui/lib/auth.mjs";
import { buildAuth, buildUrls, tokenStatus } from "../lib/env.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const args = process.argv.slice(2);
const timeoutIdx = args.indexOf("--timeout");
const timeoutSec = Number(timeoutIdx >= 0 ? args[timeoutIdx + 1] : process.env.STRATA_OTEL_TIMEOUT || 20);
const outIdx = args.indexOf("--out");
const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const outDir = path.resolve(outIdx >= 0 ? args[outIdx + 1] : path.join("/tmp", "strata-e2e-otel", stamp));

const matrix = parse(fs.readFileSync(path.join(HERE, "trace-matrix.yaml"), "utf8"));
const domain = process.env.STRATA_E2E_DOMAIN || "strata.local";
const { urls } = buildUrls(domain);
const auth = buildAuth();
const { tokens } = auth;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function hex(bytes) {
  let value = crypto.randomBytes(bytes).toString("hex");
  while (/^0+$/.test(value)) value = crypto.randomBytes(bytes).toString("hex");
  return value;
}

const cookies = {};
const browser = await chromium.launch({ headless: true, executablePath: process.env.STRATA_E2E_CHROMIUM_PATH || undefined });
try {
  const session = await establishSession(browser, {
    domain,
    urls,
    auth,
    authApps: ["guardian", "doctor", "kestrel"],
    flags: {},
  });
  for (const app of ["guardian", "doctor", "kestrel"]) cookies[app] = cookieHeaderForUrl(session.storageState, urls[app]);
} finally {
  await browser.close().catch(() => {});
}

function authHeaders(app, mode) {
  const headers = { Accept: "application/json" };
  if (mode === "cookie") {
    if (cookies[app]) headers.Cookie = cookies[app];
  } else if (mode === "token") {
    const map = { doctor: tokens.doctor, agent: tokens.agent, atlas: tokens.atlas, monofs: tokens.monofs, lbEdge: tokens.lbEdge, guardian: tokens.guardian };
    if (map[app]) headers.Authorization = `Bearer ${map[app]}`;
  }
  return headers;
}

async function probe(entry, knownGap = false) {
  const traceId = hex(16);
  const spanId = hex(8);
  const traceparent = `00-${traceId}-${spanId}-01`;
  const baggage = `k6.run_id=otel-canary,k6.scenario=${entry.id}`;
  const base = urls[entry.app];
  if (!base) return { ...entry, knownGap, status: "skipped", error: "app URL not configured" };
  const headers = {
    ...authHeaders(entry.app, entry.auth),
    traceparent,
    baggage,
    "X-K6-Run-Id": "otel-canary",
    "X-K6-Scenario": entry.id,
  };
  let resStatus = 0;
  let error = "";
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    const res = await fetch(`${base}${entry.path}`, { method: entry.method || "GET", headers, redirect: "manual", signal: controller.signal });
    clearTimeout(timer);
    resStatus = res.status;
    await res.text().catch(() => "");
  } catch (err) {
    error = err.message;
  }
  return {
    ...entry,
    knownGap,
    traceId,
    spanId,
    traceparent,
    requestStatus: resStatus,
    requestError: error,
    doctorUrl: `${urls.doctor}/#/traces?trace_id=${encodeURIComponent(traceId)}`,
    status: "pending",
    spans: [],
    warnings: [],
  };
}

async function fetchTrace(traceId) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const res = await fetch(`${urls.doctor}/v1/traces/${encodeURIComponent(traceId)}?tenant=default`, {
      headers: { Authorization: `Bearer ${tokens.doctor}`, Accept: "application/json" },
      signal: controller.signal,
    });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch { /* not found/plain */ }
    return { status: res.status, json, text };
  } finally {
    clearTimeout(timer);
  }
}

const requiredProbes = await Promise.all((matrix.required || []).map((e) => probe(e, false)));
const gapProbes = await Promise.all((matrix.knownGaps || []).map((e) => probe(e, true)));
const all = [...requiredProbes, ...gapProbes];

const deadline = Date.now() + timeoutSec * 1000;
while (Date.now() < deadline) {
  let pending = 0;
  for (const p of all) {
    if (p.status !== "pending") continue;
    if (p.requestStatus === 0 || p.requestError) {
      pending += 1;
      continue;
    }
    const trace = await fetchTrace(p.traceId);
    if (trace.status === 200 && Array.isArray(trace.json?.spans) && trace.json.spans.length) {
      p.spans = trace.json.spans;
      p.traceStatus = trace.status;
      p.status = "found";
    } else {
      pending += 1;
    }
  }
  if (!pending) break;
  await sleep(1500);
}

const OPTIONAL_SURFACES = {
  agent: ["STRATA_E2E_AGENT_URL", "STRATA_LOAD_AGENT_URL"],
  lbEdge: ["STRATA_E2E_LB_URL", "STRATA_E2E_LB_EDGE_URL", "STRATA_LOAD_LB_URL"],
};
for (const p of requiredProbes) {
  if (p.status === "pending") {
    const explicit = (OPTIONAL_SURFACES[p.app] || []).some((name) => process.env[name]);
    if ((p.requestStatus === 0 || p.requestError) && OPTIONAL_SURFACES[p.app] && !explicit) {
      p.status = "skipped";
      p.error = `optional surface ${p.app} not exposed on default ingress (set ${OPTIONAL_SURFACES[p.app][0]} or port-forward)`;
      continue;
    }
    p.status = "failed";
    p.error = p.requestError || `trace ${p.traceId} not present in Doctor after ${timeoutSec}s (request status ${p.requestStatus})`;
    continue;
  }
  if (p.requestStatus >= 400) {
    p.status = "failed";
    p.error = `probe request returned HTTP ${p.requestStatus}`;
    continue;
  }
  const parentMatch = p.spans.some((s) => s.parent_span_id === p.spanId && s.trace_id === p.traceId);
  const serviceMatch = (p.expectServices || []).every((needle) => p.spans.some((s) => String(s.service || "").includes(needle)));
  const downstream = (p.expectDownstream || []).every((needle) =>
    p.spans.some((s) => String(s.service || "").includes(needle) || String(s.name || "").includes(needle)),
  );
  const runAttr = p.spans.some((s) => s.attributes?.["k6.run_id"] === "otel-canary" || s.attributes?.k6_run_id === "otel-canary");
  if (!runAttr) p.warnings.push("k6.run_id span attribute absent (baggage/header-to-span-attribute processor not deployed; correlate by trace_id/time window)");
  if (!parentMatch) {
    p.error = `no span under trace ${p.traceId} has parent_span_id=${p.spanId} (root spans: ${p.spans.slice(0, 3).map((s) => `${s.service}:${s.name}:parent=${s.parent_span_id}`).join(", ")})`;
    p.status = "failed";
  } else if (!serviceMatch) {
    p.error = `expected service span(s) ${p.expectServices.join(",")} missing`;
    p.status = "failed";
  } else if (!downstream) {
    p.error = `expected downstream hop span(s) ${p.expectDownstream.join(",")} missing`;
    p.status = "failed";
  } else {
    p.status = "passed";
  }
}

for (const p of gapProbes) {
  if (p.status === "found") {
    p.status = "passed";
    p.note = "known gap now emits spans; remove from knownGaps";
  } else if (p.requestStatus === 0 || p.requestError) {
    p.status = "skipped";
    p.error = p.requestError || "app unreachable";
  } else {
    p.status = "knownGap";
    p.error = p.reason;
  }
}

// Malformed and unsampled traceparent behavior.
const malformedTraceparent = "not-a-valid-traceparent";
let malformedStatus = 0;
let malformedOk = false;
try {
  const res = await fetch(`${urls.doctor}/api/v1/query?query=vector(1)&tenant=default`, {
    headers: { Authorization: `Bearer ${tokens.doctor}`, traceparent: malformedTraceparent, Accept: "application/json" },
  });
  malformedStatus = res.status;
  await res.text().catch(() => {});
  malformedOk = res.status === 200;
} catch {
  malformedOk = false;
}
const unsampledTraceId = hex(16);
const unsampledSpanId = hex(8);
try {
  const res = await fetch(`${urls.doctor}/api/v1/query?query=vector(1)&tenant=default`, {
    headers: { Authorization: `Bearer ${tokens.doctor}`, traceparent: `00-${unsampledTraceId}-${unsampledSpanId}-00`, Accept: "application/json" },
  });
  await res.text().catch(() => {});
} catch { /* ignore */ }
await sleep(1500);
const unsampled = await fetchTrace(unsampledTraceId);
const unsampledResult = {
  traceId: unsampledTraceId,
  status: unsampled.status,
  spans: unsampled.json?.spans?.length || 0,
  ok: unsampled.status === 404 || unsampled.json?.spans?.length === 0 || !unsampled.json?.spans,
};

// Grafana / Prometheus reachability checks.
const checks = [];
async function check(name, fn) {
  try {
    const detail = await fn();
    checks.push({ name, ok: true, detail });
  } catch (err) {
    checks.push({ name, ok: false, error: err.message });
  }
}
const basic = (user, pass) => `Basic ${Buffer.from(`${user}:${pass}`).toString("base64")}`;
await check("prometheus-query", async () => {
  const res = await fetch(`${urls.prometheus}/api/v1/query?query=up`, { headers: { Authorization: basic(tokens.prometheusUser, tokens.prometheusPassword) } });
  if (res.status !== 200) throw new Error(`Prometheus query returned ${res.status}`);
  const json = await res.json();
  if (json.status !== "success") throw new Error("Prometheus query not success");
  return `${json.data?.result?.length || 0} series`;
});
await check("grafana-health", async () => {
  const res = await fetch(`${urls.grafana}/api/health`);
  if (res.status !== 200) throw new Error(`Grafana health returned ${res.status}`);
  const json = await res.json();
  return json.database || "ok";
});
await check("grafana-doctor-datasources", async () => {
  const res = await fetch(`${urls.grafana}/api/datasources`, { headers: { Authorization: basic(tokens.grafanaUser, tokens.grafanaPassword) } });
  if (res.status !== 200) throw new Error(`Grafana datasources returned ${res.status}`);
  const list = await res.json();
  const required = ["doctor-metrics", "doctor-logs", "doctor-traces", "doctor-alerts"];
  const found = new Map(list.map((d) => [d.uid || d.name, d.type]));
  const missing = required.filter((uid) => !found.has(uid) && ![...found.values()].length);
  const uids = list.map((d) => `${d.type}:${d.uid}`);
  for (const uid of required) {
    if (!list.some((d) => d.uid === uid || String(d.name || "").toLowerCase().includes(uid.replace("doctor-", "doctor ")))) {
      throw new Error(`Grafana datasource ${uid} missing (present: ${uids.join(", ")})`);
    }
  }
  const hasPrometheus = list.some((d) => d.type === "prometheus");
  return `datasources=${list.length} prometheus=${hasPrometheus}`;
});

const requiredFailed = requiredProbes.filter((p) => p.status === "failed");
const checkFailed = checks.filter((c) => !c.ok);
const warnings = [
  ...requiredProbes.flatMap((p) => p.warnings.map((w) => `${p.id}: ${w}`)),
  ...gapProbes.filter((p) => p.status === "knownGap").map((p) => `${p.id}: ${p.error}`),
];
if (!malformedOk) warnings.push(`malformed traceparent probe returned ${malformedStatus}`);
if (!unsampledResult.ok) warnings.push(`unsampled traceparent stored ${unsampledResult.spans} spans (expected none)`);

const missingTokens = Object.entries(tokenStatus(auth)).filter(([, ok]) => !ok).map(([k]) => k);
const report = {
  generatedAt: new Date().toISOString(),
  domain,
  timeoutSec,
  counts: {
    requiredPassed: requiredProbes.filter((p) => p.status === "passed").length,
    requiredSkipped: requiredProbes.filter((p) => p.status === "skipped").length,
    requiredFailed: requiredFailed.length,
    knownGaps: gapProbes.filter((p) => p.status === "knownGap").length,
    gapFixed: gapProbes.filter((p) => p.status === "passed").length,
    checksFailed: checkFailed.length,
  },
  missingTokens,
  required: requiredProbes.map((p) => ({ id: p.id, status: p.status, traceId: p.traceId, traceparent: p.traceparent, spanId: p.spanId, doctorUrl: p.doctorUrl, requestStatus: p.requestStatus, spans: p.spans.map((s) => ({ service: s.service, name: s.name, span_id: s.span_id, parent_span_id: s.parent_span_id })), warnings: p.warnings, error: p.error })),
  knownGaps: gapProbes.map((p) => ({ id: p.id, status: p.status, traceId: p.traceId, requestStatus: p.requestStatus, spans: p.spans.length, error: p.error, note: p.note })),
  malformedTraceparent: { header: malformedTraceparent, status: malformedStatus, ok: malformedOk },
  unsampledTraceparent: unsampledResult,
  checks,
};
fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(path.join(outDir, "report.json"), JSON.stringify(report, null, 2));
const md = [
  "# Strata OTel trace-propagation canary",
  "",
  `Generated: ${report.generatedAt}`,
  "",
  `- Required probes: **${report.counts.requiredPassed} passed, ${report.counts.requiredSkipped} skipped, ${report.counts.requiredFailed} failed**`,
  `- Known gaps: **${report.counts.knownGaps}** (${gapProbes.filter((p) => p.status === "knownGap").map((p) => p.id).join(", ") || "none"})`,
  `- Grafana/Prometheus checks failed: **${report.counts.checksFailed}**`,
  "",
  "## Required probes",
  "",
  "| Probe | Status | Trace | Request | Spans |",
  "| --- | --- | --- | --- | --- |",
  ...requiredProbes.map((p) => `| ${p.id} | ${p.status} | [${p.traceId}](${p.doctorUrl}) | ${p.requestStatus} | ${p.spans.length} |`),
  "",
  "## Known gaps",
  "",
  ...(gapProbes.length ? gapProbes.map((p) => `- **${p.id}**: ${p.status}${p.error ? ` — ${p.error}` : ""}`) : ["- none"]),
  "",
  "## Checks",
  "",
  ...checks.map((c) => `- ${c.ok ? "PASS" : "FAIL"} ${c.name}${c.detail ? `: ${c.detail}` : c.error ? `: ${c.error}` : ""}`),
  "",
  "## Warnings",
  "",
  ...(warnings.length ? warnings.map((w) => `- ${w}`) : ["- none"]),
  "",
].join("\n");
fs.writeFileSync(path.join(outDir, "report.md"), md);

console.log(`Strata OTel canary — ${report.generatedAt}`);
console.log(`Required: ${report.counts.requiredPassed} passed, ${report.counts.requiredSkipped} skipped, ${report.counts.requiredFailed} failed`);
for (const p of requiredProbes) console.log(`  ${p.status === "passed" ? "✓" : p.status === "skipped" ? "○" : "✗"} ${p.id}: ${p.status}${p.error ? ` — ${p.error}` : ""}${p.status === "passed" ? ` (${p.spans.length} spans, ${p.doctorUrl})` : ""}`);
for (const p of gapProbes) console.log(`  ${p.status === "passed" ? "✓" : "○"} ${p.id}: ${p.status}${p.error ? ` — ${p.error}` : ""}`);
for (const c of checks) console.log(`  ${c.ok ? "✓" : "✗"} check ${c.name}${c.ok ? "" : `: ${c.error}`}`);
if (warnings.length) console.log(`Warnings:\n  - ${warnings.join("\n  - ")}`);
console.log(`Report: ${outDir}/report.json`);
process.exit(requiredFailed.length || checkFailed.length ? 1 : 0);
