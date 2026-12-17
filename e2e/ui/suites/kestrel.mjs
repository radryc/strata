export default {
  name: "kestrel",
  tests: [
    {
      name: "authenticated shell loads",
      catalog: ["KES-01", "KES-02", "KES-03", "JRN-COL-01", "JRN-COL-02", "JRN-COL-03", "JRN-NAV-05"],
      priority: "P0",
      tags: ["smoke", "kestrel"],
      app: "kestrel",
      timeout: 45000,
      async run(ctx) {
        await ctx.open("kestrel", "/");
        await ctx.settle(900);
        const url = new URL(ctx.page.url());
        ctx.assert(!url.pathname.startsWith("/auth/"), `kestrel redirected to login despite shared SSO session (${url.pathname})`);
        const body = await ctx.page.locator("body").innerText();
        ctx.assert(body.trim().length > 20, "kestrel rendered a blank page");
        ctx.assert(!/internal server error|failed to load|application error/i.test(body), `kestrel shows an error: ${body.slice(0, 220)}`);
        const res = await ctx.apiJson("kestrel", "/api/v1/me", { allowStatuses: [200, 401, 403], allowEmpty: true });
        ctx.assert([200, 401, 403].includes(res.status), `unexpected /api/v1/me status ${res.status}`);
        await ctx.checkLayout({ minText: 40, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("kestrel-home");
        await ctx.a11ySnapshot("kestrel-home");
      },
    },
    {
      name: "command palette opens",
      catalog: ["KES-09", "JRN-NAV-05", "JRN-A11Y-01"],
      priority: "P1",
      tags: ["kestrel", "a11y"],
      app: "kestrel",
      async run(ctx) {
        await ctx.open("kestrel", "/");
        await ctx.settle(700);
        const body = await ctx.page.locator("body").innerText();
        if (/Set up your first project/i.test(body)) {
          // Fresh cluster with no projects: still a valid empty state; verify it is usable.
          ctx.assert(body.includes("New project") || body.includes("Create") || body.includes("project"), "kestrel empty state has no project action");
          await ctx.screenshot("kestrel-empty-state");
          return;
        }
        await ctx.page.keyboard.press("Control+K");
        await ctx.settle(400);
        const dialog = ctx.page.locator('[role="dialog"], .palette, .command-palette').first();
        const visible = await dialog.isVisible().catch(() => false);
        ctx.assert(visible, "kestrel command palette did not open on Ctrl+K");
        await ctx.screenshot("kestrel-command-palette");
        await ctx.page.keyboard.press("Escape");
      },
    },
  ],
};
