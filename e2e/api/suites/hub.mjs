export default {
  name: "hub",
  tests: [
    {
      name: "Hub contact validation, method, size, and timing contracts",
      catalog: ["JRN-API-NAV-16", "JRN-API-HUB-01", "API-HUB-01", "API-HUB-02", "API-HUB-03"],
      priority: "P2",
      smoke: true,
      tags: ["hub"],
      async run(ctx) {
        if (!ctx.config.urls.hub) ctx.skip("STRATA_E2E_HUB_URL is not set (opt-in local Hub site)");
        const pageRes = await ctx.api("hub", "/", { auth: "none" });
        await ctx.expectStatus(pageRes, [200], "hub landing");
        const method = await ctx.api("hub", "/api/contact", { method: "GET", auth: "none" });
        await ctx.expectStatus(method, [405], "hub contact GET");
        const tooFast = await ctx.api("hub", "/api/contact", {
          method: "POST",
          auth: "none",
          data: { name: "E2E", email: "e2e@example.com", subject: "E2E", message: "This is an e2e validation message.", elapsedMs: 10, website: "" },
        });
        await ctx.expectStatus(tooFast, [400, 502, 503], "hub contact too_fast");
        if (tooFast.status === 400) ctx.assert(tooFast.json?.ok === false && typeof tooFast.json?.error === "string", "hub contact error envelope invalid");
        const invalidEmail = await ctx.api("hub", "/api/contact", {
          method: "POST",
          auth: "none",
          data: { name: "E2E", email: "not-an-email", subject: "E2E", message: "This is an e2e validation message.", elapsedMs: 2000, website: "" },
        });
        await ctx.expectStatus(invalidEmail, [400, 502, 503], "hub contact invalid email");
        const huge = await ctx.api("hub", "/api/contact", {
          method: "POST",
          auth: "none",
          data: { name: "E2E", email: "e2e@example.com", subject: "E2E", message: "x".repeat(21000), elapsedMs: 2000, website: "" },
        });
        await ctx.expectStatus(huge, [400, 413, 502, 503], "hub contact oversized");
        const honeypot = await ctx.api("hub", "/api/contact", {
          method: "POST",
          auth: "none",
          data: { name: "E2E", email: "e2e@example.com", subject: "E2E", message: "This is an e2e validation message.", elapsedMs: 2000, website: "spam.example" },
        });
        await ctx.expectStatus(honeypot, [400, 502, 503], "hub contact honeypot");
      },
    },
  ],
};
