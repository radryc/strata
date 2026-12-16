import crypto from "node:crypto";

function stamp() {
  return new Date().toISOString().replace(/[-:.TZ]/g, "").slice(0, 14);
}

export function newRunId() {
  return `${stamp()}-${crypto.randomBytes(3).toString("hex")}`;
}

function authHeaders(config, app) {
  const tokens = config.auth?.tokens || {};
  const headers = {};
  const mapping = {
    doctor: tokens.doctor,
    audit: tokens.doctor,
    monofs: tokens.monofs,
    agent: tokens.agent,
    atlas: tokens.atlas,
    atlasGateway: tokens.atlas,
    lbEdge: tokens.lbEdge,
    guardian: tokens.guardian,
  };
  const token = mapping[app];
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

/**
 * API seeding and teardown helpers for mutating UI tests. Every created
 * resource is registered with ctx.defer (LIFO cleanup in the harness) and uses
 * a unique `e2e-<runId>` prefix so aborted runs can be swept by e2e-cleanup.
 */
export function createFixtures(ctx) {
  const runId = process.env.STRATA_E2E_RUN_ID || newRunId();
  const tenant = process.env.STRATA_E2E_TENANT || "default";
  const partition = process.env.STRATA_E2E_PARTITION || "doctor";
  const prefix = (name) => `e2e-${runId}-${name}`;
  const headersFor = (app, extra = {}) => ({ ...authHeaders(ctx.config, app), ...extra });
  const api = (app, path, opts = {}) => ctx.apiRequest(app, path, {
    ...opts,
    headers: headersFor(app, opts.headers),
  });
  const apiOk = async (app, path, opts = {}) => {
    const res = await api(app, path, opts);
    if (res.status < 200 || res.status >= 300) {
      throw new Error(`${app} ${opts.method || "GET"} ${path} returned ${res.status}: ${res.text.slice(0, 240)}`);
    }
    return res;
  };
  const fixtures = {
    runId,
    tenant,
    partition,
    prefix,
    api,
    apiOk,
    defer: (fn) => ctx.defer(fn),
    // ---- Guardian ----
    async createGuardianSet(name, description = "ephemeral e2e fixture") {
      const res = await apiOk("guardian", "/api/sets", {
        method: "POST",
        data: { name, description },
      });
      const id = res.json?.id || res.json?.set?.id || res.json?.set?.ID || res.json?.ID;
      if (id) {
        ctx.defer(async () => {
          await api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return { res, id };
    },
    async deleteGuardianSet(id) {
      return api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE" });
    },
    // ---- Doctor alerting / SLO / incidents ----
    async previewAlertRule(body, p = partition) {
      return api("doctor", `/v1/alerts/rules/preview?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
    },
    async putAlertRule(group, ruleFile, p = partition) {
      const res = await api("doctor", `/v1/alerts/rules/${encodeURIComponent(tenant)}/${encodeURIComponent(p)}/${encodeURIComponent(group)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        data: ruleFile,
      });
      if (res.status >= 200 && res.status < 300) {
        ctx.defer(async () => {
          await api("doctor", `/v1/alerts/rules/${encodeURIComponent(tenant)}/${encodeURIComponent(p)}/${encodeURIComponent(group)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return res;
    },
    async testAlertRule(group, p = partition) {
      return api("doctor", `/v1/alerts/rules/test?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}&group=${encodeURIComponent(group)}`, { method: "POST" });
    },
    async createSilence(body, p = partition) {
      const res = await api("doctor", `/v1/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      const id = res.json?.id || res.json?.silence?.id;
      if (id) {
        ctx.defer(async () => {
          await api("doctor", `/v1/alerts/silences/${encodeURIComponent(tenant)}/${encodeURIComponent(p)}/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return { res, id };
    },
    async createSubspaceAlert(body) {
      const res = await api("doctor", `/v1/alerts/subspace?tenant=${encodeURIComponent(tenant)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      const dedupe = body.dedupeKey;
      if (res.status >= 200 && res.status < 300 && dedupe) {
        ctx.defer(async () => {
          await api("doctor", `/v1/alerts/subspace/${encodeURIComponent(dedupe)}/resolve?tenant=${encodeURIComponent(tenant)}`, { method: "POST" }).catch(() => {});
        });
      }
      return res;
    },
    async createAlertSet(body, p = partition) {
      const res = await api("doctor", `/v1/alert-sets?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      if (res.status >= 200 && res.status < 300 && body.name) {
        ctx.defer(async () => {
          await api("doctor", `/v1/alert-sets/${encodeURIComponent(body.name)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return res;
    },
    async createSlo(body, p = partition) {
      const res = await api("doctor", `/v1/slos?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      const id = res.json?.id || res.json?.slo?.id;
      if (id) {
        ctx.defer(async () => {
          await api("doctor", `/v1/slos/${encodeURIComponent(id)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(p)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return { res, id };
    },
    async createDashboard(body) {
      const res = await api("doctor", `/v1/dashboards?tenant=${encodeURIComponent(tenant)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      const id = res.json?.id || res.json?.dashboard?.id;
      if (id) {
        ctx.defer(async () => {
          await api("doctor", `/v1/dashboards/${encodeURIComponent(tenant)}/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return { res, id };
    },
    // ---- MonoFS ----
    async deleteMonofsWhitelist(clientId) {
      // Router replicas keep local whitelist state in this deployment, so
      // repeat DELETE/GET across replicas until no replica reports the entry.
      let last = null;
      for (let round = 0; round < 4; round += 1) {
        for (let attempt = 0; attempt < 4; attempt += 1) {
          last = await api("monofs", "/api/whitelist", {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            data: { client_id: clientId },
          }).catch((err) => ({ status: 0, text: err.message, json: null }));
        }
        let present = false;
        for (let probe = 0; probe < 4; probe += 1) {
          const list = await api("monofs", "/api/whitelist").catch(() => null);
          if ((list?.json?.clients || []).some((c) => (c.client_id || c.clientId || c) === clientId)) {
            present = true;
            break;
          }
        }
        if (!present) return { status: 200, json: { success: true }, text: "" };
      }
      return last || { status: 0, text: "delete failed", json: null };
    },
    async addMonofsWhitelist(clientId, label = "e2e") {
      const res = await api("monofs", "/api/whitelist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: { client_id: clientId, label },
      });
      if (res.status >= 200 && res.status < 300) {
        ctx.defer(async () => {
          await fixtures.deleteMonofsWhitelist(clientId).catch(() => {});
        });
      }
      return res;
    },
    // ---- Agent ----
    async createAgentSession(token = ctx.config.auth?.tokens?.agent) {
      const headers = token ? { Authorization: `Bearer ${token}` } : authHeaders(ctx.config, "agent");
      const res = await api("agent", "/api/sessions", { method: "POST", headers });
      const id = res.json?.id;
      if (id) {
        ctx.defer(async () => {
          await api("agent", `/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE", headers }).catch(() => {});
        });
      }
      return { res, id };
    },
    // ---- Atlas ----
    async createAtlasKey(body) {
      const res = await api("atlas", "/v1/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: body,
      });
      const keyId = res.json?.keyId || res.json?.metadata?.name || res.json?.id;
      if ((res.status === 200 || res.status === 201) && keyId) {
        ctx.defer(async () => {
          await api("atlas", `/v1/keys/${encodeURIComponent(body.tenant || tenant)}/${encodeURIComponent(keyId)}`, { method: "DELETE" }).catch(() => {});
        });
      }
      return { res, keyId };
    },
    async atlasPoolDrain(pool, reason, ttl = "5m") {
      const res = await api("atlas", `/v1/pools/${encodeURIComponent(pool)}/drain`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: { reason, ttl },
      });
      if (res.status >= 200 && res.status < 300) {
        ctx.defer(async () => {
          await api("atlas", `/v1/pools/${encodeURIComponent(pool)}/restore`, { method: "POST" }).catch(() => {});
        });
      }
      return res;
    },
    // ---- LB Edge ----
    async lbDrainRoute(port, reason, ttl = "5m") {
      const res = await api("lbEdge", `/api/routes/${encodeURIComponent(port)}/drain`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        data: { reason, ttl },
      });
      if (res.status >= 200 && res.status < 300) {
        ctx.defer(async () => {
          await api("lbEdge", `/api/routes/${encodeURIComponent(port)}/restore`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            data: {},
          }).catch(() => {});
        });
      }
      return res;
    },
  };
  return fixtures;
}
