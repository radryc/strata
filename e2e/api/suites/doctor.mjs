export default {
  name: "doctor",
  tests: [
    {
      name: "telemetry query contracts and limits",
      catalog: ["JRN-API-NAV-06", "JRN-API-TEL-01", "JRN-API-TEL-02", "JRN-API-TEL-05", "API-DOC-15", "API-DOC-16", "API-DOC-17", "API-DOC-18", "API-DOC-19", "API-DOC-20", "API-DOC-21", "API-DOC-22", "API-DOC-23", "API-DOC-24", "API-DOC-25", "API-DOC-26", "API-DOC-27", "API-DOC-29", "API-DOC-30", "API-DOC-31", "API-DOC-33", "API-DOC-37", "API-DOC-38", "API-DOC-39", "API-DOC-40", "API-DOC-41", "API-DOC-43", "API-DOC-48"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "telemetry"],
      timeout: 60000,
      async run(ctx) {
        const now = Math.floor(Date.now() / 1000);
        const q = await ctx.apiJson("doctor", "/api/v1/query?query=vector(1)&tenant=default", [200]);
        ctx.assert(q.json?.status === "success" && Array.isArray(q.json?.data?.result), "Prometheus query envelope invalid");
        const qr = await ctx.apiJson("doctor", `/api/v1/query_range?query=vector(1)&start=${now - 300}&end=${now}&step=60&tenant=default`, [200]);
        ctx.assert(qr.json?.status === "success" && qr.json?.data?.resultType, "Prometheus query_range envelope invalid");

        const logsServices = await ctx.apiJson("doctor", "/v1/logs/services?tenant=default", [200]);
        ctx.assert(Array.isArray(logsServices.json?.services), "logs services missing services[]");
        const logsSearch = await ctx.apiJson("doctor", "/v1/logs/search?tenant=default&limit=10", [200]);
        ctx.assert(Array.isArray(logsSearch.json?.results), "logs search missing results[]");
        const logsClamp = await ctx.api("doctor", "/v1/logs/search?tenant=default&limit=1001");
        await ctx.expectStatus(logsClamp, [200, 400, 422], "logs limit >1000");
        if (logsClamp.status === 200) ctx.assert((logsClamp.json?.results || []).length <= 1000, "logs limit >1000 was not clamped");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/logs/count?tenant=default", { method: "POST", data: {} }), [200], "logs count");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/logs/count?tenant=default", { method: "GET" }), [405], "logs count GET method guard");

        const traces = await ctx.apiJson("doctor", "/v1/traces/recent?tenant=default&limit=5", [200]);
        ctx.assert(Array.isArray(traces.json?.traces), "traces recent missing traces[]");
        const tracesClamp = await ctx.api("doctor", "/v1/traces/recent?tenant=default&limit=501");
        await ctx.expectStatus(tracesClamp, [200, 400, 422], "traces limit >500");
        if (tracesClamp.status === 200) ctx.assert((tracesClamp.json?.traces || []).length <= 500, "traces limit >500 was not clamped");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/traces/count?tenant=default", { method: "POST", data: {} }), [200], "traces count");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/traces/count?tenant=default", { method: "GET" }), [405], "traces count GET method guard");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/spans/search?tenant=default"), [200, 400], "spans search");
        await ctx.expectStatus(await ctx.api("doctor", "/api/search?tenant=default&limit=5"), [200], "Tempo search");
        await ctx.expectStatus(await ctx.api("doctor", "/api/search/tags?tenant=default"), [200], "Tempo tags");

        const sql = await ctx.api("doctor", "/v1/sql/query?tenant=default", {
          method: "POST",
          data: { dataset: "logs", query: "SELECT 1", limit: 1 },
        });
        await ctx.expectStatus(sql, [200, 400, 403, 422], "SQL query");
        if (sql.status === 200) ctx.assert(Array.isArray(sql.json?.nodes), "SQL response missing nodes[]");
        const bigSql = await ctx.api("doctor", "/v1/sql/query?tenant=default", {
          method: "POST",
          data: { dataset: "logs", query: `SELECT 1 -- ${"x".repeat(33000)}` },
        });
        await ctx.expectStatus(bigSql, [400, 413, 422], "SQL query >32KiB");
        const wideSql = await ctx.api("doctor", "/v1/sql/query?tenant=default", {
          method: "POST",
          data: { dataset: "logs", query: "SELECT 1", from: "2026-01-01T00:00:00Z", to: "2026-12-16T00:00:00Z" },
        });
        await ctx.expectStatus(wideSql, [400, 422], "SQL range >7d");

        const range = await ctx.api("doctor", `/v1/metrics/range?tenant=default&metric=up&from=${now - 300}&to=${now}`);
        await ctx.expectStatus(range, [200, 400, 422], "metrics range");
        for (const path of [
          "/api/v1/label/__name__/values?tenant=default",
          "/api/v1/labels?tenant=default",
          "/api/v1/metadata?tenant=default&metric=up",
          "/v1/services/discover?tenant=default",
          "/v1/services/suggest?tenant=default&q=doctor",
          "/v1/federation/status?tenant=default",
          "/v1/federation/targets?tenant=default&limit=5",
          "/v1/proxy/endpoints?tenant=default&limit=5",
          "/loki/api/v1/labels?tenant=default",
          "/loki/api/v1/status/buildinfo?tenant=default",
          "/api/v1/series?match[]=up&tenant=default",
        ]) {
          const res = await ctx.api("doctor", path, { timeout: path.includes("/api/v1/metadata") ? 40000 : 15000 });
          await ctx.expectStatus(res, [200, 400, 422, 503], `doctor ${path}`);
          ctx.assert(!/<html|<!doctype html/i.test(res.text), `doctor ${path} returned HTML instead of API response`);
        }
        // Sentinel/Tempo metric endpoints admitted even when query is empty/invalid.
        await ctx.expectStatus(await ctx.api("doctor", "/v1/traces/recent?tenant=default&cursor=not-a-cursor"), [200, 400], "traces bad cursor");
        await ctx.expectStatus(await ctx.api("doctor", "/api/v1/query_range?query=vector(1)&start=0&end=99999999999&step=1&tenant=default"), [400, 422], "prometheus >11000 points");
      },
    },
    {
      name: "operational read endpoints and shapes",
      catalog: ["JRN-API-TEL-03", "JRN-API-NAV-08", "API-DOC-07", "API-DOC-08", "API-DOC-09", "API-DOC-10", "API-DOC-11", "API-DOC-13", "API-DOC-14", "API-DOC-49", "API-DOC-50", "API-DOC-52", "API-DOC-53", "API-DOC-54", "API-DOC-55", "API-DOC-56", "API-DOC-57", "API-DOC-58"],
      priority: "P1",
      smoke: true,
      tags: ["telemetry", "read"],
      async run(ctx) {
        const checks = [
          ["/v1/access/metrics/preview?tenant=default", [200]],
          ["/v1/quota?tenant=default", [200]],
          ["/v1/cache/stats?tenant=default", [200]],
          ["/v1/access/metrics/rejected?tenant=default&limit=5", [200, 503]],
          ["/v1/prefetch/candidates?tenant=default", [405]],
          ["/v1/display-profiles", [200]],
          ["/v1/display-profiles/effective", [200]],
          ["/v1/errors?tenant=default&partition=doctor", [200]],
          ["/v1/profiles/services?tenant=default&partition=doctor", [200]],
          ["/v1/profiles/summary?tenant=default&partition=doctor", [200]],
          ["/v1/backup/catalog", [200]],
          ["/v1/rum/summary?tenant=default", [200]],
          ["/rum.js", [200]],
          ["/v1/dashboards?tenant=default", [200]],
          ["/v1/dashboards/export?tenant=default", [200, 400]],
          ["/v1/audit/status", [200, 403, 503]],
          ["/v1/audit/events?tenant=default&limit=5", [200, 403, 503]],
        ];
        for (const [path, expected] of checks) {
          const res = await ctx.api("doctor", path);
          await ctx.expectStatus(res, expected, `doctor ${path}`);
          if (res.status === 200 && /\/v1\/dashboards\?/.test(path)) {
            ctx.assert(Array.isArray(res.json?.dashboards), "dashboards response missing dashboards[]");
          }
        }
        await ctx.expectStatus(await ctx.api("doctor", "/v1/prefetch/candidates?tenant=default", { method: "POST", data: { candidates: [] } }), [200, 400, 403, 503], "prefetch candidates POST");
        const rum = await ctx.api("doctor", "/v1/rum/ingest", {
          method: "POST",
          data: { tenant: "default", events: [{ name: "e2e", type: "page_view", url: "/e2e", value: 1 }] },
        });
        await ctx.expectStatus(rum, [200, 202, 400, 403], "RUM ingest");
        const catalog = await ctx.apiJson("doctor", "/v1/backup/catalog", [200]);
        ctx.assert(Array.isArray(catalog.json?.catalog), "backup catalog missing catalog[]");
      },
    },
    {
      name: "dashboard CRUD, versions, If-Match conflict, import/export",
      catalog: ["JRN-API-NAV-07", "JRN-API-DASH-01", "JRN-API-DASH-02", "JRN-API-DASH-03", "JRN-DASH-01", "JRN-DASH-02", "JRN-DASH-03", "API-DOC-49", "API-DOC-50", "API-DOC-51"],
      priority: "P1",
      mutation: true,
      tags: ["dashboards", "cas"],
      async run(ctx) {
        const id = ctx.prefix("dashboard");
        const doc = {
          version: "doctor.dashboard/v1",
          id,
          title: "E2E contract dashboard",
          tenant: "default",
          tags: ["e2e"],
          partitions: ["doctor"],
        };
        const put = await ctx.api("doctor", `/v1/dashboards/default/${id}`, { method: "PUT", data: doc });
        await ctx.expectStatus(put, [200], "dashboard PUT");
        ctx.defer(async () => {
          await ctx.api("doctor", `/v1/dashboards/default/${id}`, { method: "DELETE" }).catch(() => {});
        });
        const got = await ctx.api("doctor", `/v1/dashboards/default/${id}`);
        await ctx.expectStatus(got, [200], "dashboard GET");
        ctx.equal(got.json?.id, id, "dashboard id");
        ctx.assert(got.json?.meta?.versionId, "dashboard GET missing meta.versionId");

        const versions = await ctx.apiJson("doctor", `/v1/dashboards/default/${id}/versions`, [200]);
        ctx.assert(Array.isArray(versions.json?.versions) && versions.json.versions.length >= 1, "dashboard versions missing");
        const stale = await ctx.api("doctor", `/v1/dashboards/default/${id}`, {
          method: "PUT",
          headers: { "If-Match": "stale-version" },
          data: { ...doc, title: "stale update" },
        });
        await ctx.expectStatus(stale, [409, 412], "dashboard stale If-Match");

        const exportYaml = await ctx.api("doctor", `/v1/dashboards/default/${id}?format=yaml&download=1`);
        await ctx.expectStatus(exportYaml, [200], "dashboard export yaml");
        ctx.assert(exportYaml.text.includes(id), "dashboard YAML export missing id");
        const exportJson = await ctx.api("doctor", `/v1/dashboards/default/${id}?format=json&download=1`);
        await ctx.expectStatus(exportJson, [200], "dashboard export json");
        const importedId = ctx.prefix("dash-import");
        const imported = await ctx.api("doctor", "/v1/dashboards/import?tenant=default", {
          method: "POST",
          data: { ...doc, id: importedId, title: "E2E imported dashboard" },
        });
        await ctx.expectStatus(imported, [200, 201], "dashboard import");
        ctx.defer(async () => {
          await ctx.api("doctor", `/v1/dashboards/default/${importedId}`, { method: "DELETE" }).catch(() => {});
        });
        const invalidImport = await ctx.api("doctor", "/v1/dashboards/import?tenant=default", {
          method: "POST",
          data: { version: "doctor.dashboard/v1", id: "bad", title: "", widgets: "not-an-array" },
        });
        await ctx.expectStatus(invalidImport, [400, 422], "dashboard invalid import");
        const del = await ctx.api("doctor", `/v1/dashboards/default/${id}`, { method: "DELETE" });
        await ctx.expectStatus(del, [200], "dashboard DELETE");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/dashboards/default/${id}`), [404], "dashboard GET after delete");
      },
    },
  ],
};
