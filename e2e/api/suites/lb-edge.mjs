export default {
  name: "lb-edge",
  tests: [
    {
      name: "LB Edge public/read contracts",
      catalog: ["JRN-API-LBE-02", "JRN-API-NAV-13", "API-LBE-01", "API-LBE-02", "API-LBE-03", "API-LBE-04", "API-LBE-05", "API-LBE-06", "API-LBE-07", "API-LBE-10", "API-LBE-12", "API-LBE-13", "API-LBE-14"],
      priority: "P1",
      smoke: true,
      tags: ["smoke", "lb-edge"],
      async run(ctx) {
        let health;
        try {
          health = await ctx.api("lbEdge", "/healthz", { auth: "none", timeout: 2500 });
        } catch (err) {
          ctx.skip(`LB Edge unreachable at ${ctx.config.urls.lbEdge}: ${err.message}`);
        }
        await ctx.expectStatus(health, [200], "lb-edge health");
        for (const [path, opts, expected] of [
          ["/ready", { auth: "none" }, [200, 404]],
          ["/metrics", { auth: "none" }, [200, 404]],
          ["/services", { auth: "none" }, [200]],
          ["/api/me", { auth: "auto" }, [200]],
          ["/api/overview", { auth: "auto" }, [200]],
          ["/api/routes", { auth: "auto" }, [200]],
          ["/api/drains", { auth: "auto" }, [200]],
          ["/api/does-not-exist", { auth: "auto" }, [404]],
        ]) {
          const res = await ctx.api("lbEdge", path, opts);
          await ctx.expectStatus(res, expected, `lb-edge ${path}`);
        }
        const routes = await ctx.apiJson("lbEdge", "/api/routes", [200]);
        const list = routes.json?.routes || routes.json || [];
        ctx.assert(Array.isArray(list), "lb-edge routes not an array");
        if (list.length) {
          const port = list[0].port || list[0].external_port || list[0].listener_port;
          if (port) {
            await ctx.expectStatus(await ctx.api("lbEdge", `/api/routes/${port}`), [200], "lb-edge route detail");
            await ctx.expectStatus(await ctx.api("lbEdge", "/api/routes/not-a-port"), [400], "lb-edge bad route port");
          }
        }
        const unknown = await ctx.api("lbEdge", "/api/does-not-exist");
        ctx.assert(typeof unknown.json?.error === "string", "lb-edge unknown API missing {error}");
      },
    },
    {
      name: "LB Edge drain, store persistence, and restore",
      catalog: ["JRN-API-LBE-01", "API-LBE-08", "API-LBE-09", "API-LBE-11"],
      priority: "P1",
      mutation: true,
      tags: ["lb-edge", "mutate"],
      async run(ctx) {
        const routes = await ctx.api("lbEdge", "/api/routes");
        if (routes.status !== 200) ctx.skip(`LB Edge routes unavailable (${routes.status})`);
        const list = routes.json?.routes || routes.json || [];
        const route = Array.isArray(list) ? list[0] : null;
        if (!route) ctx.skip("no LB Edge routes available to drain");
        const port = route.port || route.external_port || route.listener_port;
        if (!port) ctx.skip("route has no drainable listener port");
        const reason = `e2e ${ctx.fixtures.runId}`;
        const drain = await ctx.api("lbEdge", `/api/routes/${port}/drain`, { method: "POST", data: { reason, ttl: "30s" } });
        await ctx.expectStatus(drain, [200, 503], "route drain");
        if (drain.status === 503) {
          ctx.note("drain", "503 data plane not attached");
          return;
        }
        ctx.defer(async () => {
          await ctx.api("lbEdge", `/api/routes/${port}/restore`, { method: "POST", data: {} }).catch(() => {});
        });
        ctx.assert(drain.json?.status === "ok" || drain.json?.action === "drain", `route drain envelope unexpected: ${drain.text.slice(0, 180)}`);
        const drains = await ctx.apiJson("lbEdge", "/api/drains", [200]);
        ctx.assert((drains.json?.drains || []).some((d) => String(d.reason || "").includes(ctx.fixtures.runId)), "drain not present in drain store");
        const restore = await ctx.api("lbEdge", `/api/routes/${port}/restore`, { method: "POST", data: {} });
        await ctx.expectStatus(restore, [200], "route restore");
        const badAction = await ctx.api("lbEdge", `/api/routes/${port}/explode`, { method: "POST", data: {} });
        await ctx.expectStatus(badAction, [400, 404, 405], "route unknown action");
      },
    },
  ],
};
