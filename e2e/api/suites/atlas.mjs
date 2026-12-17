import crypto from "node:crypto";

export default {
  name: "atlas",
  tests: [
    {
      name: "Atlas read catalog, CAS metadata, and gateway auth errors",
      catalog: ["JRN-API-ATL-01", "JRN-API-ATL-02", "JRN-API-ATL-03", "JRN-API-NAV-14", "JRN-API-NAV-15", "API-ATL-01", "API-ATL-02", "API-ATL-03", "API-ATL-04", "API-ATL-09", "API-ATL-10", "API-ATL-11", "API-ATL-12", "API-ATL-13", "API-ATL-14", "API-ATL-15", "API-ATL-16", "API-ATL-17", "API-ATL-18", "API-ATL-19", "API-ATL-20", "API-ATL-21", "API-ATL-22", "API-ATLGW-01", "API-ATLGW-02"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "atlas"],
      async run(ctx) {
        for (const [path, expected] of [
          ["/healthz", [200]],
          ["/readyz", [200, 503]],
          ["/v1/pools", [200]],
          ["/v1/poolsets", [200]],
          ["/v1/rates", [200]],
          ["/v1/commitments", [200]],
          ["/v1/workloads", [200]],
          ["/v1/keys", [200]],
          ["/v1/does-not-exist", [404]],
        ]) {
          const res = await ctx.api("atlas", path, { auth: path.startsWith("/health") || path.startsWith("/ready") ? "none" : "token" });
          await ctx.expectStatus(res, expected, `atlas ${path}`);
        }
        const pools = await ctx.apiJson("atlas", "/v1/pools", [200]);
        ctx.assert(Array.isArray(pools.json) && pools.json.length > 0, "atlas pools empty");
        const poolName = pools.json[0].metadata?.name;
        ctx.assert(poolName, "atlas pool missing metadata.name");
        const pool = await ctx.api("atlas", `/v1/pools/${encodeURIComponent(poolName)}`);
        await ctx.expectStatus(pool, [200], "atlas pool detail");
        ctx.assert(Boolean(pool.headers["x-atlas-versionid"] || pool.json?.metadata?.versionId), "atlas pool detail missing version id header/field");
        const badEpoch = await ctx.api("atlas", `/v1/decisions/default/doctor/does-not-exist?epoch=not-a-number`);
        await ctx.expectStatus(badEpoch, [400, 404], "atlas decisions invalid epoch");
        const simBad = await ctx.api("atlas", "/v1/simulate", { method: "POST", data: {} });
        await ctx.expectStatus(simBad, [400, 422], "atlas simulate missing fields");
        const events = await ctx.api("doctor", "/v1/atlas/events?tenant=default");
        await ctx.expectStatus(events, [200, 400], "doctor atlas events timeline");

        const gwHealth = await ctx.api("atlasGateway", "/healthz", { auth: "none" });
        await ctx.expectStatus(gwHealth, [200], "atlas gateway health");
        await ctx.expectStatus(await ctx.api("atlasGateway", "/readyz", { auth: "none" }), [200], "atlas gateway readyz");
        const missing = await ctx.api("atlasGateway", "/v1/chat/completions", { method: "POST", auth: "none", data: { model: "gpt-4o-mini", messages: [] } });
        await ctx.expectStatus(missing, [401], "atlas gateway missing key");
        ctx.assert(missing.json?.error?.code === "missing_api_key", `atlas gateway missing key code: ${missing.text.slice(0, 160)}`);
        const invalid = await ctx.api("atlasGateway", "/v1/chat/completions", { method: "POST", auth: "none", bearer: "e2e-invalid-key", data: { model: "gpt-4o-mini", messages: [] } });
        await ctx.expectStatus(invalid, [401], "atlas gateway invalid key");
        ctx.assert(invalid.json?.error?.code === "invalid_api_key", `atlas gateway invalid key code: ${invalid.text.slice(0, 160)}`);
      },
    },
    {
      name: "Atlas key lifecycle, freeze/unfreeze, gateway model allowlist",
      catalog: ["JRN-API-DEP-05", "API-ATL-05", "API-ATL-06", "API-ATL-07", "API-ATL-08", "API-ATL-17", "API-ATL-18", "API-ATL-19", "API-ATL-20", "API-ATL-21", "API-ATLGW-02"],
      priority: "P1",
      mutation: true,
      tags: ["atlas", "mutate"],
      async run(ctx) {
        const { fixtures } = ctx;
        const keyId = fixtures.prefix("key");
        const rawKey = `e2e-raw-${fixtures.runId}`;
        const keyHash = crypto.createHash("sha256").update(rawKey).digest("hex");
        const poolSets = await ctx.apiJson("atlas", "/v1/poolsets", [200]);
        const poolSet = (poolSets.json || [])[0]?.metadata?.name || "default";
        const created = await ctx.api("atlas", "/v1/keys", {
          method: "POST",
          data: { keyId, tenant: "default", partition: "doctor", keyHashSha256: keyHash, allowedModels: ["gpt-4o-mini"], allowedPoolSets: [poolSet], enabled: true },
        });
        await ctx.expectStatus(created, [200, 201], "atlas key create");
        ctx.defer(async () => { await ctx.api("atlas", `/v1/keys/default/${encodeURIComponent(keyId)}`, { method: "DELETE" }).catch(() => {}); });
        const blocked = await ctx.api("atlasGateway", "/v1/chat/completions", {
          method: "POST",
          auth: "none",
          bearer: rawKey,
          data: { model: "blocked-model", messages: [] },
        });
        await ctx.expectStatus(blocked, [403, 503], "atlas gateway blocked model");
        if (blocked.status === 403) ctx.assert(blocked.json?.error?.code === "model_not_allowed", `gateway model block code: ${blocked.text.slice(0, 160)}`);
        const revoked = await ctx.api("atlas", `/v1/keys/default/${encodeURIComponent(keyId)}`, { method: "DELETE" });
        await ctx.expectStatus(revoked, [200], "atlas key revoke");

        const reason = `e2e-${fixtures.runId}`;
        const frozen = await ctx.api("atlas", "/v1/freeze", { method: "POST", data: { reason, partition: "doctor" } });
        await ctx.expectStatus(frozen, [200, 201], "atlas partition freeze");
        ctx.defer(async () => { await ctx.api("atlas", "/v1/unfreeze", { method: "POST", data: { partition: "doctor" } }).catch(() => {}); });
        await ctx.expectStatus(await ctx.api("atlas", "/v1/unfreeze", { method: "POST", data: { partition: "doctor" } }), [200], "atlas partition unfreeze");
        const badFreeze = await ctx.api("atlas", "/v1/freeze", { method: "POST", data: {} });
        await ctx.expectStatus(badFreeze, [400, 422], "atlas freeze missing reason");
      },
    },
  ],
};
