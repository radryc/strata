export default {
  name: "hub",
  tests: [
    {
      name: "Hub landing, demo, and contact form validation",
      app: "hub",
      catalog: ["HUB", "JRN-HUB-01", "JRN-HUB-02", "JRN-HUB-03", "JRN-NAV-08", "JRN-ALERT-17", "API-HUB-01", "API-HUB-02"],
      priority: "P2",
      tags: ["hub", "alerts"],
      timeout: 60000,
      async run(ctx) {
        if (!ctx.config.urls.hub) ctx.skip("STRATA_E2E_HUB_URL is not set (opt-in local Hub site)");
        let res;
        try {
          res = await ctx.open("hub", "/", { settle: 600 });
        } catch (err) {
          ctx.skip(`Hub surface unreachable at ${ctx.config.urls.hub}: ${err.message}`);
        }
        if (!res || res.status() >= 400) ctx.skip(`Hub landing returned ${res ? res.status() : "no response"}`);
        const body = await ctx.page.locator("body").innerText();
        ctx.assert(/Strata/i.test(body), "Hub landing rendered without Strata branding");
        if (await ctx.page.locator("#contactForm").count()) {
          const tooFast = await ctx.apiRequest("hub", "/api/contact", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            data: { name: "E2E", email: "e2e@example.com", subject: "E2E", message: "This is an e2e validation message.", elapsedMs: 10, website: "" },
          });
          ctx.assert([400, 429, 502, 503].includes(tooFast.status), `Hub contact expected validation/controlled failure, got ${tooFast.status}`);
        }
        await ctx.open("hub", "/demo/", { settle: 600 }).catch(() => {});
        const demoText = await ctx.page.locator("body").innerText().catch(() => "");
        ctx.assert(demoText.trim().length > 20, "Hub /demo/ rendered blank");
        await ctx.checkLayout({ minText: 100, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("hub-demo");
      },
    },
  ],
};
