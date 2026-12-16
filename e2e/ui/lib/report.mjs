import fs from "node:fs";
import path from "node:path";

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
  }

  artifact(filePath) {
    this.artifacts.push(filePath);
  }

  summary() {
    const counts = { passed: 0, failed: 0, skipped: 0 };
    for (const result of this.results) counts[result.status] = (counts[result.status] || 0) + 1;
    return counts;
  }

  markdown() {
    const counts = this.summary();
    const lines = [
      "# Strata UI E2E report",
      "",
      `- Started: ${this.startedAt.toISOString()}`,
      `- Artifacts: \`${this.config.artifactsDir}\``,
      `- Results: ${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped`,
      "",
      "| Suite | Test | Status | Duration | Notes |",
      "| --- | --- | --- | --- | --- |",
    ];
    for (const r of this.results) {
      const notes = [];
      if (r.error) notes.push(r.error.split("\n")[0].replace(/\|/g, "\\|"));
      if (r.ai?.verdict) notes.push(`AI: ${r.ai.verdict}`);
      if (r.metrics?.horizontalOverflow) notes.push(`overflow ${r.metrics.horizontalOverflow}px`);
      lines.push(`| ${r.suite} | ${r.name} | ${r.status} | ${r.durationMs}ms | ${notes.join("; ")} |`);
    }
    lines.push("", "## AI review", "");
    const aiResults = this.results.filter((r) => r.ai?.summary || (r.ai?.screenshots?.length ?? 0) > 0);
    if (!this.config.ai.enabled) {
      lines.push("AI review disabled. Set `STRATA_E2E_AI_URL`, `STRATA_E2E_AI_KEY`, `STRATA_E2E_AI_MODEL` and pass `--ai-review` to enable.");
    } else if (aiResults.length === 0) {
      lines.push("AI review enabled but no findings were recorded.");
    } else {
      for (const r of aiResults) {
        lines.push(`### ${r.suite} / ${r.name}`, "", `Verdict: **${r.ai.verdict || "unknown"}**`, "", r.ai.summary || "");
        for (const shot of r.ai.screenshots || []) {
          lines.push(`- \`${path.basename(shot.path)}\`: ${shot.verdict || "unknown"} — ${shot.summary || ""}`);
          for (const issue of shot.issues || []) {
            lines.push(`  - [${issue.severity || "info"}] ${issue.title || issue}: ${issue.detail || ""}`);
          }
        }
        lines.push("");
      }
    }
    lines.push("", "## Artifacts", "");
    for (const file of this.artifacts) lines.push(`- \`${file}\``);
    return lines.join("\n") + "\n";
  }

  write() {
    fs.mkdirSync(this.config.artifactsDir, { recursive: true });
    const jsonPath = this.config.flags.json || path.join(this.config.artifactsDir, "report.json");
    const mdPath = this.config.flags.markdown || path.join(this.config.artifactsDir, "report.md");
    fs.mkdirSync(path.dirname(jsonPath), { recursive: true });
    fs.mkdirSync(path.dirname(mdPath), { recursive: true });
    const payload = {
      startedAt: this.startedAt.toISOString(),
      finishedAt: new Date().toISOString(),
      config: {
        domain: this.config.domain,
        urls: this.config.urls,
        authApps: this.config.authApps,
        aiEnabled: this.config.ai.enabled,
      },
      counts: this.summary(),
      results: this.results,
      artifacts: this.artifacts,
    };
    fs.writeFileSync(jsonPath, JSON.stringify(payload, null, 2));
    fs.writeFileSync(mdPath, this.markdown());
    return { jsonPath, mdPath };
  }
}
