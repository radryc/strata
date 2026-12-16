export default {
  name: "platform",
  tests: [
    {
      name: "anonymous users are redirected to SSO login",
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
      anonymous: true,
      async run(ctx) {
        const checks = [
          ["guardian", "/api/overview"],
          ["guardian", "/api/partitions"],
          ["doctor", "/api/partitions"],
          ["monofs", "/api/repositories"],
        ];
        for (const [app, pathname] of checks) {
          const res = await ctx.apiRequest(app, pathname, { headers: { Accept: "application/json" } });
          ctx.assert([401, 403, 302].includes(res.status), `${app} ${pathname} allowed anonymous access with ${res.status}`);
        }
      },
    },
    {
      name: "public health endpoints respond",
      anonymous: true,
      async run(ctx) {
        const endpoints = [
          ["guardian", "/health", [200]],
          ["monofs", "/healthz", [200]],
          ["kestrel", "/healthz", [200]],
          ["atlas", "/readyz", [200]],
          ["atlasGateway", "/healthz", [200]],
          ["atlasGateway", "/readyz", [200]],
          ["doctor", "/healthz", [401, 403]],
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
        ctx.note("data", results);
      },
    },
  ],
};
