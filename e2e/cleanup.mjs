#!/usr/bin/env node
/**
 * Best-effort sweep of e2e-* fixtures left behind by interrupted runs.
 * Never deletes non-e2e resources. Usage:
 *   node e2e/cleanup.mjs [--dry-run]
 */
import { chromium } from "./ui/node_modules/playwright/index.mjs";
import { establishSession, cookieHeaderForUrl } from "./ui/lib/auth.mjs";
import { buildAuth, buildUrls } from "./lib/env.mjs";

const dryRun = process.argv.includes("--dry-run");
const domain = process.env.STRATA_E2E_DOMAIN || "strata.local";
const { urls } = buildUrls(domain);
const auth = buildAuth();
const tokens = auth.tokens;
const tenant = process.env.STRATA_E2E_TENANT || "default";
const deleted = [];
const errors = [];

async function call(app, pathname, opts = {}) {
  const base = urls[app];
  if (!base) return { status: 0, text: "", json: null };
  const method = (opts.method || "GET").toUpperCase();
  const headers = { Accept: "application/json", ...(opts.headers || {}) };
  if (opts.token && !headers.Authorization) headers.Authorization = `Bearer ${opts.token}`;
  if (opts.cookie && !headers.Cookie) headers.Cookie = opts.cookie;
  if (method !== "GET" && !headers.Origin) {
    headers.Origin = new URL(base).origin;
    headers.Referer = `${new URL(base).origin}/`;
  }
  let body;
  if (opts.data !== undefined) {
    body = JSON.stringify(opts.data);
    if (!headers["Content-Type"]) headers["Content-Type"] = "application/json";
  }
  let res;
  try {
    res = await fetch(`${base}${pathname}`, { method, headers, body, redirect: "manual" });
  } catch (err) {
    return { status: 0, text: err.message, json: null };
  }
  const text = await res.text();
  let json = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* ignore */ }
  return { status: res.status, text, json };
}

async function del(app, pathname, label, opts = {}) {
  if (dryRun) {
    deleted.push(`${label} (dry-run)`);
    return;
  }
  const res = await call(app, pathname, { ...opts, method: "DELETE" });
  if (res.status >= 200 && res.status < 300) deleted.push(label);
  else errors.push(`${label}: DELETE ${pathname} -> ${res.status} ${res.text.slice(0, 120)}`);
}

// Establish Guardian/Kestrel OIDC cookies once.
let cookieHeaders = {};
try {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.STRATA_E2E_CHROMIUM_PATH || undefined });
  try {
    const session = await establishSession(browser, { domain, urls, auth, authApps: ["guardian", "doctor", "kestrel"], flags: {} });
    for (const app of ["guardian", "doctor", "kestrel"]) cookieHeaders[app] = cookieHeaderForUrl(session.storageState, urls[app]);
  } finally {
    await browser.close().catch(() => {});
  }
} catch (err) {
  errors.push(`cookie session unavailable: ${err.message}`);
}

const doctorOpts = { token: tokens.doctor };
// Discover accessible partitions for Doctor cleanup.
let partitions = [process.env.STRATA_E2E_PARTITION || "doctor", "default"];
try {
  const cfg = await call("doctor", "/v1/ui/config", doctorOpts);
  if (Array.isArray(cfg.json?.accessible_partitions)) partitions = [...new Set([...partitions, ...cfg.json.accessible_partitions])];
} catch { /* ignore */ }

for (const p of partitions) {
  const q = `?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`;
  // Alert rules groups.
  const rules = await call("doctor", `/v1/alerts/rules${q}`, doctorOpts);
  for (const g of rules.json?.groups || []) {
    const name = g.group || g.name;
    if (name && name.startsWith("e2e-")) {
      await del("doctor", `/v1/alerts/rules/${encodeURIComponent(tenant)}/${encodeURIComponent(p)}/${encodeURIComponent(name)}`, `doctor rule group ${p}/${name}`, doctorOpts);
    }
  }
  // SLOs.
  const slos = await call("doctor", `/v1/slos${q}`, doctorOpts);
  for (const r of slos.json?.slos || []) {
    const slo = r.slo || r;
    const id = slo.id;
    if (id && id.startsWith("e2e-")) {
      await del("doctor", `/v1/slos/${encodeURIComponent(id)}${q}`, `doctor SLO ${id}`, doctorOpts);
    }
  }
  // Alert sets.
  const sets = await call("doctor", `/v1/alert-sets${q}`, doctorOpts);
  for (const s of sets.json?.sets || []) {
    const name = s.name;
    if (name && name.startsWith("e2e-")) {
      await del("doctor", `/v1/alert-sets/${encodeURIComponent(name)}${q}`, `doctor alert set ${name}`, doctorOpts);
    }
  }
  // Silences with e2e comments.
  const silences = await call("doctor", `/v1/alerts/silences${q}`, doctorOpts);
  for (const s of silences.json?.silences || []) {
    const id = s.id || s.silence?.id;
    const comment = String(s.comment || s.silence?.comment || "");
    if (id && comment.includes("e2e")) {
      await del("doctor", `/v1/alerts/silences/${encodeURIComponent(tenant)}/${encodeURIComponent(p)}/${encodeURIComponent(id)}`, `doctor silence ${id}`, doctorOpts);
    }
  }
}
// Subspace alerts with e2e dedupe keys.
const subspace = await call("doctor", `/v1/alerts?scope=subspace&tenant=${encodeURIComponent(tenant)}`, doctorOpts);
for (const a of subspace.json?.alerts || []) {
  if (a.dedupeKey && a.dedupeKey.startsWith("e2e-") && !/resolved/i.test(a.status || "")) {
    if (dryRun) {
      deleted.push(`doctor subspace ${a.dedupeKey} (dry-run)`);
      continue;
    }
    const res = await call("doctor", `/v1/alerts/subspace/${encodeURIComponent(a.dedupeKey)}/resolve?tenant=${encodeURIComponent(tenant)}`, { ...doctorOpts, method: "POST", data: {} });
    if (res.status >= 200 && res.status < 300) deleted.push(`doctor subspace ${a.dedupeKey}`);
    else errors.push(`doctor subspace ${a.dedupeKey}: ${res.status}`);
  }
}
// Dashboards with e2e IDs.
const dashboards = await call("doctor", `/v1/dashboards?tenant=${encodeURIComponent(tenant)}`, doctorOpts);
for (const d of dashboards.json?.dashboards || []) {
  if (d.id && d.id.startsWith("e2e-")) {
    await del("doctor", `/v1/dashboards/${encodeURIComponent(tenant)}/${encodeURIComponent(d.id)}`, `doctor dashboard ${d.id}`, doctorOpts);
  }
}

// MonoFS whitelist clients.
const monoOpts = { token: tokens.monofs };
const whitelist = await call("monofs", "/api/whitelist", monoOpts);
for (const c of whitelist.json?.clients || []) {
  const id = c.client_id || c.clientId || c;
  if (typeof id === "string" && id.startsWith("e2e-")) {
    if (dryRun) {
      deleted.push(`monofs whitelist ${id} (dry-run)`);
      continue;
    }
    let gone = false;
    let lastStatus = 0;
    // Replicas may hold per-router whitelist state; repeat deletes and probe
    // multiple times so every replica drops the entry.
    for (let round = 0; round < 4 && !gone; round += 1) {
      for (let attempt = 0; attempt < 4; attempt += 1) {
        const res = await call("monofs", "/api/whitelist", { ...monoOpts, method: "DELETE", data: { client_id: id } });
        lastStatus = res.status;
      }
      let present = false;
      for (let probe = 0; probe < 4; probe += 1) {
        const list = await call("monofs", "/api/whitelist", monoOpts);
        if ((list.json?.clients || []).some((entry) => (entry.client_id || entry.clientId || entry) === id)) {
          present = true;
          break;
        }
      }
      gone = !present;
    }
    if (gone) deleted.push(`monofs whitelist ${id}`);
    else errors.push(`monofs whitelist ${id}: last status ${lastStatus}`);
  }
}
// Agent sessions titled e2e-*.
const agentOpts = { token: tokens.agent };
const sessions = await call("agent", "/api/sessions", agentOpts);
if (Array.isArray(sessions.json)) {
  for (const s of sessions.json) {
    if (s.id && String(s.title || "").startsWith("e2e-")) {
      await del("agent", `/api/sessions/${encodeURIComponent(s.id)}`, `agent session ${s.id}`, agentOpts);
    }
  }
}
// Guardian sets with e2e-* names.
if (cookieHeaders.guardian) {
  const guardOpts = { cookie: cookieHeaders.guardian };
  const sets = await call("guardian", "/api/sets", guardOpts);
  for (const s of sets.json?.sets || []) {
    const name = s.name || s.set?.name || "";
    const id = s.id || s.ID || s.set?.id || s.set?.ID;
    if (id && name.startsWith("e2e-")) {
      await del("guardian", `/api/sets/${encodeURIComponent(id)}`, `guardian set ${name}`, guardOpts);
    }
  }
}
// LB drains with e2e/load reasons.
const lbOpts = { token: tokens.lbEdge };
const drains = await call("lbEdge", "/api/drains", lbOpts);
for (const d of drains.json?.drains || []) {
  const reason = String(d.reason || "");
  const id = d.id || d.drain_id;
  if (id && (reason.startsWith("e2e") || reason.startsWith("load "))) {
    await del("lbEdge", `/api/drains/${encodeURIComponent(id)}`, `lb drain ${id}`, lbOpts);
  }
}
// Atlas keys with e2e-* key IDs.
const atlasOpts = { token: tokens.atlas };
const keys = await call("atlas", "/v1/keys", atlasOpts);
if (Array.isArray(keys.json)) {
  for (const k of keys.json) {
    if (k.keyId && k.keyId.startsWith("e2e-")) {
      await del("atlas", `/v1/keys/${encodeURIComponent(k.tenant || tenant)}/${encodeURIComponent(k.keyId)}`, `atlas key ${k.keyId}`, atlasOpts);
    }
  }
}

console.log(`e2e-cleanup: ${deleted.length} fixture(s) ${dryRun ? "would be deleted" : "deleted"}, ${errors.length} error(s)`);
for (const d of deleted) console.log(`  - ${d}`);
for (const e of errors) console.log(`  ! ${e}`);
process.exit(errors.some((e) => !/unavailable/.test(e)) ? 1 : 0);
