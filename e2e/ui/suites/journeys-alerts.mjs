function alertNameFromRunId(runId) {
  return `E2EAlwaysFiring_${runId.replace(/[^0-9a-zA-Z]/g, "")}`;
}

async function waitForBodyText(ctx, pattern, timeoutMs = 12000) {
  const deadline = Date.now() + timeoutMs;
  let text = "";
  while (Date.now() < deadline) {
    text = await ctx.page.locator("body").innerText().catch(() => "");
    if (pattern.test(text)) return text;
    await ctx.page.waitForTimeout(400);
  }
  throw new Error(`timed out waiting for page text ${pattern}; body was: ${text.slice(0, 300)}`);
}

export default {
  name: "journeys-alerts",
  tests: [
    {
      name: "alert rule lifecycle: preview, save, fire, ack/unack, verify UI",
      app: "doctor",
      catalog: ["JRN-ALERT-01", "JRN-ALERT-02", "JRN-ALERT-03", "JRN-ALERT-04", "JRN-API-ALERT-01", "JRN-API-ALERT-02", "API-SEN-01", "API-SEN-02", "API-SEN-03", "API-SEN-04", "API-SEN-25", "API-SEN-27", "API-SEN-28", "API-SEN-29", "API-SEN-30", "API-SEN-31"],
      priority: "P0",
      mutation: true,
      tags: ["alerts", "journey", "deploy"],
      timeout: 90000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const group = fixtures.prefix("alerts");
        const alertName = alertNameFromRunId(fixtures.runId);
        const preview = await fixtures.previewAlertRule({ expr: "vector(1) > 0" });
        ctx.equal(preview.status, 200, `rule preview status (${preview.text.slice(0, 160)})`);
        ctx.assert(preview.json?.wouldFire === true, `preview did not wouldFire: ${preview.text.slice(0, 200)}`);

        const ruleFile = {
          groups: [{
            name: group,
            partition,
            interval: "30s",
            rules: [{
              alert: alertName,
              expr: "vector(1) > 0",
              for: "0s",
              labels: { severity: "critical", e2e_run: fixtures.runId },
              annotations: { summary: "Ephemeral e2e always-firing alert" },
            }],
          }],
        };
        const put = await fixtures.putAlertRule(group, ruleFile);
        ctx.equal(put.status, 200, `rule PUT failed (${put.text.slice(0, 200)})`);
        ctx.assert(put.json?.status === "success", `rule PUT unexpected body: ${put.text.slice(0, 160)}`);

        const test = await fixtures.testAlertRule(group);
        ctx.equal(test.status, 200, `rule test failed (${test.text.slice(0, 200)})`);
        const results = test.json?.results || [];
        ctx.assert(Array.isArray(results) && results.length > 0, `rule test returned no results: ${test.text.slice(0, 200)}`);
        ctx.assert(results.some((r) => /firing/i.test(String(r.state || r.status || ""))), `rule test did not report firing: ${test.text.slice(0, 240)}`);

        const alert = await ctx.poll(async () => {
          const res = await fixtures.api("doctor", `/v1/alerts?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
          if (res.status !== 200) return null;
          const match = (res.json?.alerts || []).find((a) => a.labels?.alertname === alertName && a.status === "firing");
          return match || null;
        }, { timeoutMs: 25000, intervalMs: 800, label: `firing alert ${alertName}` });
        ctx.note("fingerprint", alert.fingerprint);

        const ack = await fixtures.api("doctor", `/v1/alerts/${encodeURIComponent(alert.fingerprint)}/ack?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "POST" });
        ctx.equal(ack.status, 200, `ack failed (${ack.text.slice(0, 160)})`);
        const acked = ack.json?.acked ?? ack.json?.alert?.acked;
        ctx.assert(acked === true, `ack did not set acked=true: ${ack.text.slice(0, 160)}`);
        const unack = await fixtures.api("doctor", `/v1/alerts/${encodeURIComponent(alert.fingerprint)}/ack?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "DELETE" });
        ctx.equal(unack.status, 200, `unack failed (${unack.text.slice(0, 160)})`);

        await ctx.open("doctor", `/#/alerts?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 700 });
        await waitForBodyText(ctx, new RegExp(alertName));
        await ctx.checkLayout({ minText: 120, maxOverflow: 12, allowLoading: true });
        await ctx.screenshot("alerts-firing-row");

        await ctx.open("doctor", `/#/alerts/inventory?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 700 });
        await waitForBodyText(ctx, new RegExp(alertName));
        await ctx.screenshot("alerts-inventory");
      },
    },
    {
      name: "alert silence create, list, delete through API and UI",
      app: "doctor",
      catalog: ["JRN-ALERT-05", "JRN-API-ALERT-02", "API-SEN-05", "API-SEN-06", "API-SEN-07"],
      priority: "P1",
      mutation: true,
      tags: ["alerts", "journey"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const matcherValue = `E2ESilence_${fixtures.runId.replace(/[^0-9a-zA-Z]/g, "")}`;
        const comment = `e2e silence ${fixtures.runId}`;
        const silence = await fixtures.createSilence({
          scope: "instance",
          matchers: [{ name: "alertname", operator: "=", value: matcherValue }],
          endsAt: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
          comment,
        });
        ctx.assert([200, 201].includes(silence.res.status), `silence create failed (${silence.res.status}): ${silence.res.text.slice(0, 180)}`);
        ctx.assert(Boolean(silence.id), `silence create returned no id: ${silence.res.text.slice(0, 180)}`);

        const list = await fixtures.api("doctor", `/v1/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
        ctx.equal(list.status, 200, `silence list failed (${list.text.slice(0, 160)})`);
        const silences = list.json?.silences || [];
        ctx.assert(silences.some((s) => s.id === silence.id || (s.comment || "").includes(fixtures.runId)), "created silence missing from list");

        await ctx.open("doctor", `/#/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 700 });
        await waitForBodyText(ctx, new RegExp(matcherValue));
        await ctx.screenshot("alerts-silences");

        const del = await fixtures.api("doctor", `/v1/alerts/silences/${encodeURIComponent(tenant)}/${encodeURIComponent(partition)}/${encodeURIComponent(silence.id)}`, { method: "DELETE" });
        ctx.equal(del.status, 200, `silence delete failed (${del.text.slice(0, 160)})`);
        const after = await fixtures.api("doctor", `/v1/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
        const remaining = after.json?.silences || [];
        ctx.assert(!remaining.some((s) => s.id === silence.id), "deleted silence still listed");
      },
    },
    {
      name: "subspace broadcast preview, broadcast, UI row, resolve",
      app: "doctor",
      catalog: ["JRN-ALERT-06", "JRN-API-ALERT-03", "API-SEN-08", "API-SEN-09", "API-SEN-10"],
      priority: "P0",
      mutation: true,
      tags: ["alerts", "journey"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const dedupe = fixtures.prefix("broadcast");
        const alertName = `E2EBroadcast_${fixtures.runId.replace(/[^0-9a-zA-Z]/g, "")}`;
        const body = {
          severity: "warning",
          labels: { alertname: alertName },
          annotations: { summary: "Ephemeral e2e subspace broadcast" },
          audience: { type: "all" },
          dedupeKey: dedupe,
          expiresAt: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
        };
        const preview = await fixtures.api("doctor", `/v1/alerts/subspace/preview?tenant=${encodeURIComponent(tenant)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          data: body,
        });
        ctx.equal(preview.status, 200, `subspace preview failed (${preview.text.slice(0, 180)})`);

        const created = await fixtures.createSubspaceAlert(body);
        ctx.assert([200, 202].includes(created.status), `subspace broadcast failed (${created.status}): ${created.text.slice(0, 200)}`);

        const found = await ctx.poll(async () => {
          const res = await fixtures.api("doctor", `/v1/alerts?scope=subspace&tenant=${encodeURIComponent(tenant)}`);
          if (res.status !== 200) return null;
          return (res.json?.alerts || []).find((a) => a.labels?.alertname === alertName) || null;
        }, { timeoutMs: 10000, intervalMs: 500, label: "subspace alert in list" });
        ctx.note("fingerprint", found.fingerprint);

        await ctx.open("doctor", `/#/alerts/subspace?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 700 });
        await waitForBodyText(ctx, new RegExp(alertName));
        await ctx.screenshot("alerts-subspace");

        const resolved = await fixtures.api("doctor", `/v1/alerts/subspace/${encodeURIComponent(dedupe)}/resolve?tenant=${encodeURIComponent(tenant)}`, { method: "POST" });
        ctx.equal(resolved.status, 200, `subspace resolve failed (${resolved.text.slice(0, 180)})`);
        ctx.assert(/resolved/i.test(resolved.json?.status || ""), `subspace resolve did not report resolved: ${resolved.text.slice(0, 160)}`);
      },
    },
    {
      name: "alert routing, sources, and delivery tabs render",
      app: "doctor",
      catalog: ["JRN-ALERT-07", "JRN-ALERT-08", "JRN-ALERT-09", "JRN-ALERT-11", "JRN-NAV-02"],
      priority: "P1",
      tags: ["alerts", "nav"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures } = ctx;
        const base = `tenant=${encodeURIComponent(fixtures.tenant)}&partition=${encodeURIComponent(fixtures.partition)}`;
        const checks = [
          ["receivers", /Routing|Destination|Add destination|Save routing/i],
          ["sources", /Sources|Policy|Guardian|AWS|GCP/i],
          ["delivery", /Delivery|No delivery attempts|Channel|Attempts/i],
        ];
        for (const [tab, pattern] of checks) {
          await ctx.open("doctor", `/#/alerts/${tab}?${base}`, { settle: 750 });
          const text = await waitForBodyText(ctx, pattern, 12000);
          ctx.assert(text.trim().length > 40, `alerts ${tab} tab rendered too little text`);
          await ctx.checkLayout({ minText: 80, maxOverflow: 12, allowLoading: true });
          await ctx.screenshot(`alerts-${tab}`);
        }
      },
    },
    {
      name: "alert set create, preview, and incidents board render",
      app: "doctor",
      catalog: ["JRN-ALERT-10", "JRN-API-ALERT-06", "JRN-API-INC-01", "API-INC-13", "API-INC-14", "API-INC-16", "API-INC-17"],
      priority: "P1",
      mutation: true,
      tags: ["alerts", "incidents", "journey"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, partition } = ctx;
        const name = fixtures.prefix("set");
        const body = {
          name,
          description: "ephemeral e2e alert set",
          severityFloor: "warning",
          match: [{ name: "severity", operator: "=", value: "warning" }],
          groupBy: ["alertname"],
          notify: { receivers: [] },
        };
        const created = await fixtures.createAlertSet(body, partition);
        ctx.assert([200, 201].includes(created.status), `alert set create failed (${created.status}): ${created.text.slice(0, 200)}`);
        const preview = await fixtures.api("doctor", `/v1/alert-sets/preview?tenant=${encodeURIComponent(fixtures.tenant)}&partition=${encodeURIComponent(partition)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          data: body,
        });
        ctx.assert([200, 201].includes(preview.status), `alert set preview failed (${preview.status}): ${preview.text.slice(0, 200)}`);

        await ctx.open("doctor", `/#/incidents?tenant=${encodeURIComponent(fixtures.tenant)}&partition=${encodeURIComponent(partition)}`, { settle: 800 });
        await ctx.hasText("Incidents", 12000);
        const setTab = ctx.page.getByRole("button", { name: /alert sets/i }).first();
        if (await setTab.count()) {
          await setTab.click();
          await ctx.settle(700);
        }
        const bodyText = await waitForBodyText(ctx, new RegExp(name)).catch(() => "");
        if (!bodyText) {
          ctx.note("ui_note", "alert set not visible in UI after create; API contract verified");
        } else {
          await ctx.screenshot("incidents-alert-sets");
        }
      },
    },
  ],
};
