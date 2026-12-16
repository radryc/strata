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

function testMatches(test) {
  if (config.flags.grep && !test.name.includes(config.flags.grep)) return false;
  if (config.tags.length) {
    const tags = new Set([...(test.tags || []), ...(test.catalog || [])]);
    if (!config.tags.some((tag) => tags.has(tag) || (test.catalog || []).some((id) => id.startsWith(tag)))) return false;
  }
  if (config.flags.catalog.length) {
    const catalog = new Set(test.catalog || []);
    if (!config.flags.catalog.some((id) => catalog.has(id))) return false;
  }
  return true;
}

if (config.flags.list || config.flags.listJson) {
  const payload = selected.map((suite) => ({
    name: suite.name,
    tests: suite.tests.filter(testMatches).map((test) => ({
      name: test.name,
      app: test.app || "",
      anonymous: Boolean(test.anonymous),
      mutation: Boolean(test.mutation),
      timeout: test.timeout || null,
      catalog: test.catalog || [],
      priority: test.priority || "",
      tags: test.tags || [],
    })),
  }));
  if (config.flags.listJson) {
    console.log(JSON.stringify(payload, null, 2));
  } else {
    for (const suite of payload) {
      console.log(`${suite.name}:`);
      for (const test of suite.tests) {
        const meta = [
          test.anonymous ? "anonymous" : "",
          test.mutation ? "mutate" : "",
          test.catalog.length ? test.catalog.join(",") : "",
        ].filter(Boolean).join(" ");
        console.log(`  - ${test.name}${meta ? ` [${meta}]` : ""}`);
      }
    }
  }
  process.exit(0);
}

fs.mkdirSync(config.artifactsDir, { recursive: true });
const reporter = new Reporter(config);
console.log(`Strata UI E2E — ${new Date().toISOString()}`);
console.log(`Target domain: ${config.domain}`);
console.log(`Mode: ${config.mode}`);
console.log(`Artifacts: ${config.artifactsDir}`);
const missingTokens = Object.entries(config.tokenStatus).filter(([, ok]) => !ok).map(([name]) => name);
if (missingTokens.length) console.log(`Token sources not configured (test suites skip/fail with explicit reasons): ${missingTokens.join(", ")}`);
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
let unmapped = 0;
for (const suite of selected) {
  const tests = suite.tests.filter(testMatches);
  if (!tests.length) continue;
  console.log(`\nSuite: ${suite.name}`);
  for (const test of tests) {
    if (test.mutation && !config.includeWrites) {
      reporter.addResult({
        suite: suite.name,
        name: test.name,
        catalog: test.catalog || [],
        priority: test.priority || "",
        tags: test.tags || [],
        mutation: true,
        status: "skipped",
        skipReason: "mutation test requires --mode mutate|full",
        durationMs: 0,
        notes: {},
        artifacts: [],
      });
      continue;
    }
    if (config.flags.failOnUnmapped && !(test.catalog || []).length) {
      unmapped += 1;
      reporter.addResult({
        suite: suite.name,
        name: test.name,
        catalog: [],
        status: "failed",
        error: "test has no catalog metadata (--fail-on-unmapped)",
        durationMs: 0,
        notes: {},
        artifacts: [],
      });
      failed += 1;
      continue;
    }
    const result = await runTestCase({ browser, storageState, suite, test, config, reporter });
    reporter.addResult(result);
    if (result.status === "failed") failed += 1;
  }
}

await browser.close();
const paths = reporter.write();
const counts = reporter.summary();
console.log(`\nSummary: ${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped`);
if (unmapped) console.log(`Unmapped tests: ${unmapped}`);
console.log(`HTML:      ${paths.htmlPath}`);
if (paths.mdPath) console.log(`Markdown:  ${paths.mdPath}`);
console.log(`JSON:      ${paths.jsonPath}`);
process.exit(failed > 0 ? 1 : 0);
