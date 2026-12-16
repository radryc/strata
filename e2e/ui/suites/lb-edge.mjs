const VIEWS = [
  ["routes", /Routes/],
  ["upstreams", /Upstreams/],
  ["connections", /Connections/],
  ["failover", /Failover/],
];

async function ensureReachable(ctx) {
  try {
    const res = await ctx.apiRequest("lbEdge", "/healthz", { timeout: 3000 });
    if (res.status !== 200) return res.status;
  } catch (err) {
    ctx.skip(`LB Edge unreachable at ${ctx.config.urls.lbEdge}: ${err.message}`);
  }
  return 200;
}

async function ensureToken(ctx) {
  try {
    const token = ctx.config.auth?.tokens?.lbEdge;
    const input = ctx.page.locator("#lbTokenInput");
    if (token && (await input.count()) && (await input.isVisible())) {
      await input.fill(token);
      await ctx.page.locator("#lbTokenSave").click().catch(() => {});
      await ctx.settle(500);
    }
  } catch {
    /* optional token UI */
  }
}

export default {
  name: "lb-edge",
  tests: [
    {
      name: "LB Edge shell renders views and route table",
      app: "lbEdge",
      catalog: ["LBE", "JRN-LBE-01", "JRN-LBE-02", "JRN-NAV-06", "API-LBE-01", "API-LBE-05", "API-LBE-06"],
      priority: "P1",
      tags: ["lb-edge", "smoke"],
      timeout: 45000,
      async run(ctx) {
        await ensureReachable(ctx);
        await ctx.open("lbEdge", "/", { settle: 900 });
        await ensureToken(ctx);
        const body = await ctx.page.locator("body").innerText();
        ctx.assert(/LB Edge/i.test(body), `LB Edge shell missing branding: ${body.slice(0, 200)}`);
        const views = await ctx.page.locator("[data-lb-view]").count();
        ctx.assert(views >= 4, `expected 4 LB Edge views, found ${views}`);
        for (const [view, label] of VIEWS) {
          const button = ctx.page.locator(`[data-lb-view="${view}"]`).first();
          if (await button.count()) {
            await button.click();
            await ctx.settle(600);
            const text = await ctx.page.locator("body").innerText();
            ctx.assert(label.test(text), `LB Edge ${view} view did not render`);
          }
        }
        await ctx.page.locator('[data-lb-view="routes"]').first().click().catch(() => {});
        await ctx.settle(500);
        const filter = ctx.page.locator("#lbFilterSearch");
        if (await filter.count()) {
          const before = await filter.inputValue();
          await filter.fill("");
          await ctx.settle(200);
          ctx.assert((await filter.inputValue()) === "", `LB Edge filter did not accept input (was ${before})`);
        }
        await ctx.checkLayout({ minText: 120, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("lb-edge-routes");
        await ctx.a11ySnapshot("lb-edge-routes");
      },
    },
    {
      name: "LB Edge drain modal opens and closes without mutating",
      app: "lbEdge",
      catalog: ["LBE", "JRN-ALERT-15", "JRN-LBE-02", "API-LBE-08"],
      priority: "P2",
      tags: ["lb-edge", "alerts"],
      timeout: 45000,
      async run(ctx) {
        await ensureReachable(ctx);
        await ctx.open("lbEdge", "/", { settle: 900 });
        await ensureToken(ctx);
        const routes = ctx.page.locator('[data-lb-view="routes"]').first();
        if (await routes.count()) await routes.click().catch(() => {});
        await ctx.settle(500);
        const drainButton = ctx.page.locator('button:has-text("Drain"), [data-route-action="drain"], button[title*="Drain"]').first();
        if (!(await drainButton.count()) || !(await drainButton.isVisible().catch(() => false))) {
          ctx.skip("no drainable route/control visible in this LB Edge data plane state");
        }
        await drainButton.click();
        const modal = ctx.page.locator("#lbDrainModal");
        await modal.waitFor({ state: "visible", timeout: 5000 });
        ctx.assert(/Drain/i.test(await modal.innerText()), "LB drain modal rendered without expected content");
        await ctx.screenshot("lb-edge-drain-modal", { fullPage: false });
        await ctx.page.keyboard.press("Escape");
        await ctx.settle(400);
        ctx.assert(!(await modal.isVisible().catch(() => false)), "LB drain modal did not close on Escape");
      },
    },
  ],
};
