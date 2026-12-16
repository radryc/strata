#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { buildAuth, buildUrls, tokenStatus } from "../lib/env.mjs";
import { createApiContext, SkipError } from "./lib/client.mjs";
import suites from "./suites/index.mjs";

function parseArgs(argv) {
  const flags = {
    profile: "full",
    mode: "",
    only: [],
    grep: "",
    catalog: [],
    tag: [],
    out: "",
    json: "",
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      const value = argv[++i];
      if (value === undefined) throw new Error(`missing value for ${arg}`);
      return value;
    };
    switch (arg) {
      case "--profile": flags.profile = next().toLowerCase(); break;
      case "--mode": flags.mode = next().toLowerCase(); break;
      case "--only": flags.only.push(...next().split(",").map((s) => s.trim()).filter(Boolean)); break;
      case "--grep": flags.grep = next(); break;
      case "--catalog": flags.catalog.push(...next().split(",").map((s) => s.trim()).filter(Boolean)); break;
      case "--tag": flags.tag.push(...next().split(",").map((s) => s.trim()).filter(Boolean)); break;
      case "--out": flags.out = next(); break;
      case "--json": flags.json = next(); break;
      case "--list": flags.list = true; break;
      case "--help":
      case "-h":
        console.log(`strata API contract test runner

Usage: node e2e/api/run.mjs [options]

Options:
  --profile smoke|full   smoke = read-only P0 subset; full = contract/negative/mutating matrix (default full)
  --mode readonly|mutate|full
  --only name[,name]     run selected suites
  --grep text            filter tests by name
  --catalog ID[,ID]      filter tests by catalog ID
  --tag tag[,tag]        filter tests by tag
  --out dir              artifact output dir (default /tmp/strata-e2e-api/<timestamp>)
  --json file            JSON report path
  --list                 list tests
`);
        process.exit(0);
      default:
        if (arg.startsWith("-")) throw new Error(`unknown option ${arg}`);
    }
  }
  return flags;
}

const flags = parseArgs(process.argv.slice(2));
const domain = process.env.STRATA_E2E_DOMAIN || "strata.local";
const { urls } = buildUrls(domain);
const auth = buildAuth();
const config = { domain, urls, auth };
const rawMode = flags.mode || (flags.profile === "smoke" ? "readonly" : "full");
const mode = ["readonly", "mutate", "full"].includes(rawMode) ? rawMode : "full";
const includeWrites = mode !== "readonly";

const selectedSuites = suites.filter((suite) => !flags.only.length || flags.only.includes(suite.name));

function matches(test) {
  if (flags.grep && !test.name.includes(flags.grep)) return false;
  if (flags.profile === "smoke" && !(test.smoke || (test.tags || []).includes("smoke") || test.priority === "P0")) return false;
  if (flags.catalog.length && !flags.catalog.some((id) => (test.catalog || []).includes(id))) return false;
  if (flags.tag.length) {
    const tags = new Set([...(test.tags || []), ...(test.catalog || [])]);
    if (!flags.tag.some((t) => tags.has(t))) return false;
  }
  return true;
}

if (flags.list) {
  for (const suite of selectedSuites) {
    console.log(`${suite.name}:`);
    for (const test of suite.tests.filter(matches)) {
      console.log(`  - ${test.name} [${(test.catalog || []).join(",")}]${test.mutation ? " (mutate)" : ""}${test.smoke ? " (smoke)" : ""}`);
    }
  }
  process.exit(0);
}

const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const outDir = path.resolve(flags.out || path.join("/tmp", "strata-e2e-api", stamp));
fs.mkdirSync(outDir, { recursive: true });
const jsonPath = flags.json || path.join(outDir, "report.json");
const results = [];

console.log(`Strata API E2E — ${new Date().toISOString()}`);
console.log(`Profile: ${flags.profile} · Mode: ${mode} · Domain: ${domain}`);
console.log(`Artifacts: ${outDir}`);
const missingTokens = Object.entries(tokenStatus(auth)).filter(([, ok]) => !ok).map(([name]) => name);
if (missingTokens.length) console.log(`Tokens missing (affected tests fail/skip explicitly): ${missingTokens.join(", ")}`);

for (const suite of selectedSuites) {
  const tests = suite.tests.filter(matches);
  if (!tests.length) continue;
  console.log(`\nSuite: ${suite.name}`);
  for (const test of tests) {
    if (test.mutation && !includeWrites) {
      const r = {
        suite: suite.name,
        name: test.name,
        catalog: test.catalog || [],
        priority: test.priority || "",
        status: "skipped",
        skipReason: "mutation test requires --mode mutate|full",
        durationMs: 0,
      };
      results.push(r);
      console.log(`  ○ [${suite.name}] ${test.name} (skipped: mutation test requires --mode mutate|full)`);
      continue;
    }
    const started = Date.now();
    const ctx = await createApiContext({ config, profile: flags.profile, includeWrites, test: { ...test, suite: suite.name } });
    let status = "passed";
    let error = "";
    let skipReason = "";
    try {
      const limit = test.timeout || 60000;
      await Promise.race([
        test.run(ctx),
        new Promise((_, reject) => setTimeout(() => reject(new Error(`test timeout after ${limit}ms`)), limit)),
      ]);
    } catch (err) {
      if (err instanceof SkipError) {
        status = "skipped";
        skipReason = err.skipReason;
      } else {
        status = "failed";
        error = err?.message || String(err);
      }
    }
    const cleanupErrors = await ctx.cleanupAll();
    if (cleanupErrors.length) {
      if (status === "passed") {
        status = "failed";
        error = `cleanup failed: ${cleanupErrors[0]}`;
      } else {
        ctx.note("cleanupErrors", cleanupErrors);
      }
    }
    const r = {
      suite: suite.name,
      name: test.name,
      catalog: test.catalog || [],
      priority: test.priority || "",
      smoke: Boolean(test.smoke),
      mutation: Boolean(test.mutation),
      status,
      skipReason: skipReason || undefined,
      error: error || undefined,
      durationMs: Date.now() - started,
      notes: ctx.notes,
      traceIds: ctx.traceIds,
    };
    results.push(r);
    const icon = status === "passed" ? "✓" : status === "skipped" ? "○" : "✗";
    console.log(`  ${icon} [${suite.name}] ${test.name} (${r.durationMs}ms)${status === "skipped" ? ` — ${skipReason}` : ""}`);
    if (error) console.log(`      ${error.split("\n")[0]}`);
  }
}

const counts = { passed: 0, failed: 0, skipped: 0 };
for (const r of results) counts[r.status] += 1;
const report = {
  startedAt: new Date().toISOString(),
  domain,
  profile: flags.profile,
  mode,
  urls,
  counts,
  results,
};
fs.mkdirSync(path.dirname(path.resolve(jsonPath)), { recursive: true });
fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2));
console.log(`\nSummary: ${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped`);
console.log(`JSON: ${jsonPath}`);
process.exit(counts.failed > 0 ? 1 : 0);
