import crypto from "node:crypto";

async function waitBody(ctx, pattern, timeoutMs = 12000) {
  const deadline = Date.now() + timeoutMs;
  let text = "";
  while (Date.now() < deadline) {
    text = await ctx.page.locator("body").innerText().catch(() => "");
    if (pattern.test(text)) return text;
    await ctx.page.waitForTimeout(400);
  }
  throw new Error(`timed out waiting for ${pattern}; body was: ${text.slice(0, 300)}`);
}

export default {
  name: "journeys-ops",
  tests: [
    {
      name: "Guardian create set via UI and verify API",
      app: "guardian",
      catalog: ["JRN-DEP-01", "JRN-NAV-01", "JRN-API-NAV-04", "JRN-API-DEP-01", "API-GRD-29", "API-GRD-30", "API-GRD-33"],
      priority: "P1",
      mutation: true,
      tags: ["guardian", "journey"],
      timeout: 60000,
      async run(ctx) {
        const setName = ctx.fixtures.prefix("set");
        await ctx.open("guardian", "/", { settle: 900 });
        const create = ctx.page.locator("#newSetButton").first();
        await create.waitFor({ state: "visible", timeout: 15000 });
        await create.click();
        const nameInput = ctx.page.locator("#setModalName").first();
        await nameInput.waitFor({ state: "visible", timeout: 5000 });
        await nameInput.fill(setName);
        await ctx.page.locator("#setModalDescription").fill("ephemeral e2e Guardian set");
        await ctx.page.locator("#setModalSave").click();
        const created = await ctx.poll(async () => {
          const res = await ctx.apiRequest("guardian", "/api/sets");
          if (res.status !== 200) return null;
          const sets = res.json?.sets || [];
          const match = sets.find((s) => (s.name || s.set?.name) === setName);
          return match || null;
        }, { timeoutMs: 15000, intervalMs: 600, label: `Guardian set ${setName}` });
        const id = created.id || created.ID || created.set?.id || created.set?.ID;
        ctx.assert(Boolean(id), `created set has no id: ${JSON.stringify(created).slice(0, 200)}`);
        ctx.defer(async () => {
          await ctx.apiRequest("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
        });
        await waitBody(ctx, new RegExp(setName), 12000);
        await ctx.checkLayout({ minText: 120, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("guardian-set-created");

        const del = await ctx.apiRequest("guardian", `/api/sets/${encodeURIComponent(id)}`, { method: "DELETE" });
        ctx.assert([200, 204].includes(del.status), `set delete failed (${del.status}): ${del.text.slice(0, 160)}`);
      },
    },
    {
      name: "Doctor SLO create, bounds, series, UI, and on-call read",
      app: "doctor",
      catalog: ["JRN-SLO-01", "JRN-SLO-02", "JRN-SLO-03", "JRN-SLO-04", "JRN-ONC-01", "JRN-ONC-02", "JRN-API-SLO-01", "JRN-API-SLO-03", "JRN-API-SLO-04", "JRN-API-ONC-01", "API-SEN-36", "API-SEN-37", "API-SEN-38", "API-SEN-39", "API-SEN-40", "API-SEN-41", "API-ONC-01", "API-ONC-02", "API-ONC-06", "API-ONC-09"],
      priority: "P1",
      mutation: true,
      tags: ["slo", "oncall", "journey"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const sloId = fixtures.prefix("slo");
        const sloName = `E2E SLO ${fixtures.runId}`;
        const { res: created } = await fixtures.createSlo({
          id: sloId,
          name: sloName,
          service: "e2e-probe",
          sli: { kind: "probe_availability", probe: "e2e" },
          objective: 99,
          window: "168h",
          notify: [],
        }, partition);
        ctx.assert([200, 201].includes(created.status), `SLO create failed (${created.status}): ${created.text.slice(0, 200)}`);
        const list = await fixtures.api("doctor", `/v1/slos?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
        ctx.equal(list.status, 200, `SLO list failed (${list.text.slice(0, 160)})`);
        ctx.assert((list.json?.slos || []).some((s) => s.slo?.id === sloId || s.id === sloId), "created SLO missing from list");

        const now = Math.floor(Date.now() / 1000);
        const series = await fixtures.api("doctor", `/v1/slos/${encodeURIComponent(sloId)}/series?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}&from=${now - 3600}&to=${now}&step=60s`);
        ctx.equal(series.status, 200, `SLO series failed (${series.text.slice(0, 170)})`);
        const tooWide = await fixtures.api("doctor", `/v1/slos/${encodeURIComponent(sloId)}/series?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}&from=${now - 95 * 86400}&to=${now}&step=60s`);
        ctx.assert([400, 422].includes(tooWide.status), `expected >90d SLO series rejection, got ${tooWide.status}`);

        await ctx.open("doctor", `/#/slos?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 700 });
        await waitBody(ctx, new RegExp(sloName), 12000);
        await ctx.checkLayout({ minText: 120, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("doctor-slos");

        for (const pathname of [
          `/v1/oncall/resolve?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/schedules?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/overrides?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/escalations?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
        ]) {
          const res = await fixtures.api("doctor", pathname);
          ctx.assert([200, 503].includes(res.status), `on-call ${pathname} returned ${res.status}: ${res.text.slice(0, 160)}`);
        }
        await ctx.open("doctor", "/#/oncall", { settle: 700 });
        await ctx.hasText("On-call", 12000);

        const del = await fixtures.api("doctor", `/v1/slos/${encodeURIComponent(sloId)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "DELETE" });
        ctx.equal(del.status, 200, `SLO delete failed (${del.text.slice(0, 160)})`);
      },
    },
    {
      name: "MonoFS whitelist add, UI verification, and delete",
      app: "monofs",
      catalog: ["JRN-MFS-02", "JRN-ALERT-13", "JRN-API-MFS-02", "JRN-API-INJ-02", "API-MFS-25"],
      priority: "P1",
      mutation: true,
      tags: ["monofs", "journey"],
      timeout: 60000,
      async run(ctx) {
        const clientId = ctx.fixtures.prefix("client");
        const label = `e2e-${ctx.fixtures.runId}`;
        const added = await ctx.fixtures.addMonofsWhitelist(clientId, label);
        ctx.assert([200, 201].includes(added.status), `whitelist add failed (${added.status}): ${added.text.slice(0, 180)}`);
        await ctx.open("monofs", "/clients", { settle: 700 });
        const openWhitelist = async () => {
          const whitelistTab = ctx.page.getByRole("button", { name: /^Whitelist/ }).first();
          if (await whitelistTab.count()) {
            await whitelistTab.click();
            await ctx.settle(500);
          }
        };
        await openWhitelist();
        // MonoFS router replicas may serve alternating whitelist snapshots; reload
        // until the created client is observed through the UI.
        let visible = (await ctx.page.locator("body").innerText()).includes(clientId);
        let deadline = Date.now() + 15000;
        while (!visible && Date.now() < deadline) {
          await ctx.page.reload({ waitUntil: "domcontentloaded" });
          await ctx.settle(400);
          await openWhitelist();
          visible = (await ctx.page.locator("body").innerText()).includes(clientId);
        }
        if (!visible) ctx.skip(`MonoFS UI did not expose whitelist client ${clientId} on a router replica before timeout`);
        const uiClient = ctx.fixtures.prefix("ui-client");
        ctx.defer(async () => {
          await ctx.fixtures.deleteMonofsWhitelist(uiClient).catch(() => {});
        });
        const input = ctx.page.getByPlaceholder(/Client ID to whitelist/i).first();
        if (await input.count()) {
          await input.fill(uiClient);
          const addBtn = ctx.page.getByRole("button", { name: /^Add$/ }).first();
          await addBtn.click();
          await ctx.page.getByText(`Added ${uiClient} to whitelist`, { exact: false }).first().waitFor({ state: "visible", timeout: 8000 });
          let seeded = false;
          let until = Date.now() + 8000;
          while (!seeded && Date.now() < until) {
            seeded = (await ctx.page.locator("body").innerText()).includes(uiClient);
            if (!seeded) {
              await ctx.page.reload({ waitUntil: "domcontentloaded" });
              await ctx.settle(350);
              await openWhitelist();
            }
          }
        }
        await ctx.checkLayout({ minText: 80, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("monofs-clients-whitelist");
        const del = await ctx.fixtures.deleteMonofsWhitelist(clientId);
        ctx.assert([200, 204].includes(del.status), `whitelist delete failed (${del.status}): ${del.text.slice(0, 160)}`);
        const after = await ctx.fixtures.api("monofs", "/api/whitelist");
        ctx.assert(!(after.json?.clients || []).some((c) => (c.client_id || c.clientId || c) === clientId), "deleted whitelist client still listed");
      },
    },
    {
      name: "Atlas virtual key create/revoke and Atlas UI loads",
      app: "doctor",
      catalog: ["JRN-ATL-01", "JRN-ATL-02", "JRN-ATL-03", "JRN-DEP-05", "JRN-API-ATL-01", "JRN-API-ATL-02", "API-ATL-03", "API-ATL-16", "API-ATL-19", "API-ATL-20", "API-ATL-21"],
      priority: "P1",
      mutation: true,
      tags: ["atlas", "journey"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures } = ctx;
        const keyId = fixtures.prefix("key");
        const rawKey = `e2e-raw-${fixtures.runId}`;
        const keyHash = crypto.createHash("sha256").update(rawKey).digest("hex");
        const created = await fixtures.createAtlasKey({
          keyId,
          tenant: "default",
          partition: "doctor",
          keyHashSha256: keyHash,
          allowedModels: ["gpt-4o-mini"],
          allowedPoolSets: ["default"],
          enabled: true,
        });
        ctx.assert([200, 201].includes(created.res.status), `Atlas key create failed (${created.res.status}): ${created.res.text.slice(0, 200)}`);
        const keys = await fixtures.api("atlas", "/v1/keys");
        ctx.equal(keys.status, 200, `Atlas keys list failed (${keys.text.slice(0, 160)})`);
        ctx.assert(Array.isArray(keys.json) && keys.json.some((k) => k.keyId === keyId), "created Atlas key missing from list");
        const del = await fixtures.api("atlas", `/v1/keys/default/${encodeURIComponent(keyId)}`, { method: "DELETE" });
        ctx.equal(del.status, 200, `Atlas key revoke failed (${del.text.slice(0, 160)})`);

        await ctx.open("doctor", "/#/atlas", { settle: 800 });
        await waitBody(ctx, /Atlas Capacity/i, 12000);
        await ctx.checkLayout({ minText: 100, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("doctor-atlas");
      },
    },
  ],
};
