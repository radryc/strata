export default {
  name: "monofs",
  tests: [
    {
      name: "MonoFS read endpoints and access policy contracts",
      catalog: ["JRN-API-MFS-01", "JRN-API-MFS-04", "JRN-API-DEP-04", "API-MFS-01", "API-MFS-02", "API-MFS-03", "API-MFS-07", "API-MFS-10", "API-MFS-12", "API-MFS-13", "API-MFS-15", "API-MFS-16", "API-MFS-17", "API-MFS-18", "API-MFS-19", "API-MFS-20", "API-MFS-22", "API-MFS-24", "API-MFS-27", "API-MFS-29", "API-MFS-33", "API-MFS-35", "API-MFS-37", "API-MFS-39", "API-MFS-41", "API-MFS-44", "API-MFS-45", "API-MFS-47", "API-MFS-48", "API-MFS-50"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "monofs"],
      timeout: 60000,
      async run(ctx) {
        const checks = [
          ["/api/auth/me", [200]],
          ["/api/status", [200]],
          ["/api/repositories", [200]],
          ["/api/routers", [200]],
          ["/api/clients", [200]],
          ["/api/local-clients", [200]],
          ["/api/guardian/clients", [200]],
          ["/api/guardian/local-clients", [200]],
          ["/api/fetchers", [200]],
          ["/api/fetchers/storage-objects", [200]],
          ["/api/fetchers/observability", [200]],
          ["/api/fetcher-key-status", [200]],
          ["/api/logengine", [200]],
          ["/api/span-engine", [200]],
          ["/api/access/enforce", [200]],
          ["/api/access/policy", [200, 401, 404]],
          ["/api/merge-requests", [200, 501]],
          ["/api/predictor", [200]],
          ["/api/bazel/status", [200]],
          ["/api/search/indexes", [200, 503]],
          ["/api/search/stats", [200]],
          ["/api/guardian/partitions", [200]],
          ["/api/registry/stats", [200]],
          ["/api/registry/repos", [200]],
          ["/api/dependencies", [200]],
          ["/api/pipelines", [200]],
          ["/api/pipelines/stats", [200]],
          ["/api/pipelines/workers", [200]],
          ["/api/pipelines/help", [200]],
          ["/api/workspace-sync/jobs", [200]],
          ["/api/workers/auto-refresh", [200]],
          ["/api/fs/ls?path=/", [200]],
        ];
        for (const [path, expected] of checks) {
          const res = await ctx.api("monofs", path);
          await ctx.expectStatus(res, expected, `monofs ${path}`);
          ctx.assert(res.json !== null || path === "/api/access/policy" || path === "/api/pipelines/help", `monofs ${path} did not return JSON`);
        }
        const search = await ctx.api("monofs", "/api/search", { method: "POST", data: { query: "", max_results: 5 } });
        await ctx.expectStatus(search, [200, 400, 405, 503], "monofs search");
        const badFile = await ctx.api("monofs", "/api/file/content", { method: "POST", data: {} });
        await ctx.expectStatus(badFile, [400, 422], "monofs file content missing fields");
        ctx.assert(/storage_id.*file_path|file_path.*storage_id/i.test(badFile.text) || typeof badFile.json?.message === "string" || typeof badFile.json?.error === "string", `monofs file content error did not explain missing fields: ${badFile.text.slice(0, 160)}`);
        const policy = await ctx.api("monofs", "/api/access/policy");
        if (policy.status === 200 && policy.headers.etag) {
          const cached = await ctx.api("monofs", "/api/access/policy", { headers: { "If-None-Match": policy.headers.etag } });
          ctx.assert([200, 304].includes(cached.status), `monofs access policy If-None-Match returned ${cached.status}`);
        }
      },
    },
    {
      name: "MonoFS whitelist add/toggle/delete round trip",
      catalog: ["JRN-API-MFS-02", "JRN-API-NAV-11", "JRN-API-MFS-03", "JRN-API-INJ-01", "JRN-API-INJ-02", "JRN-INJ-01", "JRN-INJ-02", "API-MFS-25", "API-MFS-26", "API-MFS-05", "API-MFS-06"],
      priority: "P1",
      mutation: true,
      tags: ["monofs", "mutate"],
      async run(ctx) {
        const clientId = ctx.prefix("client");
        const before = await ctx.apiJson("monofs", "/api/whitelist", [200]);
        const originalEnabled = Boolean(before.json?.enabled);
        ctx.defer(async () => {
          const cur = await ctx.api("monofs", "/api/whitelist").catch(() => null);
          if (cur?.status === 200 && Boolean(cur.json?.enabled) !== originalEnabled) {
            await ctx.api("monofs", "/api/whitelist/toggle", { method: "POST", data: { enabled: originalEnabled } }).catch(() => {});
          }
        });
        const add = await ctx.api("monofs", "/api/whitelist", { method: "POST", data: { client_id: clientId, label: "e2e" } });
        await ctx.expectStatus(add, [200, 201], "whitelist add");
        const list = await ctx.apiJson("monofs", "/api/whitelist", [200]);
        ctx.assert((list.json?.clients || []).some((c) => (c.client_id || c.clientId) === clientId), "added whitelist client missing");
        ctx.defer(async () => {
          await ctx.api("monofs", "/api/whitelist", { method: "DELETE", data: { client_id: clientId } }).catch(() => {});
        });
        await ctx.expectStatus(await ctx.api("monofs", "/api/whitelist/toggle", { method: "POST", data: { enabled: !originalEnabled } }), [200], "whitelist toggle on");
        await ctx.expectStatus(await ctx.api("monofs", "/api/whitelist/toggle", { method: "POST", data: { enabled: originalEnabled } }), [200], "whitelist toggle restore");
        await ctx.expectStatus(await ctx.api("monofs", "/api/whitelist", { method: "DELETE", data: { client_id: clientId } }), [200], "whitelist delete");
        const missingIngest = await ctx.api("monofs", "/api/ingest", { method: "POST", data: { source: "" } });
        await ctx.expectStatus(missingIngest, [400, 403, 422], "ingest missing source");
        const badRebalance = await ctx.api("monofs", "/api/rebalance", { method: "POST", data: {} });
        await ctx.expectStatus(badRebalance, [400, 403, 422], "rebalance missing storage_id");
      },
    },
  ],
};
