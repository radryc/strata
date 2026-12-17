export default {
  name: "guardian",
  tests: [
    {
      name: "Guardian read/registry/probes/flags/supply-chain/runbooks contracts",
      catalog: ["JRN-API-NAV-04", "JRN-API-NAV-05", "JRN-API-DEP-01", "JRN-API-INJ-03", "JRN-API-INJ-04", "JRN-API-SEC-01", "JRN-API-SEC-02", "JRN-API-SEC-03", "JRN-INJ-03", "JRN-INJ-04", "JRN-INJ-07", "JRN-SEC-01", "JRN-SEC-02", "JRN-API-DEP-02", "JRN-API-INJ-03", "JRN-API-INJ-04", "JRN-API-SEC-01", "JRN-API-SEC-02", "JRN-API-SEC-03", "JRN-API-TEL-05", "API-GRD-01", "API-GRD-02", "API-GRD-03", "API-GRD-05", "API-GRD-07", "API-GRD-08", "API-GRD-09", "API-GRD-11", "API-GRD-12", "API-GRD-13", "API-GRD-14", "API-GRD-15", "API-GRD-16", "API-GRD-18", "API-GRD-19", "API-GRD-20", "API-GRD-24", "API-GRD-25", "API-GRD-26", "API-GRD-29", "API-GRD-36", "API-GRD-37", "API-GRD-38", "API-GRD-40", "API-GRD-41", "API-GRD-42", "API-GRD-43", "API-GRD-45", "API-GRD-46", "API-GRD-48", "API-GRD-50", "API-GRD-55", "API-GRD-57", "API-GRD-58", "API-GRD-59", "API-GRD-61", "API-GRD-62", "API-GRD-63", "API-GRD-65", "API-GRD-68", "API-GRD-70", "API-GRD-71", "API-GRD-73", "API-GRD-74", "API-GRD-75", "API-GRD-76", "API-GRD-77", "API-GRD-78"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "guardian"],
      timeout: 60000,
      async run(ctx) {
        // Token-friendly M2M/read endpoints.
        for (const [path, expected] of [
          ["/api/m2m/overview", [200]],
          ["/api/m2m/partitions", [200]],
          ["/api/m2m/partitions/doctor", [200]],
          ["/api/m2m/pushers", [200]],
          ["/api/m2m/federation/partitions", [200]],
          ["/api/v1/status/buildinfo", [200]],
        ]) {
          const res = await ctx.api("guardian", path, { auth: path.startsWith("/api/m2m/") ? "token" : "cookie" });
          await ctx.expectStatus(res, expected, `guardian ${path}`);
        }
        const cookieChecks = [
          "/api/me",
          "/api/overview",
          "/api/catalog",
          "/api/display-profiles",
          "/api/display-profiles/effective",
          "/api/partitions",
          "/api/partitions/doctor",
          "/api/partitions/doctor/topology",
          "/api/partitions/doctor/rollouts",
          "/api/partitions/doctor/history",
          "/api/partitions/doctor/intents/query/activity",
          "/api/rollouts?all=true",
          "/api/sets",
          "/api/traffic/loadbalancers",
          "/api/probes",
          "/api/observability/identities",
          "/api/pushers",
          "/api/pushers/summary",
          "/api/repos",
          "/api/repos/native",
          "/api/scans",
          "/api/aws/unmanaged",
          "/api/runbooks",
          "/api/supplychain/policy",
          "/api/supplychain/waivers",
        ];
        for (const path of cookieChecks) {
          const res = await ctx.api("guardian", path, { auth: "cookie" });
          await ctx.expectStatus(res, [200, 400, 404], `guardian ${path}`);
          ctx.assert(!/<html|<!doctype html/i.test(res.text), `guardian ${path} returned HTML`);
        }
        await ctx.expectStatus(await ctx.api("guardian", "/api/partitions/does-not-exist", { auth: "cookie" }), [404], "guardian invisible partition");
        for (const [path, expected] of [
          ["/api/flags?tenant=default&partition=doctor", [200, 400, 502]],
          ["/api/flags/evaluate?flagKey=e2e&partition=doctor&tenant=default", [200, 400, 502]],
          ["/api/runbooks/match?partition=doctor&alert=E2E", [200]],
          ["/api/supplychain/attestations?tenant=default&repo=e2e&digest=sha256:e2e", [400, 404]],
        ]) {
          const res = await ctx.api("guardian", path, { auth: "cookie" });
          await ctx.expectStatus(res, expected, `guardian ${path}`);
        }
        // Access policy ETag/304 using internal token.
        const internalToken = ctx.config.auth.tokens.guardianInternal;
        const policy = await ctx.api("guardian", "/api/access/policy", { auth: "cookie", headers: { "X-Guardian-Internal-Token": internalToken } });
        await ctx.expectStatus(policy, [200, 503], "guardian access policy");
        if (policy.status === 200 && policy.headers.etag) {
          const cached = await ctx.api("guardian", "/api/access/policy", { auth: "cookie", headers: { "X-Guardian-Internal-Token": internalToken, "If-None-Match": policy.headers.etag } });
          ctx.assert([200, 304].includes(cached.status), `guardian access policy If-None-Match returned ${cached.status}`);
        }
        // Validation/negative paths do not mutate state.
        const invalidValidate = await ctx.api("guardian", "/api/partitions/doctor/validate", { method: "POST", auth: "cookie", data: {} });
        await ctx.expectStatus(invalidValidate, [200, 400, 422], "guardian invalid bundle validate");
        ctx.assert(invalidValidate.json !== null, "guardian validate did not return JSON");
        const invalidScan = await ctx.api("guardian", "/api/scans", { method: "POST", auth: "cookie", data: {} });
        await ctx.expectStatus(invalidScan, [400, 422], "guardian scan missing pusher");
      },
    },
    {
      name: "Guardian set CRUD with cleanup and wrong-origin safety",
      catalog: ["JRN-API-NAV-04", "API-GRD-15", "API-GRD-16", "API-GRD-29", "API-GRD-30", "API-GRD-31", "API-GRD-32", "API-GRD-33", "API-GRD-34", "API-GRD-35"],
      priority: "P1",
      mutation: true,
      tags: ["guardian", "mutate"],
      async run(ctx) {
        const name = ctx.prefix("api-set");
        const created = await ctx.api("guardian", "/api/sets", { method: "POST", auth: "cookie", data: { name, description: "e2e api set" } });
        await ctx.expectStatus(created, [200, 201], "guardian set create");
        const id = created.json?.id || created.json?.set?.id || created.json?.set?.ID;
        ctx.assert(Boolean(id), `guardian set create missing id: ${created.text.slice(0, 180)}`);
        ctx.defer(async () => { await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE", auth: "cookie" }).catch(() => {}); });
        const list = await ctx.apiJson("guardian", "/api/sets", [200], { auth: "cookie" });
        ctx.assert((list.json?.sets || []).some((s) => (s.id || s.ID) === id), "created guardian set missing from list");
        await ctx.expectStatus(await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { auth: "cookie" }), [200], "guardian set get");
        await ctx.expectStatus(await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "PATCH", auth: "cookie", data: { description: "updated" } }), [200], "guardian set patch");
        const badOrigin = await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE", auth: "cookie", origin: "http://evil.example", referer: "http://evil.example/" });
        await ctx.expectStatus(badOrigin, [400, 401, 403], "guardian set wrong-origin delete");
        await ctx.expectStatus(await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE", auth: "cookie" }), [200, 204], "guardian set delete");
        await ctx.expectStatus(await ctx.api("guardian", `/api/sets/${encodeURIComponent(id)}`, { auth: "cookie" }), [404], "guardian deleted set get");
      },
    },
  ],
};
