function alertName(ctx) {
  return `E2EApiAlert_${ctx.fixtures.runId.replace(/[^0-9a-zA-Z]/g, "")}`;
}

export default {
  name: "sentinel",
  tests: [
    {
      name: "alerting read/capability/rule contracts",
      catalog: ["JRN-API-ALERT-01", "JRN-API-ALERT-04", "JRN-API-ALERT-05", "JRN-API-ALERT-07", "JRN-API-ALERT-08", "API-SEN-01", "API-SEN-02", "API-SEN-05", "API-SEN-11", "API-SEN-12", "API-SEN-13", "API-SEN-14", "API-SEN-16", "API-SEN-17", "API-SEN-18", "API-SEN-19", "API-SEN-22", "API-SEN-23", "API-SEN-24", "API-SEN-25", "API-SEN-26", "API-SEN-29", "API-SEN-30", "API-SEN-32", "API-SEN-33", "API-SEN-34", "API-SEN-35", "API-AM-01", "API-AM-02", "API-AM-03", "API-AM-04", "API-AM-05"],
      priority: "P0",
      smoke: true,
      tags: ["smoke", "alerts"],
      async run(ctx) {
        const p = ctx.partition;
        const base = `?tenant=${encodeURIComponent(ctx.tenant)}&partition=${encodeURIComponent(p)}`;
        for (const [path, expected] of [
          [`/v1/alerts${base}`, [200]],
          [`/v1/alerts/silences${base}`, [200]],
          [`/v1/alerts/capabilities${base}`, [200]],
          [`/v1/alerts/summary?tenant=${encodeURIComponent(ctx.tenant)}`, [200]],
          [`/v1/alerts/sources${base}`, [200]],
          [`/v1/alerts/sources/aws/policy${base}`, [200]],
          [`/v1/alerts/sources/gcp/policy${base}`, [200]],
          [`/v1/alerts/sources/guardian/policy${base}`, [200]],
          [`/v1/alerts/sources/aws/excluded${base}`, [200]],
          [`/v1/alerts/receivers${base}`, [200]],
          [`/v1/alerts/routing/overview?tenant=${encodeURIComponent(ctx.tenant)}`, [200]],
          [`/v1/alerts/delivery${base}`, [200]],
          [`/v1/alerts/inventory${base}`, [200]],
          [`/v1/alerts/rules${base}`, [200]],
          [`/v1/alerts/rules/cost?tenant=${encodeURIComponent(ctx.tenant)}`, [200]],
          ["/api/v2/status", [200]],
          ["/api/v2/alerts", [200]],
          ["/api/v2/alerts/groups", [200]],
          ["/api/v2/silences", [200]],
        ]) {
          const res = await ctx.api("doctor", path);
          await ctx.expectStatus(res, expected, `doctor ${path}`);
          ctx.assert(!/<html|<!doctype html/i.test(res.text), `${path} returned HTML`);
        }
        const caps = await ctx.apiJson("doctor", `/v1/alerts/capabilities${base}`, [200]);
        ctx.assert(Array.isArray(caps.json?.capabilities), "capabilities missing array");

        const preview = await ctx.api("doctor", `/v1/alerts/rules/preview${base}`, { method: "POST", data: { expr: "vector(1) > 0" } });
        await ctx.expectStatus(preview, [200], "rule preview");
        ctx.equal(preview.json?.wouldFire, true, "rule preview wouldFire");
        const compiled = await ctx.api("doctor", `/v1/alerts/rules/compile${base}`, { method: "POST", data: { spec: { kind: "promql", expr: "vector(1) > 0" } } });
        await ctx.expectStatus(compiled, [200, 400], "rule compile");
        const badPreview = await ctx.api("doctor", `/v1/alerts/rules/preview${base}`, { method: "POST", data: { expr: "this is not promql(" } });
        await ctx.expectStatus(badPreview, [400, 422, 502], "invalid rule preview");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/rules/preview${base}`, { method: "POST", data: { log: { selector: "{app=\"e2e\"}", condition: "count", threshold: 1, window: "5m" } } }), [200, 400, 503], "log rule preview");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/rules/preview${base}`, { method: "POST", data: { trace: { service: "doctor", condition: "count", threshold: 1, window: "5m" } } }), [200, 400, 503], "trace rule preview");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/rules/preview${base}`, { method: "POST", data: { spec: { kind: "guided", signal: "errors", metric: "up", condition: "gt", threshold: 0, window: "5m", for: "0s", severity: "warning" } } }), [200, 400, 422, 502], "guided rule preview");
      },
    },
    {
      name: "rule save/evaluate/delete, alert fire, ack/unack, silence CRUD, subspace",
      catalog: ["JRN-API-ALERT-01", "JRN-API-ALERT-02", "JRN-API-ALERT-03", "API-SEN-01", "API-SEN-02", "API-SEN-03", "API-SEN-04", "API-SEN-05", "API-SEN-06", "API-SEN-07", "API-SEN-08", "API-SEN-09", "API-SEN-10", "API-SEN-25", "API-SEN-27", "API-SEN-28", "API-SEN-31"],
      priority: "P0",
      mutation: true,
      tags: ["alerts", "mutate"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const group = fixtures.prefix("rules");
        const name = alertName(ctx);
        const ruleFile = {
          groups: [{
            name: group,
            partition,
            interval: "30s",
            rules: [{ alert: name, expr: "vector(1) > 0", for: "0s", labels: { severity: "critical" }, annotations: { summary: "e2e api rule" } }],
          }],
        };
        const put = await fixtures.putAlertRule(group, ruleFile);
        await ctx.expectStatus(put, [200], "rule PUT");
        const gotRule = await ctx.api("doctor", `/v1/alerts/rules/${encodeURIComponent(tenant)}/${encodeURIComponent(partition)}/${encodeURIComponent(group)}`);
        await ctx.expectStatus(gotRule, [200], "rule GET");
        const test = await fixtures.testAlertRule(group);
        await ctx.expectStatus(test, [200], "rule test");
        ctx.assert(Array.isArray(test.json?.results) && test.json.results.length > 0, "rule test missing results");

        const alert = await ctx.poll(async () => {
          const res = await ctx.api("doctor", `/v1/alerts?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
          if (res.status !== 200) return null;
          return (res.json?.alerts || []).find((a) => a.labels?.alertname === name && a.status === "firing") || null;
        }, { timeoutMs: 25000, intervalMs: 800, label: `firing alert ${name}` });
        const detail = await ctx.api("doctor", `/v1/alerts/${encodeURIComponent(alert.fingerprint)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
        await ctx.expectStatus(detail, [200, 404], "alert detail");
        const ack = await ctx.api("doctor", `/v1/alerts/${encodeURIComponent(alert.fingerprint)}/ack?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "POST" });
        await ctx.expectStatus(ack, [200], "alert ack");
        ctx.assert((ack.json?.acked ?? ack.json?.alert?.acked) === true, "alert ack did not set acked");
        const unack = await ctx.api("doctor", `/v1/alerts/${encodeURIComponent(alert.fingerprint)}/ack?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "DELETE" });
        await ctx.expectStatus(unack, [200], "alert unack");

        const silence = await fixtures.createSilence({
          scope: "instance",
          matchers: [{ name: "alertname", operator: "=", value: name }],
          endsAt: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
          comment: `e2e api silence ${fixtures.runId}`,
        });
        ctx.assert([200, 201].includes(silence.res.status), `silence create returned ${silence.res.status}`);
        ctx.assert(Boolean(silence.id), "silence create missing id");
        const silences = await ctx.apiJson("doctor", `/v1/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, [200]);
        ctx.assert((silences.json?.silences || []).some((s) => s.id === silence.id), "silence missing from list");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/silences/${encodeURIComponent(tenant)}/${encodeURIComponent(partition)}/${encodeURIComponent(silence.id)}`, { method: "DELETE" }), [200], "silence delete");
        const partitionScope = await ctx.api("doctor", `/v1/alerts/silences?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, {
          method: "POST",
          data: { scope: "partition", matchers: [{ name: "severity", operator: "=", value: "warning" }], endsAt: new Date(Date.now() + 600000).toISOString(), comment: "e2e partition scope" },
        });
        ctx.assert([201, 403].includes(partitionScope.status), `partition-scope silence returned ${partitionScope.status}`);
        if (partitionScope.status === 201 && partitionScope.json?.id) {
          await ctx.api("doctor", `/v1/alerts/silences/${encodeURIComponent(tenant)}/${encodeURIComponent(partition)}/${encodeURIComponent(partitionScope.json.id)}`, { method: "DELETE" }).catch(() => {});
        }

        const dedupe = fixtures.prefix("subspace");
        const broadcastName = `E2EApiBroadcast_${fixtures.runId.replace(/[^0-9a-zA-Z]/g, "")}`;
        const subBody = {
          severity: "warning",
          labels: { alertname: broadcastName },
          annotations: { summary: "e2e api broadcast" },
          audience: { type: "all" },
          dedupeKey: dedupe,
          expiresAt: new Date(Date.now() + 600000).toISOString(),
        };
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/subspace/preview?tenant=${encodeURIComponent(tenant)}`, { method: "POST", data: subBody }), [200], "subspace preview");
        const created = await fixtures.createSubspaceAlert(subBody);
        ctx.assert([200, 202].includes(created.status), `subspace create returned ${created.status}`);
        const found = await ctx.poll(async () => {
          const res = await ctx.api("doctor", `/v1/alerts?scope=subspace&tenant=${encodeURIComponent(tenant)}`);
          return (res.json?.alerts || []).find((a) => a.labels?.alertname === broadcastName) || null;
        }, { timeoutMs: 8000, intervalMs: 400, label: "subspace alert" });
        ctx.assert(found.fingerprint, "subspace alert missing fingerprint");
        const resolved = await ctx.api("doctor", `/v1/alerts/subspace/${encodeURIComponent(dedupe)}/resolve?tenant=${encodeURIComponent(tenant)}`, { method: "POST" });
        await ctx.expectStatus(resolved, [200], "subspace resolve");

        await ctx.expectStatus(await ctx.api("doctor", `/v1/alerts/rules/${encodeURIComponent(tenant)}/${encodeURIComponent(partition)}/${encodeURIComponent(group)}`, { method: "DELETE" }), [200], "rule DELETE");
      },
    },
    {
      name: "SLO CRUD, series bounds, suggestions, on-call reads",
      catalog: ["JRN-API-ALERT-07", "JRN-API-SLO-01", "JRN-API-SLO-02", "JRN-API-SLO-03", "JRN-API-SLO-04", "JRN-API-ONC-01", "JRN-API-ONC-02", "JRN-ONC-03", "JRN-ONC-04", "API-SEN-36", "API-SEN-37", "API-SEN-38", "API-SEN-39", "API-SEN-40", "API-SEN-41", "API-SEN-42", "API-SEN-43", "API-ONC-01", "API-ONC-02", "API-ONC-03", "API-ONC-04", "API-ONC-05", "API-ONC-06", "API-ONC-07", "API-ONC-08", "API-ONC-09", "API-ONC-10", "API-ONC-11"],
      priority: "P1",
      mutation: true,
      tags: ["slo", "oncall", "mutate"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const id = fixtures.prefix("slo");
        const sloBody = { id, name: "E2E API SLO", service: "e2e-api", sli: { kind: "probe_availability", probe: "e2e" }, objective: 99, window: "168h", notify: [] };
        const created = await ctx.api("doctor", `/v1/slos?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, {
          method: "POST",
          data: sloBody,
        });
        await ctx.expectStatus(created, [200, 201], "SLO create");
        ctx.defer(async () => { await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "DELETE" }).catch(() => {}); });
        const got = await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`);
        await ctx.expectStatus(got, [200], "SLO GET");
        const updated = await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, {
          method: "PUT",
          data: { ...sloBody, objective: 99.5 },
        });
        await ctx.expectStatus(updated, [200], "SLO PUT");
        const now = Math.floor(Date.now() / 1000);
        await ctx.expectStatus(await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}/series?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}&from=${now - 3600}&to=${now}&step=60s`), [200], "SLO series");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}/series?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}&from=${now - 95 * 86400}&to=${now}&step=60s`), [400, 422], "SLO series >90d");
        const smallStep = await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}/series?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}&from=${now - 3600}&to=${now}&step=5s`);
        await ctx.expectStatus(smallStep, [200, 400, 422], "SLO series step <30s");
        if (smallStep.status === 200) ctx.assert(smallStep.json?.step === "30s", `SLO series step <30s was not clamped to 30s (got ${smallStep.json?.step})`);
        await ctx.expectStatus(await ctx.api("doctor", `/v1/slos?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`), [200], "SLO list");
        const suggestions = await ctx.apiJson("doctor", `/v1/slos/suggestions?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, [200]);
        ctx.assert(Array.isArray(suggestions.json?.suggestions), "SLO suggestions missing array");
        const dismiss = await ctx.api("doctor", `/v1/slos/suggestions/dismiss?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "POST", data: { key: `e2e-${fixtures.runId}` } });
        await ctx.expectStatus(dismiss, [200, 201], "SLO suggestion dismiss");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/slos/${encodeURIComponent(id)}?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "DELETE" }), [200], "SLO DELETE");
        for (const path of [
          `/v1/oncall/resolve?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/schedules?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/overrides?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
          `/v1/oncall/escalations?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`,
        ]) {
          const res = await ctx.api("doctor", path);
          await ctx.expectStatus(res, [200, 503], `on-call ${path}`);
        }
        const importDry = await ctx.api("doctor", `/v1/oncall/import?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`, { method: "POST", data: { provider: "pagerduty", dryRun: true } });
        await ctx.expectStatus(importDry, [200, 400, 503], "on-call import dryRun");
      },
    },
    {
      name: "incidents, alert sets, policy, postmortems, ruler, ingest proxy contracts",
      catalog: ["JRN-API-INC-01", "JRN-API-INC-02", "JRN-API-INC-03", "JRN-API-TEL-04", "JRN-INC-01", "JRN-INC-02", "JRN-INC-03", "JRN-INC-04", "API-INC-01", "API-INC-02", "API-INC-03", "API-INC-04", "API-INC-05", "API-INC-06", "API-INC-07", "API-INC-08", "API-INC-09", "API-INC-10", "API-INC-11", "API-INC-12", "API-INC-13", "API-INC-14", "API-INC-15", "API-INC-16", "API-INC-17", "API-INC-18", "API-INC-19", "API-INC-20", "API-RUL-01", "API-RUL-02", "API-RUL-03", "API-RUL-04", "API-RUL-05", "API-RUL-06", "API-RUL-07", "API-ING-08"],
      priority: "P1",
      mutation: true,
      tags: ["incidents", "ruler", "mutate"],
      timeout: 60000,
      async run(ctx) {
        const { fixtures, tenant, partition } = ctx;
        const base = `?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`;
        for (const path of [`/v1/incidents${base}`, `/v1/alert-sets${base}`, `/v1/incident-policy${base}`, "/v1/postmortem-engines"]) {
          const res = await ctx.api("doctor", path);
          await ctx.expectStatus(res, [200], `doctor ${path}`);
          ctx.assert(res.json !== null, `${path} did not return JSON`);
        }
        const policy = await ctx.apiJson("doctor", `/v1/incident-policy${base}`, [200]);
        await ctx.expectStatus(await ctx.api("doctor", `/v1/incident-policy${base}`, { method: "PUT", data: policy.json }), [200], "incident policy PUT round-trip");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/incidents/nonexistent-incident?tenant=${encodeURIComponent(tenant)}&partition=${encodeURIComponent(partition)}`), [404], "missing incident");

        const setName = fixtures.prefix("set");
        const setBody = { name: setName, description: "e2e api set", severityFloor: "warning", match: [{ name: "severity", operator: "=", value: "warning" }], groupBy: ["alertname"], notify: { receivers: [] } };
        const created = await ctx.api("doctor", `/v1/alert-sets${base}`, { method: "POST", data: setBody });
        await ctx.expectStatus(created, [200, 201], "alert set create");
        ctx.defer(async () => { await ctx.api("doctor", `/v1/alert-sets/${encodeURIComponent(setName)}${base}`, { method: "DELETE" }).catch(() => {}); });
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alert-sets/preview${base}`, { method: "POST", data: setBody }), [200, 201], "alert set preview");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alert-sets/${encodeURIComponent(setName)}${base}`, { method: "PUT", data: { ...setBody, description: "updated" } }), [200], "alert set PUT");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/alert-sets/${encodeURIComponent(setName)}${base}`, { method: "DELETE" }), [200], "alert set DELETE");

        for (const path of ["/v1/rules", "/v1/rules/status"]) {
          const res = await ctx.api("doctor", path);
          await ctx.expectStatus(res, [200], `ruler ${path}`);
          ctx.assert(res.json !== null, `${path} did not return JSON`);
        }
        const evalRes = await ctx.api("doctor", `/v1/rules/evaluate${base}&group=e2e-missing`, { method: "POST" });
        await ctx.expectStatus(evalRes, [200, 400, 403, 404], "ruler evaluate");
        await ctx.expectStatus(await ctx.api("doctor", `/v1/rules/${encodeURIComponent(partition)}/e2e-missing`), [403, 404], "ruler missing group GET");
        await ctx.expectStatus(await ctx.api("doctor", "/v1/access/metrics/rejected?tenant=default&limit=5"), [200, 503], "rejected metrics proxy");
      },
    },
  ],
};
