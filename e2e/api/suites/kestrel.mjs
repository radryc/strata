export default {
  name: "kestrel",
  tests: [
    {
      name: "Kestrel identity, projects, inbox, events, oncall contracts",
      catalog: ["JRN-API-COL-03", "JRN-COL-01", "JRN-COL-02", "JRN-COL-03", "JRN-COL-04", "API-KES-01", "API-KES-03", "API-KES-04", "API-KES-05", "API-KES-11", "API-KES-13", "API-KES-26", "API-KES-28", "API-KES-29", "API-KES-30", "API-KES-31", "API-KES-32"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "kestrel"],
      timeout: 60000,
      async run(ctx) {
        for (const [path, expected] of [
          ["/api/v1/me", [200]],
          ["/api/v1/meta", [200]],
          ["/api/v1/projects", [200]],
          ["/api/v1/inbox", [200]],
          ["/api/v1/events?limit=10", [200]],
          ["/api/v1/oncall", [200]],
        ]) {
          const res = await ctx.api("kestrel", path, { auth: "cookie" });
          await ctx.expectStatus(res, expected, `kestrel ${path}`);
          ctx.assert(res.json !== null, `kestrel ${path} did not return JSON`);
        }
        const projects = await ctx.apiJson("kestrel", "/api/v1/projects", [200], { auth: "cookie" });
        ctx.assert(Array.isArray(projects.json), "kestrel projects response is not an array");
        const unknown = await ctx.api("kestrel", "/api/v1/projects/does-not-exist", { auth: "cookie" });
        await ctx.expectStatus(unknown, [403, 404], "kestrel missing project");
        ctx.assert(typeof unknown.json?.error?.code === "string" && typeof unknown.json?.error?.message === "string", `kestrel error envelope invalid: ${unknown.text.slice(0, 200)}`);
        const badLimit = await ctx.api("kestrel", "/api/v1/events?limit=0", { auth: "cookie" });
        await ctx.expectStatus(badLimit, [200, 400, 422], "kestrel events limit=0");
        if (badLimit.status === 200) ctx.assert(Array.isArray(badLimit.json), "kestrel events limit=0 response is not an array");
        const invalidProject = await ctx.api("kestrel", "/api/v1/projects", { method: "POST", auth: "cookie", data: { key: "BAD KEY", name: "" } });
        await ctx.expectStatus(invalidProject, [400, 422], "kestrel invalid project create");
        const sync = await ctx.api("kestrel", "/api/v1/oncall/sync", { method: "POST", auth: "cookie" });
        await ctx.expectStatus(sync, [200, 400, 502], "kestrel oncall sync");
      },
    },
    {
      name: "Kestrel item and review read/negative contracts",
      catalog: ["JRN-API-COL-01", "JRN-API-COL-02", "JRN-API-NAV-12", "JRN-COL-01", "JRN-COL-02", "API-KES-02", "API-KES-06", "API-KES-07", "API-KES-08", "API-KES-09", "API-KES-10", "API-KES-12", "API-KES-14", "API-KES-15", "API-KES-16", "API-KES-17", "API-KES-18", "API-KES-19", "API-KES-20", "API-KES-21", "API-KES-22", "API-KES-23", "API-KES-24", "API-KES-25", "API-KES-27"],
      priority: "P1",
      tags: ["kestrel", "read"],
      async run(ctx) {
        const projects = await ctx.apiJson("kestrel", "/api/v1/projects", [200], { auth: "cookie" });
        const existing = Array.isArray(projects.json) && projects.json.length ? projects.json[0] : null;
        const missingIssue = await ctx.api("kestrel", "/api/v1/issues/e2e-nonexistent", { auth: "cookie" });
        await ctx.expectStatus(missingIssue, [403, 404], "kestrel missing issue");
        ctx.assert(typeof missingIssue.json?.error?.code === "string", "kestrel missing issue error envelope");
        const missingReview = await ctx.api("kestrel", "/api/v1/reviews/e2e-nonexistent", { auth: "cookie" });
        await ctx.expectStatus(missingReview, [403, 404], "kestrel missing review");
        if (!existing) {
          ctx.note("note", "no existing Kestrel project; enumerating empty project list only");
          return;
        }
        const key = existing.key || existing.Key;
        const p = encodeURIComponent(key);
        for (const [path, expected] of [
          [`/api/v1/projects/${p}`, [200]],
          [`/api/v1/projects/${p}/members`, [200]],
          [`/api/v1/projects/${p}/issues?limit=10`, [200]],
          [`/api/v1/projects/${p}/reviews?limit=10`, [200]],
        ]) {
          await ctx.expectStatus(await ctx.api("kestrel", path, { auth: "cookie" }), expected, `kestrel ${path}`);
        }
        const badIssues = await ctx.api("kestrel", `/api/v1/projects/${p}/issues?state=not-a-state`, { auth: "cookie" });
        await ctx.expectStatus(badIssues, [400, 422], "kestrel invalid issue state filter");
        const badKind = await ctx.api("kestrel", `/api/v1/projects/${p}/reviews?reviewKind=bogus`, { auth: "cookie" });
        await ctx.expectStatus(badKind, [400, 422], "kestrel invalid reviewKind filter");
      },
    },
  ],
};
