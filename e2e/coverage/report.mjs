#!/usr/bin/env node
/**
 * Catalog -> tests/waivers coverage report.
 *
 * Parses API_CATALOG.md, UI_ELEMENTS_CATALOG.md, test metadata exported by the
 * UI and API suites, schema priorities, and e2e/coverage/map.yaml.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import uiSuites from "../ui/suites/index.mjs";
import apiSuites from "../api/suites/index.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const args = process.argv.slice(2);
const outIdx = args.indexOf("--out");
const outDir = path.resolve(outIdx >= 0 ? args[outIdx + 1] : process.env.STRATA_E2E_COVERAGE_OUT || "/tmp/strata-e2e-coverage");
const failOnUncovered = !args.includes("--allow-uncovered");

const apiCatalog = fs.readFileSync(path.join(ROOT, "e2e", "ui", "API_CATALOG.md"), "utf8");
const uiCatalog = fs.readFileSync(path.join(ROOT, "e2e", "ui", "UI_ELEMENTS_CATALOG.md"), "utf8");
const map = parse(fs.readFileSync(path.join(ROOT, "e2e", "coverage", "map.yaml"), "utf8")) || {};

const apiIds = new Set();
for (const line of apiCatalog.split(/\r?\n/)) {
  if (!line.startsWith("| API-")) continue;
  const id = line.slice(1).split("|")[0].replace(/`/g, "").trim();
  if (/^API-[A-Z]+-\d+$/.test(id)) apiIds.add(id);
}
const apiJourneys = new Set([...apiCatalog.matchAll(/\bJRN-API-[A-Z0-9]+-\d+\b/g)].map((m) => m[0]));
const uiJourneys = new Set([...uiCatalog.matchAll(/\bJRN-(?!API-)[A-Z0-9]+-\d+\b/g)].map((m) => m[0]));
const uiElements = new Set([...uiCatalog.matchAll(/\b(?:GRD|DOC|AGT|KES|FRG|ALT)-\d+\b/g)].map((m) => m[0]));

const catalog = new Set([...apiIds, ...apiJourneys, ...uiJourneys, ...uiElements]);

// Schema priorities for API IDs.
const apiPriority = new Map();
const schemaDir = path.join(ROOT, "e2e", "schemas");
for (const file of fs.readdirSync(schemaDir).filter((f) => f.endsWith(".openapi.yaml") || f.endsWith(".openapi.json"))) {
  const doc = parse(fs.readFileSync(path.join(schemaDir, file), "utf8"));
  for (const item of Object.values(doc.paths || {})) {
    for (const op of Object.values(item || {})) {
      for (const id of [op["x-strata-id"], ...(op["x-strata-additional-ids"] || [])].filter(Boolean)) {
        apiPriority.set(id, op["x-strata-priority"] || "P1");
      }
    }
  }
}

function priorityFor(id) {
  if (apiPriority.has(id)) return apiPriority.get(id);
  if (apiJourneys.has(id)) {
    // API journeys inherit P0 when they cover P0 flows.
    if (/^JRN-API-(ALERT|NAV-|TEL)/.test(id)) return "P0";
    return "P1";
  }
  if (uiElements.has(id)) return "P1";
  for (const [prio, patterns] of Object.entries(map.priority?.journeys || {})) {
    if (patterns.some((p) => new RegExp(p).test(id))) return prio;
  }
  return "P1";
}

const testIndex = new Map();
const unknownRefs = [];
function collectTests(suites, kind) {
  for (const suite of suites) {
    for (const test of suite.tests) {
      for (const id of test.catalog || []) {
        const ref = { kind, suite: suite.name, test: test.name, priority: test.priority || "" };
        if (!testIndex.has(id)) testIndex.set(id, []);
        testIndex.get(id).push(ref);
        if (!catalog.has(id) && /^(API|JRN|ALT|GRD|DOC|AGT|KES|FRG)-/.test(id)) unknownRefs.push(`${kind}:${suite.name}/${test.name}: ${id}`);
      }
    }
  }
}
collectTests(uiSuites, "ui");
collectTests(apiSuites, "api");
for (const entry of map.externalCoverage || []) {
  for (const id of entry.ids || []) {
    if (!testIndex.has(id)) testIndex.set(id, []);
    testIndex.get(id).push({ kind: "external", tool: entry.tool, note: entry.note });
  }
}

function waiverFor(id) {
  for (const waiver of map.waivers || []) {
    if ((waiver.ids || []).includes(id)) return waiver;
    if ((waiver.patterns || []).some((p) => new RegExp(p).test(id))) return waiver;
  }
  return null;
}

const buckets = {
  api_endpoints: { covered: 0, waived: 0, uncovered: 0 },
  api_journeys: { covered: 0, waived: 0, uncovered: 0 },
  ui_journeys: { covered: 0, waived: 0, uncovered: 0 },
  ui_elements: { covered: 0, waived: 0, uncovered: 0 },
};
const uncoveredP0 = [];
const uncovered = [];
const waived = [];
for (const id of [...catalog].sort()) {
  let bucket = "ui_elements";
  if (apiIds.has(id)) bucket = "api_endpoints";
  else if (apiJourneys.has(id)) bucket = "api_journeys";
  else if (uiJourneys.has(id)) bucket = "ui_journeys";
  const tests = testIndex.get(id) || [];
  const priority = priorityFor(id);
  if (tests.length) {
    buckets[bucket].covered += 1;
  } else {
    const waiver = waiverFor(id);
    if (waiver) {
      buckets[bucket].waived += 1;
      waived.push({ id, bucket, priority, reason: waiver.reason, owner: waiver.owner || map.defaults?.owner, reviewBy: waiver.reviewBy || map.defaults?.reviewBy });
    } else {
      buckets[bucket].uncovered += 1;
      const entry = { id, bucket, priority };
      uncovered.push(entry);
      if (priority === "P0") uncoveredP0.push(entry);
    }
  }
}

const totals = Object.values(buckets).reduce((acc, b) => ({
  total: acc.total + b.covered + b.waived + b.uncovered,
  covered: acc.covered + b.covered,
  waived: acc.waived + b.waived,
  uncovered: acc.uncovered + b.uncovered,
}), { total: 0, covered: 0, waived: 0, uncovered: 0 });

const report = {
  generatedAt: new Date().toISOString(),
  counts: totals,
  buckets,
  uncoveredP0,
  uncovered,
  waived,
  unknownRefs,
  tests: {
    ui: { suites: uiSuites.length, tests: uiSuites.reduce((n, s) => n + s.tests.length, 0) },
    api: { suites: apiSuites.length, tests: apiSuites.reduce((n, s) => n + s.tests.length, 0) },
  },
};

fs.mkdirSync(outDir, { recursive: true });
const jsonPath = path.join(outDir, "report.json");
const mdPath = path.join(outDir, "report.md");
fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2));
const lines = [
  "# Strata E2E catalog coverage",
  "",
  `Generated: ${report.generatedAt}`,
  "",
  `- Total catalog IDs: **${totals.total}**`,
  `- Covered by tests: **${totals.covered}**`,
  `- Explicitly waived: **${totals.waived}**`,
  `- Uncovered: **${totals.uncovered}** (P0: ${uncoveredP0.length})`,
  "",
  "| Bucket | Covered | Waived | Uncovered |",
  "| --- | ---: | ---: | ---: |",
  ...Object.entries(buckets).map(([name, b]) => `| ${name} | ${b.covered} | ${b.waived} | ${b.uncovered} |`),
  "",
];
if (uncoveredP0.length) {
  lines.push("## Uncovered P0", "", ...uncoveredP0.map((u) => `- ${u.id} (${u.bucket})`), "");
}
if (unknownRefs.length) {
  lines.push("## Test metadata references not in catalogs", "", ...unknownRefs.map((u) => `- ${u}`), "");
}
fs.writeFileSync(mdPath, lines.join("\n"));

console.log(`Coverage: ${totals.covered}/${totals.total} covered, ${totals.waived} waived, ${totals.uncovered} uncovered (P0 uncovered: ${uncoveredP0.length})`);
for (const [name, b] of Object.entries(buckets)) console.log(`  ${name}: ${b.covered} covered, ${b.waived} waived, ${b.uncovered} uncovered`);
if (uncoveredP0.length) {
  console.log(`\nUncovered P0 (${uncoveredP0.length}): ${uncoveredP0.map((u) => u.id).join(", ")}`);
}
if (unknownRefs.length) console.log(`Test references unknown catalog IDs: ${unknownRefs.length}`);
console.log(`Report: ${jsonPath}`);
console.log(`Markdown: ${mdPath}`);
if (failOnUncovered && (uncoveredP0.length || unknownRefs.length)) process.exit(1);
