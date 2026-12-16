export default {
  name: "forge",
  tests: [
    {
      name: "Forge API token, read, authoring validation contracts",
      catalog: ["JRN-API-NAV-05", "JRN-API-DEP-03", "JRN-API-INJ-05", "JRN-INJ-05", "JRN-API-FRG-01", "JRN-API-FRG-02", "JRN-API-FRG-03", "JRN-API-INJ-05", "API-FRG-01", "API-FRG-02", "API-FRG-03", "API-FRG-04", "API-FRG-05", "API-FRG-06", "API-FRG-07", "API-FRG-08", "API-FRG-09", "API-FRG-10", "API-FRG-11", "API-FRG-12", "API-FRG-13", "API-FRG-14", "API-FRG-15", "API-FRG-16", "API-FRG-17", "API-FRG-18", "API-FRG-19"],
      priority: "P2",
      smoke: true,
      tags: ["forge"],
      timeout: 60000,
      async run(ctx) {
        if (!ctx.config.urls.forge) ctx.skip("STRATA_E2E_FORGE_URL is not set (opt-in local forge ui binary)");
        let health;
        try {
          health = await ctx.api("forge", "/api/health", { auth: "none", timeout: 2500 });
        } catch (err) {
          ctx.skip(`Forge unreachable at ${ctx.config.urls.forge}: ${err.message}`);
        }
        await ctx.expectStatus(health, [200], "forge health");
        ctx.assert(health.json?.ok === true, "forge health missing ok=true");
        const noToken = await ctx.api("forge", "/api/overview", { auth: "none" });
        await ctx.expectStatus(noToken, [401, 403], "forge missing token");
        const token = ctx.config.auth.tokens.forge;
        if (!token) ctx.skip("STRATA_E2E_FORGE_TOKEN is not configured");
        const headers = { "X-Forge-Token": token };
        for (const path of ["/api/overview", "/api/catalog", "/api/display", "/api/status", "/api/partition?name=does-not-exist"]) {
          const res = await ctx.api("forge", path, { auth: "none", headers });
          await ctx.expectStatus(res, [200, 404], `forge ${path}`);
        }
        const badValidate = await ctx.api("forge", "/api/partition", { method: "POST", auth: "none", headers, data: { name: "" }, origin: "http://evil.example", referer: "http://evil.example/" });
        await ctx.expectStatus(badValidate, [400, 403], "forge authoring wrong-origin/invalid");
        const submitNoConfirm = await ctx.api("forge", "/api/submit", { method: "POST", auth: "none", headers, data: { partition: "does-not-exist", message: "e2e", dryRun: false } });
        await ctx.expectStatus(submitNoConfirm, [400, 404, 409, 501], "forge submit requires confirm");
        await ctx.expectStatus(await ctx.api("forge", "/api/submit", { method: "POST", auth: "none", headers, data: { partition: "does-not-exist", message: "e2e", dryRun: true } }), [200, 400, 404, 501], "forge submit dryRun");
        await ctx.expectStatus(await ctx.api("forge", "/api/validate", { method: "POST", auth: "none", headers }), [200], "forge validate");
      },
    },
  ],
};
