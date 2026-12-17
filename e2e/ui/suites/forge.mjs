export default {
  name: "forge",
  tests: [
    {
      name: "Forge workbench health and shell load",
      app: "forge",
      catalog: ["FRG-01", "FRG-02", "JRN-FRG-01", "JRN-FRG-02", "JRN-FRG-03", "JRN-FRG-04", "JRN-FRG-05", "JRN-INJ-06", "JRN-DEP-03", "JRN-NAV-07", "API-FRG-01", "API-FRG-02", "API-FRG-03"],
      priority: "P2",
      tags: ["forge"],
      timeout: 45000,
      async run(ctx) {
        if (!ctx.config.urls.forge) ctx.skip("STRATA_E2E_FORGE_URL is not set (opt-in local forge ui surface)");
        let health;
        try {
          health = await ctx.apiRequest("forge", "/api/health", { timeout: 4000 });
        } catch (err) {
          ctx.skip(`Forge surface unreachable at ${ctx.config.urls.forge}: ${err.message}`);
        }
        ctx.equal(health.status, 200, "Forge /api/health status");
        ctx.assert(health.json?.ok === true, `Forge /api/health unexpected body: ${health.text.slice(0, 160)}`);
        const token = ctx.config.auth?.tokens?.forge;
        if (token) {
          const overview = await ctx.apiRequest("forge", "/api/overview", { headers: { "X-Forge-Token": token } });
          ctx.equal(overview.status, 200, `Forge /api/overview failed (${overview.text.slice(0, 160)})`);
        }
        await ctx.open("forge", "/", { settle: 700 });
        const body = await ctx.page.locator("body").innerText();
        ctx.assert(/Forge/i.test(body), `Forge shell missing branding: ${body.slice(0, 160)}`);
        const tabs = await ctx.page.locator("[data-tab]").count();
        ctx.assert(tabs >= 4, `Forge workbench expected tabs, found ${tabs}`);
        await ctx.checkLayout({ minText: 80, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("forge-shell");
      },
    },
  ],
};
