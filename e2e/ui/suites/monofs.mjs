const ROUTES = [
  ["/", "Dashboard"],
  ["/cicd", "CI/CD"],
  ["/bazel", "Bazel Adoption"],
  ["/pipelines", "Pipelines"],
  ["/cluster", "MetaStores"],
  ["/clients", "Clients"],
  ["/performance", "Performance"],
  ["/replication", "Replication"],
  ["/repositories", "Repositories"],
  ["/ingest", "Ingest"],
  ["/search", "Search"],
  ["/indexer", "Search Indexer"],
  ["/fetchers", "Fetchers"],
  ["/span-engine", "Span engine"],
  ["/dependencies", "Dependencies"],
  ["/registry", "Container Registry"],
];

export default {
  name: "monofs",
  tests: [
    {
      name: "dashboard renders cluster overview",
      catalog: ["MFS-01", "MFS-02", "JRN-MFS-01", "JRN-NAV-03"],
      priority: "P0",
      tags: ["smoke", "monofs"],
      app: "monofs",
      timeout: 45000,
      async run(ctx) {
        await ctx.open("monofs", "/");
        await ctx.hasText("Dashboard", 20000);
        await ctx.settle(600);
        await ctx.checkLayout({ minText: 100, maxOverflow: 10, requireHeadings: true });
        await ctx.screenshot("monofs-dashboard");
        await ctx.a11ySnapshot("monofs-dashboard");
      },
    },
    {
      name: "primary pages render",
      catalog: ["MFS-03", "MFS-05", "MFS-06", "MFS-07", "JRN-MFS-01", "JRN-MFS-02", "JRN-MFS-03", "JRN-MFS-04", "JRN-MFS-05", "JRN-MFS-06", "JRN-NAV-03", "JRN-DEP-04"],
      priority: "P1",
      tags: ["monofs", "nav"],
      app: "monofs",
      timeout: 150000,
      async run(ctx) {
        const routes = [];
        for (const [route, heading] of ROUTES) {
          await ctx.open("monofs", route, { settle: 650 });
          await ctx.hasText(heading, 15000);
          await ctx.settle(300);
          const metrics = await ctx.checkLayout({ minText: 60, allowLoading: route === "/repositories" || route === "/fetchers", maxOverflow: 12, maxLoadMs: 15000 });
          routes.push({ route, textLength: metrics.textLength, overflow: metrics.horizontalOverflow });
        }
        await ctx.open("monofs", "/repositories", { settle: 600 });
        await ctx.screenshot("monofs-repositories");
        ctx.note("data", routes);
      },
    },
    {
      name: "mobile dashboard remains usable",
      catalog: ["MFS-01", "JRN-MFS-01"],
      priority: "P2",
      tags: ["monofs", "responsive"],
      app: "monofs",
      viewport: { width: 390, height: 844 },
      async run(ctx) {
        await ctx.open("monofs", "/");
        await ctx.hasText("Dashboard", 20000);
        await ctx.settle(400);
        await ctx.checkLayout({ minText: 80, maxOverflow: 12 });
        await ctx.screenshot("monofs-mobile-dashboard");
      },
    },
  ],
};
