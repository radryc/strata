import crypto from "node:crypto";
import { chromium } from "../../ui/node_modules/playwright/index.mjs";
import { establishSession, cookieHeaderForUrl } from "../../ui/lib/auth.mjs";
import { createFixtures } from "../../ui/lib/fixtures.mjs";

export class SkipError extends Error {
  constructor(reason) {
    super(reason);
    this.name = "SkipError";
    this.skipReason = reason;
  }
}

function randomHex(bytes) {
  return crypto.randomBytes(bytes).toString("hex");
}

function newTrace(role) {
  let traceId = randomHex(16);
  while (/^0+$/.test(traceId)) traceId = randomHex(16);
  let spanId = randomHex(8);
  while (/^0+$/.test(spanId)) spanId = randomHex(8);
  return {
    traceId,
    traceparent: `00-${traceId}-${spanId}-01`,
    baggage: `k6.run_id=api-${role},k6.scenario=api-contract`,
  };
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let cookieSessionCache = null;

export async function createApiContext({ config, profile = "full", includeWrites = false, test = null }) {
  const cleanup = [];
  const traceIds = [];
  let cookieHeaders = {};
  let browser = null;

  // Cookie-authenticated apps (Guardian UI APIs, Kestrel OIDC mode) need a real
  // browser storageState. Establish once per process and reuse across tests.
  const needsCookies = !test?.authOnly || test.authOnly !== "token";
  if (needsCookies) {
    if (cookieSessionCache && cookieSessionCache.domain === config.domain) {
      cookieHeaders = cookieSessionCache.headers;
    } else {
      const uiConfig = {
        domain: config.domain,
        urls: config.urls,
        auth: config.auth,
        authApps: ["guardian", "doctor", "kestrel"],
        flags: {},
      };
      try {
        browser = await chromium.launch({ headless: true, executablePath: process.env.STRATA_E2E_CHROMIUM_PATH || undefined });
        const session = await establishSession(browser, uiConfig);
        for (const app of ["guardian", "doctor", "kestrel"]) {
          cookieHeaders[app] = cookieHeaderForUrl(session.storageState, config.urls[app]);
        }
        await browser.close();
        browser = null;
        cookieSessionCache = { domain: config.domain, headers: cookieHeaders };
      } catch (err) {
        if (browser) await browser.close().catch(() => {});
        browser = null;
        throw new Error(`failed to establish cookie session for API tests: ${err.message}`);
      }
    }
  }

  const recordTrace = (traceId) => {
    if (!traceIds.includes(traceId)) traceIds.push(traceId);
  };

  const call = async (app, pathname, opts = {}) => {
    const base = config.urls[app];
    if (!base) throw new SkipError(`app ${app} has no configured URL`);
    const method = (opts.method || "GET").toUpperCase();
    const url = /^https?:\/\//.test(pathname) ? pathname : `${base}${pathname.startsWith("/") ? pathname : `/${pathname}`}`;
    const headers = { Accept: opts.accept || "application/json", ...(opts.headers || {}) };
    const hasHeader = (name) => Object.keys(headers).some((k) => k.toLowerCase() === name.toLowerCase());
    const authMode = opts.auth || "auto";
    const tokens = config.auth.tokens;
    if (authMode !== "none") {
      if (authMode === "raw") {
        // caller provided exact Authorization header
      } else if (authMode === "cookie") {
        if (cookieHeaders[app] && !hasHeader("cookie")) headers.Cookie = cookieHeaders[app];
      } else if (authMode === "token" || authMode === "auto") {
        const useGuardianToken = app === "guardian" && pathname.startsWith("/api/m2m/");
        let token = "";
        if (app === "guardian") token = useGuardianToken ? tokens.guardian : "";
        else if (app === "doctor") token = tokens.doctor;
        else if (app === "monofs") token = tokens.monofs;
        else if (app === "agent") token = tokens.agent;
        else if (app === "atlas" || app === "atlasGateway") token = tokens.atlas;
        else if (app === "lbEdge") token = tokens.lbEdge;
        else if (app === "kestrel") token = tokens.kestrel;
        else if (app === "forge") token = tokens.forge;
        else if (app === "nightwatch") token = tokens.nightwatch;
        if (token && !hasHeader("authorization")) headers.Authorization = `Bearer ${token}`;
        if (app === "guardian" && useGuardianToken && token && !hasHeader("x-guardian-internal-token")) headers["X-Guardian-Internal-Token"] = token;
        if (!token && cookieHeaders[app] && !hasHeader("cookie")) headers.Cookie = cookieHeaders[app];
        if (app === "kestrel" && cookieHeaders[app] && !hasHeader("cookie") && !hasHeader("authorization")) headers.Cookie = cookieHeaders[app];
      }
    }
    if (opts.bearer) {
      headers.Authorization = `Bearer ${opts.bearer}`;
      delete headers.Cookie;
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(method) && opts.sendOrigin !== false && !hasHeader("origin")) {
      headers.Origin = opts.origin || new URL(base).origin;
      if (!hasHeader("referer")) headers.Referer = opts.referer || `${new URL(base).origin}/`;
    }
    const trace = newTrace(test?.suite || "api");
    if (!hasHeader("traceparent")) headers.traceparent = trace.traceparent;
    if (!hasHeader("baggage")) headers.baggage = trace.baggage;
    if (!hasHeader("x-k6-run-id")) headers["X-K6-Run-Id"] = `api-${test?.suite || "api"}`;
    if (!hasHeader("x-k6-scenario")) headers["X-K6-Scenario"] = `api-${test?.suite || "api"}`;
    recordTrace(trace.traceId);
    let body;
    if (opts.data !== undefined) {
      if (typeof opts.data === "string" || opts.data instanceof URLSearchParams || opts.data instanceof FormData) body = opts.data;
      else {
        body = JSON.stringify(opts.data);
        if (!hasHeader("content-type")) headers["Content-Type"] = "application/json";
      }
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), opts.timeout || 15000);
    let res;
    try {
      res = await fetch(url, { method, headers, body, redirect: opts.redirect || "manual", signal: controller.signal });
    } catch (err) {
      if (err?.name === "AbortError") {
        throw new Error(`API timeout after ${opts.timeout || 15000}ms: ${method} ${app} ${pathname}`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
    const responseHeaders = Object.fromEntries(res.headers.entries());
    return { status: res.status, headers: responseHeaders, json, text, url, traceId: trace.traceId, method, path: pathname, app };
  };

  const ctx = {
    config,
    profile,
    includeWrites,
    traceIds,
    notes: {},
    note(key, value) { ctx.notes[key] = value; },
    skip(reason) { throw new SkipError(reason); },
    defer(fn) { cleanup.push(fn); },
    async poll(fn, { timeoutMs = 15000, intervalMs = 400, label = "condition" } = {}) {
      const deadline = Date.now() + timeoutMs;
      let interval = intervalMs;
      let lastError = null;
      while (Date.now() < deadline) {
        try {
          const value = await fn();
          if (value) return value;
          lastError = null;
        } catch (err) {
          lastError = err;
        }
        await sleep(Math.min(interval, Math.max(50, deadline - Date.now())));
        interval = Math.min(2000, Math.round(interval * 1.35));
      }
      throw new Error(`timed out waiting for ${label} after ${timeoutMs}ms${lastError ? `: ${lastError.message}` : ""}`);
    },
    api: call,
    apiRequest: call,
    async expectStatus(res, expected, label = "request") {
      const list = Array.isArray(expected) ? expected : [expected];
      if (!list.includes(res.status)) {
        throw new Error(`${label} ${res.method} ${res.path} returned ${res.status} (expected ${list.join("/")}): ${res.text.slice(0, 240)}`);
      }
      return res;
    },
    async apiJson(app, pathname, expected = [200], opts = {}) {
      const res = await call(app, pathname, opts);
      await ctx.expectStatus(res, expected, "apiJson");
      if (res.json === null && !opts.allowEmpty) throw new Error(`${app} ${pathname} did not return JSON: ${res.text.slice(0, 200)}`);
      return res;
    },
    assert(condition, message) {
      if (!condition) throw new Error(message);
    },
    equal(actual, expected, message) {
      if (actual !== expected) throw new Error(`${message}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
    },
    async cleanupAll() {
      const errors = [];
      for (const fn of cleanup.reverse()) {
        try { await fn(); } catch (err) { errors.push(err?.message || String(err)); }
      }
      return errors;
    },
  };
  ctx.fixtures = createFixtures(ctx);
  ctx.tenant = ctx.fixtures.tenant;
  ctx.partition = ctx.fixtures.partition;
  ctx.prefix = ctx.fixtures.prefix;
  return ctx;
}
