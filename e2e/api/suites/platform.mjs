async function optionalCall(ctx, app, path, opts = {}) {
  try {
    return await ctx.api(app, path, { timeout: 2500, ...opts });
  } catch (err) {
    if (err instanceof Error && /fetch failed|ECONNREFUSED|ENOTFOUND|abort/i.test(`${err.message} ${err.cause?.code || ""}`)) return null;
    throw err;
  }
}

export default {
  name: "platform",
  tests: [
    {
      name: "health and readiness endpoints across products",
      catalog: ["JRN-API-NAV-02", "API-GRD-01", "API-GRD-03", "API-DOC-01", "API-DOC-02", "API-DOC-04", "API-DOC-05", "API-DOC-06", "API-DOC-35", "API-DOC-36", "API-MFS-01", "API-MFS-50", "API-KES-01", "API-ATL-01", "API-ATL-02", "API-ATLGW-01", "API-AGT-01", "API-AGT-02", "API-AGT-03", "API-AGT-04", "API-AGT-05", "API-LBE-01", "API-LBE-02"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "health"],
      async run(ctx) {
        const checks = [
          ["guardian", "/health", 200, { auth: "none" }],
          ["monofs", "/health", 200, { auth: "none" }],
          ["monofs", "/metrics", 200, { auth: "none" }],
          ["kestrel", "/healthz", 200, { auth: "none" }],
          ["atlas", "/healthz", 200, { auth: "none" }],
          ["atlas", "/readyz", [200, 503], { auth: "none" }],
          ["atlasGateway", "/healthz", 200, { auth: "none" }],
          ["atlasGateway", "/readyz", 200, { auth: "none" }],
          ["doctor", "/healthz", 200, { auth: "token" }],
          ["doctor", "/ready", 200, { auth: "token" }],
          ["doctor", "/v1/ui/config", 200, { auth: "token" }],
          ["doctor", "/v1/ui/user", 200, { auth: "token" }],
          ["doctor", "/api/v1/status/buildinfo", 200, { auth: "token" }],
          ["doctor", "/api/echo", 200, { auth: "token" }],
          ["doctor", "/api/status/buildinfo", 200, { auth: "token" }],
        ];
        for (const [app, path, expected, opts] of checks) {
          const res = await ctx.api(app, path, opts);
          await ctx.expectStatus(res, expected, `${app} health`);
        }
        for (const [app, path, expected] of [
          ["agent", "/api/health", 200],
          ["agent", "/api/ready", [200, 503]],
          ["agent", "/api/agent", 200],
          ["agent", "/metrics", 200],
          ["agent", "/api/auth/status", 200],
          ["lbEdge", "/healthz", 200],
          ["lbEdge", "/metrics", [200, 404]],
          ["lbEdge", "/services", 200],
        ]) {
          const res = await optionalCall(ctx, app, path, { auth: app === "lbEdge" ? "none" : "token" });
          if (!res) {
            ctx.note(`${app}${path}`, "unreachable (optional surface URL)");
            continue;
          }
          await ctx.expectStatus(res, expected, `${app} health`);
        }
      },
    },
    {
      name: "anonymous API access is rejected",
      catalog: ["JRN-API-NAV-01"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "auth", "rbac"],
      async run(ctx) {
        const checks = [
          ["guardian", "/api/overview", [401, 403]],
          ["guardian", "/api/partitions", [401, 403]],
          ["guardian", "/api/m2m/overview", [401, 403]],
          ["doctor", "/api/v1/query?query=vector(1)", [401, 403]],
          ["doctor", "/v1/alerts?tenant=default", [401, 403]],
          ["monofs", "/api/status", [401, 403]],
          ["monofs", "/api/repositories", [401, 403]],
          ["kestrel", "/api/v1/me", [401, 403]],
          ["kestrel", "/api/v1/projects", [401, 403]],
          ["atlas", "/v1/pools", [401, 403]],
        ];
        for (const [app, path, expected] of checks) {
          const res = await ctx.api(app, path, { auth: "none" });
          await ctx.expectStatus(res, expected, `${app} anonymous`);
          ctx.assert(!/<html|<!doctype html/i.test(res.text), `${app} ${path} leaked SPA HTML to anonymous API client`);
        }
        const lb = await optionalCall(ctx, "lbEdge", "/api/overview", { auth: "none" });
        if (lb) {
          ctx.assert([200, 401, 403].includes(lb.status), `lb-edge anonymous /api/overview returned ${lb.status}`);
          ctx.note("lbEdgeAnonymousStatus", lb.status);
        }
        const agent = await optionalCall(ctx, "agent", "/api/settings", { auth: "none" });
        if (agent) await ctx.expectStatus(agent, [401, 403], "agent anonymous settings");
      },
    },
    {
      name: "authenticated identity parity and error envelopes",
      catalog: ["JRN-API-NAV-03", "JRN-API-NAV-04", "API-GRD-02", "API-MFS-02", "API-KES-03", "API-DOC-05", "API-AGT-05", "API-LBE-04"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "auth"],
      async run(ctx) {
        const identityChecks = [
          ["guardian", "/api/me", { auth: "cookie" }, (j) => j?.authenticated === true],
          ["monofs", "/api/auth/me", { auth: "token" }, (j) => j?.authenticated === true],
          ["doctor", "/v1/ui/user", { auth: "token" }, (j) => j?.authenticated === true],
          ["kestrel", "/api/v1/me", { auth: "cookie" }, (j) => Boolean(j?.principal)],
        ];
        for (const [app, path, opts, predicate] of identityChecks) {
          const res = await ctx.api(app, path, opts);
          await ctx.expectStatus(res, 200, `${app} identity`);
          ctx.assert(predicate(res.json), `${app} ${path} identity shape unexpected: ${res.text.slice(0, 200)}`);
        }
        const lbMe = await optionalCall(ctx, "lbEdge", "/api/me");
        if (lbMe) await ctx.expectStatus(lbMe, 200, "lb-edge /api/me");
        const agentStatus = await optionalCall(ctx, "agent", "/api/auth/status");
        if (agentStatus) await ctx.expectStatus(agentStatus, 200, "agent /api/auth/status");

        const unknownChecks = [
          ["doctor", "/api/definitely-not-a-route", [404]],
          ["atlas", "/v1/definitely-not-a-route", [404]],
          ["kestrel", "/api/v1/definitely-not-a-route", [404]],
          ["monofs", "/api/definitely-not-a-route", [404]],
        ];
        for (const [app, path, expected] of unknownChecks) {
          const res = await ctx.api(app, path, { auth: app === "kestrel" ? "cookie" : "auto", headers: { Accept: "application/json" } });
          await ctx.expectStatus(res, expected, `${app} unknown route`);
          ctx.assert(!/<html|<!doctype html/i.test(res.text), `${app} unknown API route returned SPA HTML instead of JSON`);
        }
        const lbUnknown = await optionalCall(ctx, "lbEdge", "/api/definitely-not-a-route");
        if (lbUnknown) {
          await ctx.expectStatus(lbUnknown, 404, "lb-edge unknown route");
          ctx.assert(typeof lbUnknown.json?.error === "string", "lb-edge unknown route missing {error}");
        }
      },
    },
    {
      name: "cross-origin cookie mutations are rejected",
      catalog: ["JRN-API-NAV-04", "API-GRD-30", "API-INC-14"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "csrf", "rbac"],
      async run(ctx) {
        const setName = ctx.prefix("csrf-neg");
        const g = await ctx.api("guardian", "/api/sets", {
          method: "POST",
          auth: "cookie",
          origin: "http://evil.example",
          referer: "http://evil.example/",
          data: { name: setName, description: "must be rejected" },
        });
        await ctx.expectStatus(g, [400, 401, 403], "Guardian cross-origin set create");
        if (g.status >= 200 && g.status < 300) {
          const id = g.json?.id || g.json?.set?.id;
          if (id) ctx.defer(async () => { await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE", auth: "cookie" }).catch(() => {}); });
        }
        const d = await ctx.api("doctor", "/v1/alert-sets?tenant=default&partition=doctor", {
          method: "POST",
          auth: "cookie",
          origin: "http://evil.example",
          referer: "http://evil.example/",
          data: { name: ctx.prefix("csrf-set"), severityFloor: "warning", match: [{ name: "severity", operator: "=", value: "warning" }], groupBy: ["alertname"], notify: { receivers: [] } },
        });
        await ctx.expectStatus(d, [400, 401, 403], "Doctor cross-origin alert-set create");
      },
    },
  ],
};
