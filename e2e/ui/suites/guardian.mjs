export default {
  name: "guardian",
  tests: [
    {
      name: "overview renders partitions, stats, and API data",
      app: "guardian",
      timeout: 45000,
      async run(ctx) {
        await ctx.open("guardian", "/");
        await ctx.page.locator("#appGrid .app-tile, #partitionList .partition-list-item").first().waitFor({ state: "visible", timeout: 25000 });
        await ctx.settle(800);
        const summary = await ctx.visibleText("#summaryPartitions");
        ctx.assert(summary !== "-" && summary !== "0", `partitions summary not populated (got ${summary})`);
        const body = await ctx.page.locator("body").innerText();
        for (const name of ["guardian", "monofs", "doctor", "legacy-observability", "agent"]) {
          ctx.assert(body.includes(name), `overview missing partition ${name}`);
        }
        const api = await ctx.apiJson("guardian", "/api/overview");
        ctx.assert(Array.isArray(api.json?.partitions) && api.json.partitions.length >= 5, "overview API returned fewer than 5 partitions");
        const me = await ctx.apiJson("guardian", "/api/me");
        ctx.assert(me.json?.authenticated === true, `expected authenticated session, got ${me.text.slice(0, 120)}`);
        const metrics = await ctx.checkLayout({ minText: 200, maxOverflow: 8 });
        ctx.assert(/Guardian/i.test(body), "Guardian shell branding missing");
        await ctx.screenshot("guardian-overview");
        await ctx.a11ySnapshot("guardian-overview");
      },
    },
    {
      name: "partition selection and workspace tabs work",
      app: "guardian",
      timeout: 45000,
      async run(ctx) {
        await ctx.open("guardian", "/");
        const tile = ctx.page.locator('#appGrid .app-tile[data-partition="doctor"], #partitionList [data-partition="doctor"]').first();
        await tile.waitFor({ state: "visible", timeout: 25000 });
        await tile.click();
        await ctx.page.waitForFunction(() => document.querySelector("#topnavPartition")?.textContent?.includes("doctor"), null, { timeout: 15000 });
        await ctx.settle(700);
        const hero = await ctx.page.locator("#selectedPartitionHero").innerText();
        ctx.assert(/doctor/i.test(hero), `partition hero did not render doctor: ${hero.slice(0, 160)}`);
        for (const panel of ["topologyPanel", "rolloutsPanel", "historyPanel"]) {
          const tab = ctx.page.locator(`#partitionTabs button[data-tab-target="${panel}"]`).first();
          await tab.click();
          await ctx.page.locator(`#${panel}.panel.active`).waitFor({ state: "visible", timeout: 8000 });
          await ctx.settle(250);
          const visibleHeading = await ctx.page.locator(`#${panel}`).innerText();
          ctx.assert(visibleHeading.trim().length > 0, `${panel} rendered empty`);
        }
        await ctx.page.locator('#partitionTabs button[data-tab-target="overviewPanel"]').first().click();
        await ctx.page.locator("#overviewPanel.panel.active").waitFor({ state: "visible", timeout: 8000 });
        await ctx.settle(400);
        await ctx.checkLayout({ minText: 150, maxOverflow: 8 });
        await ctx.screenshot("guardian-partition-doctor");
        await ctx.a11ySnapshot("guardian-partition-doctor");
      },
    },
    {
      name: "command palette opens, filters, and closes",
      app: "guardian",
      async run(ctx) {
        await ctx.open("guardian", "/");
        await ctx.page.locator("#commandTrigger").click();
        const palette = ctx.page.locator("#commandPalette");
        await palette.waitFor({ state: "visible", timeout: 5000 });
        const input = ctx.page.locator("#commandSearch");
        await input.fill("doctor");
        await ctx.settle(250);
        const listText = await ctx.page.locator("#commandList").innerText();
        ctx.assert(/doctor/i.test(listText), `command palette did not filter doctor results: ${listText.slice(0, 160)}`);
        await ctx.screenshot("guardian-command-palette", { fullPage: false });
        await ctx.page.keyboard.press("Escape");
        await palette.waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
      },
    },
    {
      name: "new-partition dialog opens without mutating",
      app: "guardian",
      async run(ctx) {
        await ctx.open("guardian", "/");
        await ctx.page.locator("#overviewCreatePartitionButton").click();
        await ctx.settle(500);
        const focus = ctx.page.locator('#builderPanel.panel.active, #builderPanel:visible, [role="dialog"]:visible').first();
        await focus.waitFor({ state: "visible", timeout: 5000 });
        const text = await ctx.page.locator("#builderPanel").innerText();
        ctx.assert(/partition/i.test(text), `new partition builder did not render: ${text.slice(0, 160)}`);
        await ctx.screenshot("guardian-new-partition-builder", { fullPage: false });
        await ctx.page.keyboard.press("Escape");
        await ctx.settle(250);
      },
    },
    {
      name: "partition search filters the overview grid",
      app: "guardian",
      async run(ctx) {
        await ctx.open("guardian", "/");
        await ctx.page.locator("#appGrid .app-tile").first().waitFor({ state: "visible", timeout: 25000 });
        const search = ctx.page.locator("#appGridSearch");
        await search.fill("doctor");
        await ctx.settle(350);
        const tiles = await ctx.page.locator("#appGrid .app-tile").allInnerTexts();
        ctx.assert(tiles.length >= 1 && tiles.every((t) => /doctor/i.test(t)), `search results not filtered: ${tiles.join(" | ").slice(0, 200)}`);
        await search.fill("");
        await ctx.settle(300);
        const restored = await ctx.page.locator("#appGrid .app-tile").count();
        ctx.assert(restored >= 5, `clearing search did not restore partitions (got ${restored})`);
      },
    },
    {
      name: "mobile overview remains usable",
      app: "guardian",
      viewport: { width: 390, height: 844 },
      async run(ctx) {
        await ctx.open("guardian", "/");
        await ctx.page.locator("#appGrid .app-tile, #partitionList .partition-list-item").first().waitFor({ state: "visible", timeout: 20000 });
        await ctx.settle(500);
        const toggle = ctx.page.locator("#sidebarToggle");
        await toggle.waitFor({ state: "visible", timeout: 5000 });
        await toggle.click();
        await ctx.settle(350);
        await ctx.page.locator("#sidebar.is-open, #sidebar.open").waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
        // Close the drawer before capturing the overview so we review the page,
        // not the intentionally open navigation overlay.
        await toggle.click();
        await ctx.settle(350);
        await ctx.checkLayout({ minText: 100, maxOverflow: 8 });
        await ctx.screenshot("guardian-mobile-overview");
      },
    },
  ],
};
