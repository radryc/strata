const THEMES = ["midnight", "graphite", "ocean", "forest", "daylight"];

export default {
  name: "design-a11y",
  tests: [
    {
      name: "shared apps cycle themes and persist selection",
      catalog: ["JRN-THEME-01"],
      priority: "P1",
      tags: ["a11y", "themes", "smoke"],
      timeout: 90000,
      async run(ctx) {
        const appRoutes = [
          ["guardian", "/"],
          ["doctor", "/"],
          ["monofs", "/"],
        ];
        const observed = {};
        for (const [app, route] of appRoutes) {
          await ctx.open(app, route, { settle: 600 });
          observed[app] = {};
          for (const theme of THEMES) {
            await ctx.page.evaluate((value) => localStorage.setItem("strata.theme", value), theme);
            await ctx.page.reload({ waitUntil: "domcontentloaded" });
            await ctx.settle(350);
            const actual = await ctx.page.evaluate(() => ({
              theme: document.documentElement.getAttribute("data-theme"),
              preference: document.documentElement.dataset.themePreference || "",
            }));
            observed[app][theme] = actual.theme;
            ctx.equal(actual.theme, theme, `${app} data-theme after selecting ${theme}`);
          }
          // Preference persists across a reload.
          await ctx.page.reload({ waitUntil: "domcontentloaded" });
          await ctx.settle(300);
          const persisted = await ctx.page.evaluate(() => document.documentElement.getAttribute("data-theme"));
          ctx.equal(persisted, "daylight", `${app} persisted theme after reload`);
          await ctx.page.evaluate(() => localStorage.setItem("strata.theme", "midnight"));
        }
        await ctx.open("doctor", "/", { settle: 700 });
        await ctx.checkLayout({ minText: 100, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("theme-doctor-midnight");
        ctx.note("data", observed);
      },
    },
    {
      name: "keyboard navigation, skip link, and command palette",
      catalog: ["JRN-A11Y-01", "JRN-NAV-02", "JRN-NAV-01", "DOC-01", "DOC-02", "DOC-12", "GRD-02"],
      priority: "P1",
      tags: ["a11y"],
      timeout: 60000,
      async run(ctx) {
        await ctx.open("doctor", "/", { settle: 600 });
        const skip = ctx.page.locator(".s-skip-link").first();
        ctx.assert((await skip.count()) > 0, "Doctor skip link missing");
        await ctx.page.keyboard.press("Tab");
        await ctx.page.keyboard.press("Control+K");
        const palette = ctx.page.locator('[role="dialog"][aria-label="Command palette"], .command-modal').first();
        await palette.waitFor({ state: "visible", timeout: 6000 });
        await ctx.page.keyboard.press("Escape");
        await palette.waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
        ctx.assert(!(await palette.isVisible().catch(() => false)), "Doctor command palette did not close on Escape");

        await ctx.open("guardian", "/", { settle: 700 });
        await ctx.page.locator("#commandTrigger").click();
        const guardPalette = ctx.page.locator("#commandPalette");
        await guardPalette.waitFor({ state: "visible", timeout: 5000 });
        const input = ctx.page.locator("#commandSearch");
        await input.focus();
        ctx.assert(await input.evaluate((el) => el === document.activeElement), "Guardian command search did not receive focus");
        await ctx.page.keyboard.press("Escape");
        await guardPalette.waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
        await ctx.screenshot("a11y-guardian-palette-closed", { fullPage: false });
      },
    },
    {
      name: "Doctor alerts renders explicit empty state",
      app: "doctor",
      catalog: ["JRN-EMPTY-01"],
      priority: "P2",
      tags: ["empty", "doctor"],
      timeout: 45000,
      async run(ctx) {
        await ctx.page.route(/\/v1\/alerts(\?|$)/, async (route) => {
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({ alerts: [], returned: 0 }),
          });
        });
        await ctx.open("doctor", "/#/alerts?partition=doctor&tenant=default", { settle: 900 });
        await ctx.page.waitForTimeout(800);
        const body = await ctx.page.locator("body").innerText();
        ctx.assert(/No alerts in this partition\./i.test(body), `expected empty alerts state, got: ${body.slice(-400)}`);
        await ctx.screenshot("doctor-alerts-empty");
      },
    },
  ],
};
