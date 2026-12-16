#!/usr/bin/env node
/**
 * Verify e2e/schemas manifests against the API catalog and optionally probe live
 * routes for smoke-listed operations.
 *
 * Usage: node e2e/schemas/scripts/verify-routes.mjs [--live] [--json out.json]
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { buildAuth, buildUrls } from "../../lib/env.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..", "..");
const SCHEMA_DIR = path.join(ROOT, "e2e", "schemas");
const CATALOG = path.join(ROOT, "e2e", "ui", "API_CATALOG.md");
const args = process.argv.slice(2);
const live = args.includes("--live");
const jsonOutIdx = args.indexOf("--json");
const jsonOut = jsonOutIdx >= 0 ? args[jsonOutIdx + 1] : "";

const catalogIds = new Set();
for (const line of fs.readFileSync(CATALOG, "utf8").split(/\r?\n/)) {
  if (!line.startsWith("| API-")) continue;
  const id = line.slice(1).split("|")[0].replace(/`/g, "").trim();
  if (/^API-[A-Z]+-\d+$/.test(id)) catalogIds.add(id);
}

const VALID_METHODS = new Set(["get", "put", "post", "delete", "patch", "head", "options"]);
const files = fs.readdirSync(SCHEMA_DIR).filter((f) => f.endsWith(".openapi.yaml") || f.endsWith(".openapi.json"));
const schemaIds = new Map();
const operations = [];
const issues = [];

for (const file of files) {
  const doc = parse(fs.readFileSync(path.join(SCHEMA_DIR, file), "utf8"));
  if (doc.openapi !== "3.1.0") issues.push(`${file}: openapi version is ${doc.openapi}`);
  for (const [route, item] of Object.entries(doc.paths || {})) {
    if (!route.startsWith("/")) issues.push(`${file}: path ${route} does not start with /`);
    for (const [method, op] of Object.entries(item || {})) {
      if (!VALID_METHODS.has(method)) continue;
      const ids = [op["x-strata-id"], ...(op["x-strata-additional-ids"] || [])].filter(Boolean);
      if (!ids.length) issues.push(`${file}: ${method.toUpperCase()} ${route} missing x-strata-id`);
      for (const id of ids) {
        if (schemaIds.has(id)) issues.push(`duplicate schema ID ${id} (${schemaIds.get(id)} and ${file})`);
        schemaIds.set(id, `${file}:${method.toUpperCase()} ${route}`);
      }
      operations.push({ file, method, route, op });
    }
  }
}

const missing = [...catalogIds].filter((id) => !schemaIds.has(id)).sort();
const extra = [...schemaIds.keys()].filter((id) => !catalogIds.has(id)).sort();
if (missing.length) issues.push(`catalog IDs missing from schemas: ${missing.join(", ")}`);
if (extra.length) issues.push(`schema IDs not in catalog: ${extra.join(", ")}`);

const probeResults = [];
if (live) {
  const { urls } = buildUrls();
  const { tokens } = buildAuth();
  const appByFile = {
    "guardian.openapi.yaml": ["guardian", tokens.guardian],
    "flags.openapi.yaml": ["guardian", tokens.guardian],
    "forge.openapi.yaml": ["forge", tokens.forge],
    "doctor.openapi.yaml": ["doctor", tokens.doctor],
    "agent.openapi.json": ["agent", tokens.agent],
    "monofs.openapi.yaml": ["monofs", tokens.monofs],
    "kestrel.openapi.yaml": ["kestrel", tokens.kestrel],
    "lb-edge.openapi.yaml": ["lbEdge", tokens.lbEdge],
    "atlas.openapi.yaml": ["atlas", tokens.atlas],
    "hub.openapi.yaml": ["hub", tokens.forge],
  };
  for (const { file, method, route, op } of operations) {
    if (!op["x-strata-smoke"]) continue;
    if (route.includes("{")) continue;
    if (method !== "get") continue;
    const [app, token] = appByFile[file] || [];
    const base = urls[app];
    if (!base) continue;
    const headers = { Accept: "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (app === "guardian") headers["X-Guardian-Internal-Token"] = token;
    const url = `${base}${route}`;
    let status = 0;
    let err = "";
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      const res = await fetch(url, { headers, redirect: "manual", signal: controller.signal });
      clearTimeout(timer);
      status = res.status;
      await res.text().catch(() => "");
    } catch (e) {
      err = e.message;
    }
    probeResults.push({ id: op["x-strata-id"], app, method: "GET", route, status, error: err || undefined });
    if (status === 0) {
      if (app !== "forge" && app !== "hub") issues.push(`live probe ${op["x-strata-id"]} ${app} ${route} failed: ${err}`);
    } else if (status === 405 || (status >= 500 && status !== 502 && status !== 503)) {
      issues.push(`live probe ${op["x-strata-id"]} ${app} ${route} returned ${status}`);
    }
  }
}

const summary = {
  catalogIds: catalogIds.size,
  schemaIds: schemaIds.size,
  operations: operations.length,
  missing,
  extra,
  issues,
  live,
  probeResults,
};
if (jsonOut) {
  fs.mkdirSync(path.dirname(path.resolve(jsonOut)), { recursive: true });
  fs.writeFileSync(jsonOut, JSON.stringify(summary, null, 2));
}
console.log(`Schemas: ${schemaIds.size}/${catalogIds.size} catalog API IDs mapped across ${operations.length} operations`);
if (live) console.log(`Live probes: ${probeResults.length}`);
if (issues.length) {
  for (const issue of issues) console.error(`✗ ${issue}`);
  process.exit(1);
}
console.log("✓ schema/catalog drift check passed");
