const CORE_ROUTES = [
  ["/", /Doctor Triage/i],
  ["/oncall", /On-call/i],
  ["/incidents", /Incident/i],
  ["/errors", /Errors/i],
  ["/backups", /Backup/i],
  ["/rum", /Real user monitoring/i],
  ["/profiles", /Profiles/i],
  ["/dashboards", /Dashboard/i],
  ["/services", null],
  ["/federation", /Federation/i],
  ["/alerts", /Alert/i],
  ["/slos", /SLO/i],
  ["/rules", /Rule/i],
  ["/quota", /Quota/i],
  ["/cache", /Cache/i],
  ["/traces", /Trace/i],
  ["/logs", /Log/i],
  ["/metrics", /Metric/i],
  ["/sql", /SQL/i],
  ["/fleet", null],
  ["/atlas", /Atlas/i],
  ["/probes", /Probe|Synthetic/i],
];

export default {
  name: "doctor",
  tests: [
    {
      name: "dashboard renders telemetry overview and API data",
      catalog: ["DOC-01", "DOC-15", "JRN-TEL-01", "JRN-NAV-02"],
      priority: "P0",
      tags: ["smoke", "doctor"],
      app: "doctor",
      timeout: 45000,
      async run(ctx) {
        await ctx.open("doctor", "/");
        await ctx.page.locator("main").waitFor({ state: "visible", timeout: 20000 });
        await ctx.hasText("Doctor Triage", 20000);
        await ctx.settle(700);
        const text = await ctx.page.locator("main").innerText();
        ctx.assert(text.length > 100, "doctor dashboard rendered almost no text");
        const configRes = await ctx.apiRequest("doctor", "/v1/ui/config");
        ctx.assert([200, 404].includes(configRes.status), `doctor config endpoint returned ${configRes.status}`);
        await ctx.checkLayout({ minText: 120, maxOverflow: 10, requireHeadings: true });
        await ctx.screenshot("doctor-dashboard");
        await ctx.a11ySnapshot("doctor-dashboard");
      },
    },
    {
      name: "primary pages render without runtime errors",
      catalog: ["DOC-02", "DOC-03", "DOC-15", "JRN-TEL-01", "JRN-TEL-02", "JRN-TEL-03", "JRN-TEL-04", "JRN-TEL-05", "JRN-TEL-06", "JRN-TEL-07", "JRN-NAV-02", "JRN-DASH-04", "JRN-SLO-05", "JRN-SLO-06", "JRN-ONC-03", "JRN-ONC-04", "JRN-INC-01", "JRN-INC-02", "JRN-INC-03", "JRN-INC-04", "JRN-SEC-03"],
      priority: "P0",
      tags: ["smoke", "doctor"],
      app: "doctor",
      timeout: 150000,
      async run(ctx) {
        const rendered = [];
        for (const [route, expectPattern] of CORE_ROUTES) {
          await ctx.open("doctor", `/#${route}`, { settle: 650 });
          await ctx.page.locator("main").waitFor({ state: "visible", timeout: 15000 });
          await ctx.page.waitForFunction(
            () => !/Loading…|Loading federation targets…/.test(document.body.innerText || ""),
            null,
            { timeout: 12000 },
          ).catch(() => {});
          await ctx.page.waitForTimeout(350);
          const body = await ctx.page.locator("main").innerText();
          if (expectPattern) ctx.assert(expectPattern.test(body), `route ${route} missing expected content ${expectPattern}`);
          if (route !== "/") ctx.assert(body.trim().length > 15, `route ${route} appears blank`);
          const metrics = await ctx.checkLayout({ minText: route === "/" ? 100 : 15, allowLoading: route === "/metrics" || route === "/logs" || route === "/traces", maxOverflow: 12, maxLoadMs: 15000 });
          rendered.push({ route, textLength: metrics.textLength, overflow: metrics.horizontalOverflow });
        }
        await ctx.open("doctor", "/#/atlas", { settle: 700 });
        await ctx.screenshot("doctor-atlas");
        await ctx.open("doctor", "/", { settle: 500 });
        await ctx.screenshot("doctor-dashboard-final");
        ctx.note("data", rendered);
      },
    },
    {
      name: "sidebar navigation and command palette work",
      catalog: ["DOC-02", "DOC-03", "DOC-12", "JRN-NAV-02", "JRN-A11Y-01"],
      priority: "P0",
      tags: ["doctor", "a11y"],
      app: "doctor",
      async run(ctx) {
        await ctx.open("doctor", "/");
        await ctx.hasText("Doctor Triage", 20000);
        await ctx.page.locator('.sidebar a.tab-link:has-text("Alerts")').click();
        await ctx.page.waitForFunction(() => location.hash.startsWith("#/alerts"), null, { timeout: 8000 });
        await ctx.settle(500);
        ctx.assert((await ctx.page.locator("main").innerText()).length > 30, "alerts page empty after navigation");
        await ctx.page.keyboard.press("Control+K");
        const palette = ctx.page.locator('[role="dialog"][aria-label="Command palette"], .command-modal').first();
        await palette.waitFor({ state: "visible", timeout: 5000 });
        await ctx.page.locator('.command-modal input, [role="dialog"] input').first().fill("logs");
        await ctx.settle(250);
        await ctx.screenshot("doctor-command-palette");
        await ctx.page.keyboard.press("Escape");
      },
    },
    {
      name: "mobile dashboard remains usable",
      catalog: ["DOC-05", "JRN-NAV-02"],
      priority: "P2",
      tags: ["doctor", "responsive"],
      app: "doctor",
      viewport: { width: 390, height: 844 },
      async run(ctx) {
        await ctx.open("doctor", "/");
        await ctx.hasText("Doctor Triage", 20000);
        await ctx.settle(500);
        await ctx.checkLayout({ minText: 100, maxOverflow: 12 });
        await ctx.screenshot("doctor-mobile-dashboard", { fullPage: false });
      },
    },
  ],
};
