export default {
  name: "platform",
  tests: [
    {
      name: "anonymous users are redirected to SSO login",
      catalog: ["JRN-API-NAV-01", "JRN-NAV-02", "JRN-NAV-03"],
      priority: "P0",
      tags: ["smoke", "rbac", "auth"],
      anonymous: true,
      timeout: 45000,
      async run(ctx) {
        for (const app of ["guardian", "doctor", "monofs", "kestrel"]) {
          await ctx.open(app, "/");
          await ctx.page.waitForTimeout(800);
          const url = new URL(ctx.page.url());
          const appHost = new URL(ctx.config.urls[app]).host;
          const protectedBySso = url.hostname.startsWith("authentik.") || url.pathname.startsWith("/auth/");
          ctx.assert(protectedBySso || url.host !== appHost, `${app} did not redirect anonymous browser to login (ended at ${url.href})`);
          const body = await ctx.page.locator("body").innerText().catch(() => "");
          ctx.assert(!body.includes("Control Center") && !body.includes("Doctor Triage"), `${app} leaked protected UI before login`);
        }
        const loginInput = ctx.page.locator('input[type="password"], input[name="uidField"]').first();
        ctx.assert(await loginInput.isVisible(), "SSO login form is not visible");
        await ctx.screenshot("anonymous-login-wall");
      },
    },
    {
      name: "unauthenticated API requests are rejected",
      catalog: ["JRN-API-NAV-01", "API-GRD-07", "API-DOC-24", "API-MFS-10", "API-KES-03", "API-ATL-03"],
      priority: "P0",
      tags: ["smoke", "rbac", "auth"],
      anonymous: true,
      async run(ctx) {
        const checks = [
          ["guardian", "/api/overview", [401, 403, 302]],
          ["guardian", "/api/partitions", [401, 403, 302]],
          ["doctor", "/api/partitions", [401, 403, 302]],
          ["doctor", "/api/v1/query?query=vector(1)", [401, 403, 302]],
          ["monofs", "/api/repositories", [401, 403, 302]],
          ["monofs", "/api/status", [401, 403, 302]],
          ["kestrel", "/api/v1/me", [401, 403, 302]],
          ["kestrel", "/api/v1/projects", [401, 403, 302]],
          ["atlas", "/v1/pools", [401, 403, 302]],
        ];
        for (const [app, pathname, ok] of checks) {
          const res = await ctx.apiRequest(app, pathname, { headers: { Accept: "application/json" } });
          ctx.assert(ok.includes(res.status), `${app} ${pathname} allowed anonymous access with ${res.status}`);
        }
      },
    },
    {
      name: "public health endpoints respond",
      catalog: ["JRN-API-NAV-02", "API-GRD-01", "API-DOC-01", "API-DOC-02", "API-MFS-01", "API-KES-01", "API-ATL-01", "API-ATL-02", "API-ATLGW-01"],
      priority: "P0",
      tags: ["smoke", "health"],
      anonymous: true,
      async run(ctx) {
        const endpoints = [
          ["guardian", "/health", [200]],
          ["monofs", "/health", [200]],
          ["kestrel", "/healthz", [200]],
          ["atlas", "/readyz", [200]],
          ["atlasGateway", "/healthz", [200]],
          ["atlasGateway", "/readyz", [200]],
          ["doctor", "/healthz", [200, 401, 403]],
        ];
        const results = {};
        for (const [app, pathname, ok] of endpoints) {
          let res = null;
          for (let attempt = 0; attempt < 8; attempt += 1) {
            res = await ctx.apiRequest(app, pathname);
            if (ok.includes(res.status)) break;
            await ctx.page.waitForTimeout(1000);
          }
          results[`${app}${pathname}`] = res.status;
          ctx.assert(ok.includes(res.status), `${app} ${pathname} returned ${res.status} (expected ${ok.join("/")})`);
        }
        // Optional surfaces: probe without treating an unconfigured host as failure.
        for (const [app, pathname, ok] of [
          ["agent", "/api/health", [200]],
          ["lbEdge", "/healthz", [200]],
        ]) {
          try {
            const res = await ctx.apiRequest(app, pathname, { timeout: 3000 });
            if (res.status > 0) results[`${app}${pathname}`] = res.status;
            if (res.status > 0 && !ok.includes(res.status)) ctx.assert(false, `${app} ${pathname} returned ${res.status}`);
          } catch {
            results[`${app}${pathname}`] = "unreachable (optional surface)";
          }
        }
        ctx.note("data", results);
      },
    },
    {
      name: "identity parity across authenticated products",
      catalog: ["JRN-API-NAV-03", "API-GRD-02", "API-MFS-02", "API-KES-03", "API-DOC-05", "API-AGT-05"],
      priority: "P0",
      tags: ["smoke", "auth"],
      timeout: 45000,
      async run(ctx) {
        const checks = [
          ["guardian", "/api/me", [200]],
          ["monofs", "/api/auth/me", [200]],
          ["kestrel", "/api/v1/me", [200]],
          ["doctor", "/v1/ui/user", [200]],
        ];
        const results = {};
        for (const [app, pathname, ok] of checks) {
          const res = await ctx.apiRequest(app, pathname, { headers: { Accept: "application/json" } });
          results[`${app}${pathname}`] = res.status;
          ctx.assert(ok.includes(res.status), `${app} ${pathname} returned ${res.status}: ${res.text.slice(0, 180)}`);
          if (res.json) {
            const authenticated = res.json.authenticated ?? Boolean(res.json.principal ?? res.json.subject ?? res.json.display);
            ctx.assert(authenticated, `${app} ${pathname} did not report an authenticated identity: ${res.text.slice(0, 180)}`);
          }
        }
        try {
          const agent = await ctx.apiRequest("agent", "/api/auth/status", { timeout: 4000 });
          results["agent/api/auth/status"] = agent.status;
          if (agent.status > 0 && agent.status !== 200) ctx.assert(false, `agent /api/auth/status returned ${agent.status}`);
        } catch {
          results["agent/api/auth/status"] = "unreachable (optional surface)";
        }
        ctx.note("data", results);
      },
    },
    {
      name: "cross-origin cookie mutation is rejected",
      catalog: ["JRN-API-NAV-04", "API-GRD-30"],
      priority: "P0",
      tags: ["smoke", "rbac", "csrf"],
      async run(ctx) {
        const badName = ctx.fixtures.prefix("csrf-should-not-exist");
        const res = await ctx.apiRequest("guardian", "/api/sets", {
          method: "POST",
          headers: { "Content-Type": "application/json", Origin: "http://evil.example" },
          data: { name: badName, description: "cross-origin negative test" },
        });
        ctx.note("status", res.status);
        if (res.status >= 200 && res.status < 300) {
          const id = res.json?.id || res.json?.set?.id;
          if (id) {
            ctx.defer(async () => {
              await ctx.apiRequest("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
            });
          }
        }
        ctx.assert([400, 401, 403].includes(res.status), `cross-origin Guardian mutation was not rejected (${res.status}): ${res.text.slice(0, 160)}`);
      },
    },
  ],
};
