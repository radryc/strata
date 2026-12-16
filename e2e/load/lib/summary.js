import { config } from "./config.js";

function formatMetric(name, metric) {
  if (!metric || !metric.values) return `| ${name} | n/a | | | | |`;
  const v = metric.values;
  const pick = (...keys) => {
    for (const key of keys) if (v[key] !== undefined) return v[key];
    return undefined;
  };
  const avg = pick("avg");
  const p95 = pick("p(95)", "p95");
  const p99 = pick("p(99)", "p99");
  const max = pick("max");
  const count = v.count;
  const rate = v.rate;
  const fmt = (n) => (typeof n === "number" ? (Number.isInteger(n) ? String(n) : n.toFixed(2)) : "");
  if (rate !== undefined && avg === undefined) return `| ${name} | ${fmt(rate)} | ${fmt(count)} | | | |`;
  return `| ${name} | ${fmt(avg)} | ${fmt(count)} | ${fmt(p95)} | ${fmt(p99)} | ${fmt(max)} |`;
}

export function summary(data) {
  const metrics = data.metrics || {};
  const failedThresholds = Object.entries(metrics)
    .filter(([, m]) => m.thresholds && Object.values(m.thresholds).some((t) => !t.ok))
    .map(([name, m]) => `${name}: ${Object.entries(m.thresholds).filter(([, t]) => !t.ok).map(([k]) => k).join(", ")}`);
  const counts = {
    checks_pass: metrics.checks?.values?.passes,
    checks_fail: metrics.checks?.values?.fails,
    http_req_failed_rate: metrics.http_req_failed?.values?.rate,
    http_reqs: metrics.http_reqs?.values?.count,
    iterations: metrics.iterations?.values?.count,
    dropped_iterations: metrics.dropped_iterations?.values?.count,
    endpoint_duration_p95: metrics.endpoint_duration?.values?.["p(95)"] ?? metrics.endpoint_duration?.values?.["p95"],
    endpoint_duration_p99: metrics.endpoint_duration?.values?.["p(99)"] ?? metrics.endpoint_duration?.values?.["p99"],
    endpoint_errors_rate: metrics.endpoint_errors?.values?.rate,
  };
  const out = {
    generatedAt: new Date().toISOString(),
    runId: config.runId,
    testid: config.testid,
    scenario: config.scenario,
    profile: config.profile,
    loadgen: config.loadgenPod,
    sampleRate: config.sampleRate,
    passed: failedThresholds.length === 0,
    failedThresholds,
    counts,
    metrics,
  };
  const metricNames = Object.keys(metrics).filter((n) => /duration|duration|failed|checks|iterations|endpoint|dropped|data_received|data_sent/.test(n)).sort();
  const md = [
    `# k6 summary — ${config.scenario} (${config.profile})`,
    "",
    `- Run ID: \`${config.runId}\` (testid: \`${config.testid}\`)`,
    `- Generated: ${out.generatedAt}`,
    `- Thresholds: **${out.passed ? "PASS" : "FAIL"}**${failedThresholds.length ? ` (${failedThresholds.join("; ")})` : ""}`,
    `- Checks: ${counts.checks_pass ?? 0} passed / ${counts.checks_fail ?? 0} failed; HTTP failed rate ${counts.http_req_failed_rate ?? 0}; iterations ${counts.iterations ?? 0}; dropped ${counts.dropped_iterations ?? 0}`,
    "",
    "| Metric | Avg/Value | Count | p95 | p99 | Max |",
    "| --- | ---: | ---: | ---: | ---: | ---: |",
    ...metricNames.map((name) => formatMetric(name, metrics[name])),
    "",
  ].join("\n");
  return {
    "summary.json": JSON.stringify(out, null, 2),
    "summary.md": md,
    stdout: `\n${md}\n`,
  };
}
