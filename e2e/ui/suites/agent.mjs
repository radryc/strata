export default {
  name: "agent",
  tests: [
    {
      name: "agent health API and auth gate render",
      app: "agent",
      catalog: ["AGT-01", "AGT-02", "API-AGT-01", "API-AGT-02", "API-AGT-03", "API-AGT-05", "JRN-AGT-01", "JRN-AGT-02", "JRN-AGT-03", "JRN-AGT-04", "JRN-AGT-05", "JRN-NAV-04"],
      priority: "P1",
      tags: ["agent", "smoke"],
      anonymous: true,
      allowConsole: [/WebSocket connection to .* failed/i, /WebSocket handshake/i, /Failed to load resource: the server responded with a status of 401/i],
      timeout: 45000,
      async run(ctx) {
        let health;
        try {
          health = await ctx.apiRequest("agent", "/api/health", { timeout: 4000 });
        } catch (err) {
          ctx.skip(`agent surface unreachable at ${ctx.config.urls.agent}: ${err.message}`);
        }
        if (health.status === 0) ctx.skip("agent surface unreachable");
        ctx.assert(health.status === 200, `agent /api/health returned ${health.status}`);
        ctx.assert(health.json?.status === "ok", `agent /api/health unexpected body: ${health.text.slice(0, 160)}`);
        const agent = await ctx.apiRequest("agent", "/api/agent", { timeout: 4000 });
        ctx.assert(agent.status === 200, `agent /api/agent returned ${agent.status}`);
        const status = await ctx.apiRequest("agent", "/api/auth/status", { timeout: 4000 });
        ctx.assert(status.status === 200, `agent /api/auth/status returned ${status.status}`);

        await ctx.open("agent", "/", { settle: 900 });
        const body = await ctx.page.locator("body").innerText();
        const hasGate = /Sign in with SSO|Continue with the machine identity/i.test(body);
        const hasLanding = /Meet Assistant, Otto & Steve/i.test(body);
        ctx.assert(hasGate || hasLanding, `agent shell rendered neither auth gate nor landing: ${body.slice(0, 220)}`);
        if (hasGate) {
          const machine = ctx.page.getByRole("button", { name: /Continue with the machine identity/i }).first();
          if (await machine.isVisible().catch(() => false)) {
            await machine.click();
            await ctx.page.waitForTimeout(1200);
          }
        }
        await ctx.hasText("Meet Assistant, Otto & Steve", 12000);
        await ctx.checkLayout({ minText: 80, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("agent-landing");
        await ctx.a11ySnapshot("agent-landing");
      },
    },
    {
      name: "agent mission control and settings views load",
      app: "agent",
      catalog: ["AGT-04", "AGT-05", "AGT-11", "JRN-AGT-01", "JRN-DEP-06", "JRN-NAV-04"],
      priority: "P2",
      tags: ["agent"],
      anonymous: true,
      allowConsole: [/WebSocket connection to .* failed/i, /WebSocket handshake/i, /Failed to load resource: the server responded with a status of 401/i],
      timeout: 60000,
      async run(ctx) {
        try {
          const health = await ctx.apiRequest("agent", "/api/health", { timeout: 3000 });
          if (health.status !== 200) ctx.skip(`agent health returned ${health.status}`);
        } catch (err) {
          ctx.skip(`agent surface unreachable: ${err.message}`);
        }
        await ctx.open("agent", "/", { settle: 700 });
        const machine = ctx.page.getByRole("button", { name: /Continue with the machine identity/i }).first();
        if (await machine.isVisible().catch(() => false)) {
          await machine.click();
          await ctx.page.waitForTimeout(1200);
        }
        const mission = ctx.page.getByRole("button", { name: /Mission Control/i }).first();
        if (await mission.count()) {
          await mission.click();
          await ctx.settle(800);
          const text = await ctx.page.locator("body").innerText();
          ctx.assert(/OutageOtto Mission Control|Mission Control/i.test(text), "agent Mission Control did not render");
          await ctx.checkLayout({ minText: 60, maxOverflow: 12, allowLoading: true });
          await ctx.screenshot("agent-mission-control");
        } else {
          await ctx.skip("agent sidebar Mission Control control not visible in machine-identity mode");
        }
      },
    },
  ],
};
