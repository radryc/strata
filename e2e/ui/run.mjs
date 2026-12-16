#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { loadConfig } from "./lib/config.mjs";
import { establishSession } from "./lib/auth.mjs";
import { runTestCase } from "./lib/harness.mjs";
import { Reporter } from "./lib/report.mjs";
import suites from "./suites/index.mjs";

const config = loadConfig(process.argv.slice(2));
const selected = suites.filter((suite) => {
  if (config.flags.only.length && !config.flags.only.includes(suite.name)) return false;
  return true;
});

if (config.flags.list) {
  for (const suite of selected) {
    console.log(`${suite.name}:`);
    for (const test of suite.tests) console.log(`  - ${test.name}${test.anonymous ? " (anonymous)" : ""}`);
  }
  process.exit(0);
}

fs.mkdirSync(config.artifactsDir, { recursive: true });
const reporter = new Reporter(config);
console.log(`Strata UI E2E — ${new Date().toISOString()}`);
console.log(`Target domain: ${config.domain}`);
console.log(`Artifacts: ${config.artifactsDir}`);
if (config.ai.enabled) console.log(`AI review: ${config.ai.endpoint} model=${config.ai.model}`);
else if (config.ai.requested) console.log("AI review requested but not configured (set STRATA_E2E_AI_URL or STRATA_E2E_AI_KEY); skipping AI review");

const browser = await chromium.launch({
  headless: !config.flags.headed,
  executablePath: process.env.STRATA_E2E_CHROMIUM_PATH || undefined,
});
let storageState;
if (!config.flags.anonymous) {
  console.log("\nAuthenticating shared browser session through Authentik…");
  const session = await establishSession(browser, config);
  storageState = session.storageState;
  if (session.failures.length) {
    console.log(`  ! auth failures: ${session.failures.map((f) => f.app).join(", ")}`);
  }
}

let failed = 0;
for (const suite of selected) {
  console.log(`\nSuite: ${suite.name}`);
  for (const test of suite.tests) {
    if (config.flags.grep && !test.name.includes(config.flags.grep)) continue;
    const result = await runTestCase({ browser, storageState, suite, test, config, reporter });
    reporter.addResult(result);
    if (result.status === "failed") failed += 1;
  }
}

await browser.close();
const paths = reporter.write();
const counts = reporter.summary();
console.log(`\nSummary: ${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped`);
console.log(`HTML:      ${paths.htmlPath}`);
if (paths.mdPath) console.log(`Markdown:  ${paths.mdPath}`);
console.log(`JSON:      ${paths.jsonPath}`);
process.exit(failed > 0 ? 1 : 0);
