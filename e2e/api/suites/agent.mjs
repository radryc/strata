export default {
  name: "agent",
  tests: [
    {
      name: "Agent read/identity/skills/settings/nightwatch contracts",
      catalog: ["JRN-API-AGT-01", "JRN-API-AGT-03", "JRN-API-AGT-04", "JRN-API-AGT-05", "JRN-API-NAV-09", "JRN-API-NAV-10", "API-AGT-01", "API-AGT-02", "API-AGT-03", "API-AGT-04", "API-AGT-05", "API-AGT-06", "API-AGT-07", "API-AGT-08", "API-AGT-09", "API-AGT-10", "API-AGT-11", "API-AGT-13", "API-AGT-14", "API-AGT-15", "API-AGT-17", "API-AGT-18", "API-AGT-19", "API-AGT-20", "API-AGT-21", "API-AGT-22", "API-AGT-23", "API-AGT-24", "API-AGT-25", "API-AGT-28", "API-AGT-29", "API-AGT-30", "API-AGT-31", "API-AGT-32", "API-AGT-33", "API-AGT-34", "API-AGT-35", "API-AGT-38", "API-AGT-40", "API-AGT-41", "API-AGT-42", "API-AGT-43", "API-AGT-44", "API-AGT-45", "API-AGT-46", "API-AGT-47", "API-AGT-48"],
      priority: "P1",
      smoke: true,
      tags: ["smoke", "agent"],
      timeout: 60000,
      async run(ctx) {
        let health;
        try {
          health = await ctx.api("agent", "/api/health", { auth: "none", timeout: 2500 });
        } catch (err) {
          ctx.skip(`agent surface unreachable at ${ctx.config.urls.agent}: ${err.message}`);
        }
        await ctx.expectStatus(health, [200], "agent health");
        const baseChecks = [
          "/api/agent",
          "/api/auth/status",
          "/api/settings",
          "/api/agent/status",
          "/api/agent/models",
          "/api/agent/steve/harness",
          "/api/guardian/overview",
          "/api/guardian/partitions",
          "/api/sessions",
          "/api/nightwatch/overview",
          "/api/nightwatch/brief",
          "/api/nightwatch/assignments",
          "/api/nightwatch/incidents?limit=5",
          "/api/nightwatch/activity?limit=5",
          "/api/skills",
          "/api/skills/catalog/tools",
        ];
        for (const path of baseChecks) {
          const res = await ctx.api("agent", path);
          await ctx.expectStatus(res, [200, 400, 404, 502, 503], `agent ${path}`);
          ctx.assert(res.json !== null, `agent ${path} did not return JSON`);
        }
        await ctx.expectStatus(await ctx.api("agent", "/api/ready", { auth: "none" }), [200, 503], "agent ready");
        const validate = await ctx.api("agent", "/api/skills/validate", {
          method: "POST",
          data: { content: "---\nname: e2e-skill\ndescription: e2e validation only\n---\nDo nothing.\n" },
        });
        await ctx.expectStatus(validate, [200, 422], "agent skills validate");
        ctx.assert(typeof validate.json?.valid === "boolean", "agent skills validate missing valid boolean");
        const badGoal = await ctx.api("agent", "/api/skills/generate", { method: "POST", data: {} });
        await ctx.expectStatus(badGoal, [422], "agent skills generate missing goal");
        const badProposal = await ctx.api("agent", "/api/agent/proposal", { method: "POST", data: {} });
        await ctx.expectStatus(badProposal, [400, 422], "agent proposal missing fields");
        const agent = await ctx.apiJson("agent", "/api/agent", [200], { auth: "none" });
        ctx.assert(typeof agent.json?.name === "string", "agent /api/agent missing name");
        const authStatus = await ctx.apiJson("agent", "/api/auth/status", [200], { auth: "none" });
        ctx.assert(typeof authStatus.json?.configured === "boolean", "agent auth status missing configured");
      },
    },
    {
      name: "Agent session lifecycle and WebSocket contract",
      catalog: ["JRN-API-AGT-02", "JRN-API-NAV-09", "API-AGT-21", "API-AGT-22", "API-AGT-23", "API-AGT-24", "API-AGT-25", "API-AGT-26", "API-AGT-27"],
      priority: "P1",
      smoke: true,
      tags: ["agent", "ws"],
      timeout: 60000,
      async run(ctx) {
        let ws;
        try {
          const created = await ctx.api("agent", "/api/sessions", { method: "POST" });
          if (created.status === 0) ctx.skip("agent unreachable");
          await ctx.expectStatus(created, [200, 201], "agent session create");
          const id = created.json?.id;
          ctx.assert(Boolean(id), "agent session create missing id");
          ctx.defer(async () => { await ctx.api("agent", `/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {}); });
          const got = await ctx.api("agent", `/api/sessions/${encodeURIComponent(id)}`);
          await ctx.expectStatus(got, [200], "agent session get");
          ctx.assert(Array.isArray(got.json?.messages), "agent session missing messages[]");
          const patched = await ctx.api("agent", `/api/sessions/${encodeURIComponent(id)}`, { method: "PATCH", data: { title: `e2e-${ctx.fixtures.runId}` } });
          await ctx.expectStatus(patched, [200], "agent session patch");
          ctx.assert(String(patched.json?.title || "").includes(ctx.fixtures.runId), "agent session title not updated");
          await ctx.expectStatus(await ctx.api("agent", "/api/sessions/does-not-exist"), [404], "agent missing session");
          await ctx.expectStatus(await ctx.api("agent", `/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }), [200], "agent session delete");

          const wsBase = ctx.config.urls.agent.replace(/^http/, "ws");
          const token = ctx.config.auth.tokens.agent || "";
          const wsUrl = `${wsBase}/ws/chat?token=${encodeURIComponent(token)}`;
          if (typeof WebSocket === "function") {
            const messages = [];
            ws = new WebSocket(wsUrl);
            await new Promise((resolve, reject) => {
              const timer = setTimeout(() => reject(new Error("agent websocket connect timeout")), 5000);
              ws.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
              ws.addEventListener("error", () => { clearTimeout(timer); reject(new Error("agent websocket connect failed")); }, { once: true });
            });
            ws.addEventListener("message", (ev) => messages.push(String(ev.data)));
            ws.send(JSON.stringify({ type: "ping" }));
            await ctx.poll(() => messages.some((m) => m.includes('"pong"')), { timeoutMs: 5000, intervalMs: 200, label: "WS pong" });
            messages.length = 0;
            ws.send("not-json");
            await ctx.poll(() => messages.some((m) => /Invalid JSON/i.test(m)), { timeoutMs: 5000, intervalMs: 200, label: "WS invalid JSON error" });
          } else {
            ctx.note("ws", "global WebSocket unavailable; skipped WS check");
          }
        } catch (err) {
          if (err instanceof Error && /fetch failed|ECONNREFUSED/i.test(`${err.message} ${err.cause?.code || ""}`)) ctx.skip("agent unreachable");
          throw err;
        } finally {
          try { ws?.close(); } catch { /* ignore */ }
        }
      },
    },
  ],
};
