import http from "k6/http";
import { check } from "k6";
import { Trend, Rate, Counter } from "k6/metrics";
import { config } from "./config.js";
import { authHeaders } from "./auth.js";
import { traceHeaders, emitSlowTrace } from "./otel.js";

export const endpointDuration = new Trend("endpoint_duration", true);
export const endpointErrors = new Rate("endpoint_errors");
export const endpointChecks = new Counter("endpoint_checks");
export const slowTraces = new Counter("slow_traces_emitted");

/**
 * Send one traced request, record endpoint_duration/endpoint_errors, run
 * status/body checks, and emit a rate-capped SLOW_TRACE line for tail/error
 * responses. `endpoint` and `service` are low-cardinality tags; trace IDs are
 * never attached to Prometheus labels.
 */
export function request(method, service, path, options = {}) {
  const endpoint = options.endpoint || `${service}:${path.split("?")[0]}`;
  const tags = {
    service,
    endpoint,
    method,
    scenario: config.scenario,
    profile: config.profile,
    testid: config.testid,
  };
  const traced = traceHeaders(endpoint);
  const headers = {
    ...(options.authNone ? {} : authHeaders(service, options)),
    ...traced.headers,
    ...(options.headers || {}),
  };
  if (options.bearer) headers.Authorization = `Bearer ${options.bearer}`;
  let body;
  if (options.body !== undefined) {
    if (typeof options.body === "string") body = options.body;
    else {
      body = JSON.stringify(options.body);
      if (!headers["Content-Type"]) headers["Content-Type"] = "application/json";
    }
  }
  const url = `${config.urls[service]}${path}`;
  const res = http.request(method, url, body, {
    headers,
    tags,
    timeout: options.timeout || config.requestTimeout,
    redirects: 0,
  });
  const duration = res.timings.duration;
  const expectedStatuses = options.expectedStatuses || [200];
  const okStatus = expectedStatuses.includes(res.status);
  let okBody = true;
  let bodyNote = "";
  if (options.check) {
    try {
      const result = options.check(res);
      if (result !== true) {
        okBody = false;
        bodyNote = typeof result === "string" ? result : "body check failed";
      }
    } catch (err) {
      okBody = false;
      bodyNote = String(err && err.message ? err.message : err);
    }
  }
  const tagsForMetric = { service, endpoint, method, scenario: config.scenario, status: String(res.status) };
  endpointDuration.add(duration, tagsForMetric);
  endpointErrors.add(okStatus && okBody ? 0 : 1, tagsForMetric);
  endpointChecks.add(1, tagsForMetric);
  check(res, {
    [`${endpoint} status in ${expectedStatuses.join("/")}`]: () => okStatus,
    [`${endpoint} body valid`]: () => okBody,
  }, tags);
  if (!okStatus || !okBody || duration > config.tailMs || res.status >= 500 || res.status === 429) {
    const emitted = emitSlowTrace({
      endpoint,
      service,
      method,
      status: res.status,
      duration_ms: Math.round(duration * 100) / 100,
      trace_id: traced.trace.traceId,
      sampled: traced.trace.sampled,
      error: !okStatus ? `unexpected status ${res.status}` : !okBody ? bodyNote : undefined,
      bytes: res.body ? res.body.length : 0,
    });
    if (emitted) slowTraces.add(1);
  }
  return res;
}

export function get(service, path, options = {}) {
  return request("GET", service, path, options);
}

export function post(service, path, body, options = {}) {
  return request("POST", service, path, { ...options, body, expectedStatuses: options.expectedStatuses || [200, 201, 202] });
}

export function checkOk(res) {
  if (!res || !res.body) return "empty body";
  try {
    JSON.parse(res.body);
    return true;
  } catch {
    return "response is not JSON";
  }
}
