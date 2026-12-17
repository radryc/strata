import fs from "node:fs";
import path from "node:path";

function toPosix(value) {
  return String(value).split(path.sep).join("/");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const MIME = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".svg": "image/svg+xml",
};

function dataUri(artifactsDir, relPath) {
  const full = path.resolve(artifactsDir, relPath);
  if (!fs.existsSync(full)) return "";
  const mime = MIME[path.extname(full).toLowerCase()];
  if (!mime) return "";
  return `data:${mime};base64,${fs.readFileSync(full).toString("base64")}`;
}

export class Reporter {
  constructor(config) {
    this.config = config;
    this.results = [];
    this.startedAt = new Date();
    this.artifacts = [];
  }

  addResult(result) {
    this.results.push(result);
    const icon = result.status === "passed" ? "✓" : result.status === "skipped" ? "○" : "✗";
    const ms = `${result.durationMs}ms`;
    console.log(`  ${icon} [${result.suite}] ${result.name} (${ms})`);
    if (result.error) console.log(`      ${result.error.split("\n")[0]}`);
    if (result.skipReason) console.log(`      skipped: ${result.skipReason}`);
  }

  artifact(filePath) {
    const rel = path.isAbsolute(filePath)
      ? toPosix(path.relative(this.config.artifactsDir, filePath))
      : toPosix(filePath);
    if (!this.artifacts.includes(rel)) this.artifacts.push(rel);
    return rel;
  }

  summary() {
    const counts = { passed: 0, failed: 0, skipped: 0 };
    for (const result of this.results) counts[result.status] = (counts[result.status] || 0) + 1;
    return counts;
  }

  doctorTraceUrl(traceId) {
    const base = this.config.urls?.doctor || "";
    return `${base}/#/traces?trace_id=${encodeURIComponent(traceId)}`;
  }

  markdown() {
    const counts = this.summary();
    const lines = [
      "# Strata UI E2E report",
      "",
      "> **LOCAL ONLY** — screenshots and reports can contain authenticated UI data. Do not publish or commit them; artifacts live under /tmp and are gitignored.",
      "",
      `- Started: ${this.startedAt.toISOString()}`,
      `- Mode: ${this.config.mode || "readonly"}`,
      `- Results: **${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped**`,
      "- Self-contained HTML report: [`report.html`](report.html) (screenshots embedded; optional Markdown export)",
      "- Artifact paths below are relative to the report directory.",
      "",
      "| Suite | Test | Status | Catalog | Duration | Notes |",
      "| --- | --- | --- | --- | --- | --- |",
    ];
    for (const r of this.results) {
      const notes = [];
      if (r.error) notes.push(r.error.split("\n")[0].replace(/\|/g, "\\|"));
      if (r.skipReason) notes.push(`skipped: ${r.skipReason}`.replace(/\|/g, "\\|"));
      if (r.ai?.verdict) notes.push(`AI: ${r.ai.verdict}`);
      if (r.metrics?.horizontalOverflow) notes.push(`overflow ${r.metrics.horizontalOverflow}px`);
      lines.push(`| ${r.suite} | ${r.name} | ${r.status} | ${(r.catalog || []).join(", ")} | ${r.durationMs}ms | ${notes.join("; ")} |`);
    }

    const traceRows = this.results.flatMap((r) => (r.traceIds || []).map((t) => ({ r, ...t })));
    if (traceRows.length) {
      lines.push("", "## Trace context", "", "Injected W3C trace IDs (open in Doctor UI after ingest):", "");
      for (const row of traceRows.slice(0, 200)) {
        lines.push(`- [${row.traceId}](${this.doctorTraceUrl(row.traceId)}) — ${row.r.suite} / ${row.r.name}${row.endpoint ? ` (${row.endpoint})` : ""}`);
      }
    }

    const screenshots = this.results.flatMap((r) =>
      (r.artifacts || []).filter((p) => /\.(png|jpe?g|webp)$/i.test(p)).map((p) => ({ r, p })),
    );
    if (screenshots.length) {
      lines.push("", "## Screenshots", "", "Images are relative to this report directory and embedded in [`report.html`](report.html).", "");
      for (const { r, p } of screenshots) {
        lines.push(`### ${r.suite} / ${r.name}`, "", `![${path.basename(p)}](${p})`, "");
        lines.push(`_Artifact: [\`${p}\`](${p})_`, "");
      }
    }

    lines.push("## AI review", "");
    const aiResults = this.results.filter((r) => r.ai?.summary || (r.ai?.screenshots?.length ?? 0) > 0);
    if (!this.config.ai.enabled) {
      lines.push("AI review disabled. Set `STRATA_E2E_AI_PROVIDER=deepseek` (or another preset) and `--ai-review` to enable.");
    } else if (aiResults.length === 0) {
      lines.push("AI review enabled but no findings were recorded.");
    } else {
      lines.push(`Provider: **${this.config.ai.provider}** · Model: **${this.config.ai.model}**`, "");
      for (const r of aiResults) {
        lines.push(`### ${r.suite} / ${r.name}`, "", `Verdict: **${r.ai.verdict || "unknown"}**`, "", r.ai.summary || "");
        for (const shot of r.ai.screenshots || []) {
          lines.push(`- [\`${shot.path}\`](${shot.path}): ${shot.verdict || "unknown"} — ${shot.summary || ""}`);
          for (const issue of shot.issues || []) {
            lines.push(`  - [${issue.severity || "info"}] ${issue.title || issue}: ${issue.detail || ""}`);
          }
        }
        if (r.aiTriage) lines.push("", `Triage (${r.aiTriage.verdict}): ${r.aiTriage.summary}`);
        lines.push("");
      }
    }

    lines.push("", "## Artifacts", "");
    for (const file of this.artifacts) lines.push(`- [\`${file}\`](${file})`);
    return lines.join("\n") + "\n";
  }

  html() {
    const counts = this.summary();
    const rows = this.results.map((r) => {
      const notes = [];
      if (r.error) notes.push(r.error.split("\n")[0]);
      if (r.skipReason) notes.push(`skipped: ${r.skipReason}`);
      if (r.ai?.verdict) notes.push(`AI: ${r.ai.verdict}`);
      return `<tr class="${r.status}"><td>${escapeHtml(r.suite)}</td><td>${escapeHtml(r.name)}</td><td>${escapeHtml(r.status)}</td><td>${escapeHtml((r.catalog || []).join(", "))}</td><td>${r.durationMs}ms</td><td>${escapeHtml(notes.join("; "))}</td></tr>`;
    }).join("\n");

    const sections = this.results.map((r) => {
      const images = (r.artifacts || []).filter((p) => /\.(png|jpe?g|webp)$/i.test(p)).map((p) => {
        const src = dataUri(this.config.artifactsDir, p);
        return `<figure><img src="${src}" alt="${escapeHtml(path.basename(p))}" loading="lazy"><figcaption><a href="${escapeHtml(p)}">${escapeHtml(p)}</a></figcaption></figure>`;
      }).join("\n");
      const traceLinks = (r.artifacts || []).filter((p) => p.endsWith(".zip") || p.endsWith(".yml")).map((p) => `<a href="${escapeHtml(p)}">${escapeHtml(p)}</a>`).join(" · ");
      const traceDeepLinks = (r.traceIds || []).slice(0, 20).map((t) => `<a href="${escapeHtml(this.doctorTraceUrl(t.traceId))}">${escapeHtml(t.traceId)}</a>`).join(" · ");
      const skip = r.skipReason ? `<pre class="error">skipped: ${escapeHtml(r.skipReason)}</pre>` : "";
      const ai = r.ai ? `<div class="ai"><strong>AI (${escapeHtml(r.ai.verdict || "unknown")})</strong>: ${escapeHtml(r.ai.summary || "")}${
        (r.ai.screenshots || []).length ? `<ul>${r.ai.screenshots.map((s) => `<li><a href="${escapeHtml(s.path)}">${escapeHtml(s.path)}</a>: <b>${escapeHtml(s.verdict || "unknown")}</b> — ${escapeHtml(s.summary || "")}${(s.issues || []).map((i) => `<div class="issue">[${escapeHtml(i.severity || "info")}] ${escapeHtml(i.title || "")}: ${escapeHtml(i.detail || "")}</div>`).join("")}</li>`).join("")}</ul>` : ""
      }</div>` : "";
      const errors = r.error ? `<pre class="error">${escapeHtml(r.error)}</pre>` : "";
      const meta = r.metrics ? `<details><summary>Metrics</summary><pre>${escapeHtml(JSON.stringify({ headings: r.metrics.headings, performance: r.metrics.performance, overflow: r.metrics.horizontalOverflow, textLength: r.metrics.textLength, url: r.url }, null, 2))}</pre></details>` : "";
      return `<section class="test ${escapeHtml(r.status)}">
  <h3>${escapeHtml(r.suite)} / ${escapeHtml(r.name)} <span class="badge">${escapeHtml(r.status)}</span> <small>${r.durationMs}ms</small></h3>
  ${(r.catalog || []).length ? `<p class="links">Catalog: ${escapeHtml(r.catalog.join(", "))}</p>` : ""}
  ${errors}${skip}${ai}
  <div class="shots">${images}</div>
  ${traceLinks ? `<p class="links">Artifacts: ${traceLinks}</p>` : ""}
  ${traceDeepLinks ? `<p class="links">Traces: ${traceDeepLinks}</p>` : ""}
  ${meta}
</section>`;
    }).join("\n");

    return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strata UI E2E report — ${this.startedAt.toISOString()}</title>
<style>
:root{color-scheme:dark}body{margin:0;background:#0b1020;color:#e6edf7;font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1300px;margin:0 auto;padding:28px}h1,h2,h3{letter-spacing:-.02em}
table{width:100%;border-collapse:collapse;margin:16px 0}th,td{padding:8px 10px;border-bottom:1px solid #25304a;text-align:left;vertical-align:top}
th{color:#9fb0d0;font-size:12px;text-transform:uppercase;letter-spacing:.08em}
tr.failed td{background:#3a1520}tr.passed td:first-child{border-left:3px solid #35c98a}tr.failed td:first-child{border-left:3px solid #ff5d73}
.summary{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.pill{padding:8px 14px;border-radius:999px;background:#16213a;border:1px solid #2a3857}
.test{background:#111a2e;border:1px solid #25304a;border-radius:12px;padding:18px;margin:18px 0}
.test.failed{border-color:#7f2939}.badge{font-size:11px;padding:3px 8px;border-radius:999px;background:#243250;color:#b8c8e8;vertical-align:middle}
.shots{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;margin-top:12px}
figure{margin:0;background:#0a1222;border:1px solid #25304a;border-radius:10px;padding:8px}
figure img{display:block;width:100%;height:auto;border-radius:6px}figcaption{font-size:12px;color:#8fa1c2;margin-top:6px;word-break:break-all}
a{color:#7db9ff}.ai{margin:10px 0;padding:10px;border-left:3px solid #7db9ff;background:#0e172b;border-radius:6px}.issue{color:#ffd38a;margin:4px 0 4px 14px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#0a1222;border:1px solid #25304a;border-radius:8px;padding:10px;font-size:12px}.error{border-color:#7f2939;color:#ffc0c8}
details{margin-top:8px;color:#9fb0d0}.links{font-size:12px;color:#9fb0d0;word-break:break-all}
</style></head><body><main>
<h1>Strata UI E2E report</h1>
<p style="padding:10px 14px;border-radius:8px;background:#3a2a12;border:1px solid #7a5a1a;color:#ffe0a3"><strong>LOCAL ONLY</strong> — screenshots and reports can contain authenticated UI data. Do not publish or commit them.</p>
<p>Started ${this.startedAt.toISOString()} · Domain ${escapeHtml(this.config.domain)} · AI ${this.config.ai.enabled ? `${escapeHtml(this.config.ai.provider)}/${escapeHtml(this.config.ai.model)}` : "disabled"}</p>
<div class="summary"><span class="pill">✓ ${counts.passed} passed</span><span class="pill">✗ ${counts.failed} failed</span><span class="pill">○ ${counts.skipped} skipped</span></div>
<table><thead><tr><th>Suite</th><th>Test</th><th>Status</th><th>Catalog</th><th>Duration</th><th>Notes</th></tr></thead><tbody>${rows}</tbody></table>
${sections}
</main></body></html>
`;
  }

  write() {
    fs.mkdirSync(this.config.artifactsDir, { recursive: true });
    const jsonPath = this.config.flags.json || path.join(this.config.artifactsDir, "report.json");
    const htmlPath = this.config.flags.html || path.join(this.config.artifactsDir, "report.html");
    fs.mkdirSync(path.dirname(jsonPath), { recursive: true });
    fs.mkdirSync(path.dirname(htmlPath), { recursive: true });
    const payload = {
      startedAt: this.startedAt.toISOString(),
      finishedAt: new Date().toISOString(),
      config: {
        domain: this.config.domain,
        urls: this.config.urls,
        authApps: this.config.authApps,
        mode: this.config.mode,
        includeWrites: this.config.includeWrites,
        ai: {
          enabled: this.config.ai.enabled,
          provider: this.config.ai.provider,
          endpoint: this.config.ai.endpoint,
          model: this.config.ai.model,
        },
      },
      counts: this.summary(),
      results: this.results,
      artifacts: this.artifacts,
    };
    fs.writeFileSync(jsonPath, JSON.stringify(payload, null, 2));
    fs.writeFileSync(htmlPath, this.html());
    const out = { jsonPath, htmlPath, mdPath: null };
    if (this.config.flags.markdown) {
      const mdPath = this.config.flags.markdown;
      fs.mkdirSync(path.dirname(mdPath), { recursive: true });
      fs.writeFileSync(mdPath, this.markdown());
      out.mdPath = mdPath;
    }
    return out;
  }
}
