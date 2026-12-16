import crypto from "k6/crypto";
import { config } from "./config.js";

function randomHex(bytes) {
  const view = new Uint8Array(crypto.randomBytes(bytes));
  // avoid all-zero IDs
  let nonZero = false;
  for (let i = 0; i < view.length; i += 1) {
    if (view[i] !== 0) {
      nonZero = true;
      break;
    }
  }
  if (!nonZero) view[0] = 1;
  let out = "";
  for (let i = 0; i < view.length; i += 1) out += view[i].toString(16).padStart(2, "0");
  return out;
}

export function newTraceParent(sampled = true) {
  const traceId = randomHex(16);
  const spanId = randomHex(8);
  return {
    traceId,
    spanId,
    sampled,
    header: `00-${traceId}-${spanId}-${sampled ? "01" : "00"}`,
  };
}

export function shouldSample() {
  if (config.sampleRate >= 1) return true;
  if (config.sampleRate <= 0) return false;
  return Math.random() < config.sampleRate;
}

export function traceHeaders(endpoint, extra = {}) {
  const sampled = shouldSample();
  const trace = newTraceParent(sampled);
  const baggage = `k6.run_id=${config.runId},k6.scenario=${config.scenario},k6.endpoint=${endpoint}`;
  return {
    trace,
    headers: {
      traceparent: trace.header,
      baggage,
      "X-K6-Run-Id": config.runId,
      "X-K6-Scenario": config.scenario,
      ...extra,
    },
  };
}

export function doctorTraceUrl(traceId) {
  return `${config.urls.doctor}/#/traces?trace_id=${encodeURIComponent(traceId)}`;
}

// Rate-limit SLOW_TRACE lines per VU (k6 console logger is globally synchronized).
const slowTimestamps = [];

export function emitSlowTrace(payload) {
  const now = Date.now();
  while (slowTimestamps.length && now - slowTimestamps[0] > 1000) slowTimestamps.shift();
  if (slowTimestamps.length >= 5) return false;
  slowTimestamps.push(now);
  const record = {
    timestamp: new Date(now).toISOString(),
    run_id: config.runId,
    scenario: config.scenario,
    profile: config.profile,
    ...payload,
    doctor_url: payload.trace_id ? doctorTraceUrl(payload.trace_id) : undefined,
  };
  console.log(`SLOW_TRACE ${JSON.stringify(record)}`);
  return true;
}
