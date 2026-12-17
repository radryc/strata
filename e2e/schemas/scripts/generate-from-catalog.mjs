#!/usr/bin/env node
/**
 * Generate OpenAPI 3.1 endpoint manifests from e2e/ui/API_CATALOG.md.
 *
 * The API catalog is the checked-in inventory until handwritten contracts are
 * maintained; this script keeps e2e/schemas/*.openapi.yaml in sync with every
 * catalog ID and attaches x-strata-* execution metadata used by the API test
 * runner, coverage report, and k6 scaffolding.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stringify } from "yaml";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..", "..");
const CATALOG = path.join(ROOT, "e2e", "ui", "API_CATALOG.md");
const OUT_DIR = path.join(ROOT, "e2e", "schemas");

const FILES = {
  GRD: { file: "guardian.openapi.yaml", title: "Guardian API" },
  FRG: { file: "forge.openapi.yaml", title: "Guardian Forge API" },
  DOC: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  SEN: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  INC: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  ONC: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  ING: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  RUL: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  AM: { file: "doctor.openapi.yaml", title: "Doctor API (query, sentinel, incidents, on-call, ruler, ingest, alertmanager)" },
  AGT: { file: "agent.openapi.json", title: "Agent API" },
  NW: { file: "nightwatch.openapi.json", title: "Nightwatch direct API" },
  MFS: { file: "monofs.openapi.yaml", title: "MonoFS Router API" },
  KES: { file: "kestrel.openapi.yaml", title: "Kestrel API" },
  LBE: { file: "lb-edge.openapi.yaml", title: "LB Edge API" },
  ATL: { file: "atlas.openapi.yaml", title: "Atlas API" },
  ATLGW: { file: "atlas.openapi.yaml", title: "Atlas API" },
  HUB: { file: "hub.openapi.yaml", title: "Hub API" },
};

// Documented smoke candidates (read-only or safe contract calls).
const SMOKE_IDS = new Set([
  "API-GRD-01", "API-GRD-02", "API-GRD-03", "API-GRD-07", "API-GRD-08", "API-GRD-09", "API-GRD-11", "API-GRD-15", "API-GRD-29", "API-GRD-36", "API-GRD-37", "API-GRD-38", "API-GRD-40", "API-GRD-42", "API-GRD-43", "API-GRD-45", "API-GRD-48", "API-GRD-55", "API-GRD-59", "API-GRD-61", "API-GRD-70", "API-GRD-71", "API-GRD-73", "API-GRD-74", "API-GRD-76", "API-GRD-78",
  "API-DOC-01", "API-DOC-02", "API-DOC-04", "API-DOC-05", "API-DOC-06", "API-DOC-07", "API-DOC-15", "API-DOC-16", "API-DOC-17", "API-DOC-18", "API-DOC-19", "API-DOC-20", "API-DOC-21", "API-DOC-22", "API-DOC-23", "API-DOC-24", "API-DOC-25", "API-DOC-26", "API-DOC-27", "API-DOC-29", "API-DOC-30", "API-DOC-31", "API-DOC-33", "API-DOC-35", "API-DOC-36", "API-DOC-37", "API-DOC-38", "API-DOC-39", "API-DOC-40", "API-DOC-41", "API-DOC-43", "API-DOC-48", "API-DOC-49", "API-DOC-52", "API-DOC-53", "API-DOC-54", "API-DOC-55", "API-DOC-56", "API-DOC-57", "API-DOC-58",
  "API-SEN-01", "API-SEN-05", "API-SEN-11", "API-SEN-12", "API-SEN-13", "API-SEN-14", "API-SEN-16", "API-SEN-17", "API-SEN-18", "API-SEN-19", "API-SEN-22", "API-SEN-23", "API-SEN-24", "API-SEN-25", "API-SEN-29", "API-SEN-30", "API-SEN-32", "API-SEN-36", "API-SEN-42",
  "API-INC-01", "API-INC-13", "API-INC-18", "API-INC-20",
  "API-ONC-01", "API-ONC-02", "API-ONC-06", "API-ONC-09",
  "API-ING-01", "API-ING-02",
  "API-RUL-01", "API-RUL-02",
  "API-AM-01", "API-AM-02", "API-AM-03",
  "API-AGT-01", "API-AGT-02", "API-AGT-03", "API-AGT-04", "API-AGT-05", "API-AGT-11", "API-AGT-13", "API-AGT-14", "API-AGT-15", "API-AGT-21", "API-AGT-28", "API-AGT-29", "API-AGT-30", "API-AGT-31", "API-AGT-34", "API-AGT-40", "API-AGT-41",
  "API-MFS-01", "API-MFS-02", "API-MFS-03", "API-MFS-07", "API-MFS-10", "API-MFS-12", "API-MFS-13", "API-MFS-15", "API-MFS-16", "API-MFS-17", "API-MFS-18", "API-MFS-19", "API-MFS-20", "API-MFS-22", "API-MFS-27", "API-MFS-29", "API-MFS-33", "API-MFS-35", "API-MFS-37", "API-MFS-39", "API-MFS-41", "API-MFS-44", "API-MFS-45", "API-MFS-47", "API-MFS-48", "API-MFS-50",
  "API-KES-01", "API-KES-03", "API-KES-04", "API-KES-05", "API-KES-11", "API-KES-13", "API-KES-26", "API-KES-28", "API-KES-29", "API-KES-30", "API-KES-31",
  "API-LBE-01", "API-LBE-02", "API-LBE-03", "API-LBE-04", "API-LBE-05", "API-LBE-06", "API-LBE-07", "API-LBE-10", "API-LBE-14",
  "API-ATL-01", "API-ATL-02", "API-ATL-03", "API-ATL-09", "API-ATL-10", "API-ATL-11", "API-ATL-12", "API-ATL-19",
  "API-ATLGW-01", "API-ATLGW-02",
  "API-FRG-01", "API-FRG-02", "API-FRG-03", "API-FRG-18", "API-FRG-19",
  "API-HUB-01", "API-HUB-02",
]);

const OVERRIDES = {
  "API-LBE-14": { method: "GET", path: "/api/{path}", auth: "auth", note: "Catch-all /api/* returns 404 JSON" },
  "API-ATL-23": { method: "POST", path: "/grpc/atlas/v1/AtlasControl", auth: "auth", note: "gRPC AtlasControl", protocol: "grpc" },
  "API-ATLGW-02": { method: "POST", path: "/{path}", auth: "virtual-key", note: "Catch-all model API proxy", mutation: true },
  "API-HUB-02": { method: "GET", path: "/", auth: "public", note: "Static site routes" },
  "API-HUB-03": { method: "POST", path: "/send", auth: "service-binding", note: "Contact worker internal endpoint (stratasre-contact.internal/send)" },
};

function cleanPath(raw) {
  let p = String(raw || "").replace(/`/g, "").trim();
  p = p.replace(/^https?:\/\/[^/]+/, "");
  p = p.replace(/[),;.]+$/g, "");
  p = p.replace(/\/\*/g, "/{path}").replace(/\*/g, "{path}");
  p = p.replace(/\{([A-Za-z0-9_]+):[^}]+\}/g, "{$1}");
  if (!p.startsWith("/")) p = `/${p}`;
  if (p.length > 1 && p.endsWith("/")) p = p.slice(0, -1);
  return p;
}

function parseRow(line) {
  const cells = line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  const id = cells[0].replace(/`/g, "").trim();
  if (!/^API-[A-Z]+-\d+$/.test(id)) return null;
  const rest = cells.slice(1);
  const authCell = rest.length >= 4 ? rest[1] : (rest.length >= 2 ? rest[1] : "");
  const text = rest.join(" | ");
  const override = OVERRIDES[id];
  if (override) {
    return {
      id,
      method: override.method,
      path: override.path,
      auth: override.auth,
      note: override.note || text,
      mutation: override.mutation ?? override.method !== "GET",
      protocol: override.protocol || "",
      text,
    };
  }
  let method = "";
  let rawPath = "";
  const m = text.match(/`?\b(GET|POST|PUT|DELETE|PATCH|WS)(?:\/(?:GET|POST|PUT|DELETE|PATCH|WS))*\s+([^\s`|,]+)/);
  if (m) {
    method = m[1];
    rawPath = m[2];
  } else {
    const m2 = text.match(/\b(GET|POST|PUT|DELETE|PATCH|WS)\b/);
    method = m2 ? m2[1] : "GET";
    const p = text.match(/(?<!https?:)(\/[A-Za-z0-9_{}*.:-]+(?:\/[A-Za-z0-9_{}*.:-]+)*)/);
    rawPath = p ? p[1] : `/__unparsed/${id.toLowerCase()}`;
  }
  rawPath = rawPath.replace(/[),;.]+$/g, "");
  const protocol = method === "WS" ? "websocket" : "";
  const httpMethod = method === "WS" ? "GET" : method.toLowerCase();
  const pathValue = cleanPath(rawPath);
  const authText = `${authCell} ${text}`.toLowerCase();
  let auth = "authenticated";
  if (/\bpublic\b/.test(authText)) auth = "public";
  else if (/internal token|internal-token|service token|service\/internal|hmac/.test(authText)) auth = "service-token";
  else if (/virtual-key|virtual key/.test(authText)) auth = "virtual-key";
  else if (/ingest token|ingest auth/.test(authText)) auth = "ingest-token";
  else if (/admin/.test(authText)) auth = "admin";
  else if (/operator|maintainer/.test(authText)) auth = "operator";
  else if (/bearer/.test(authText)) auth = "bearer";
  else if (/cookie|sso|oidc/.test(authText)) auth = "cookie";
  const mutation = !["GET", "HEAD"].includes(method.toUpperCase());
  const limits = [];
  for (const lim of ["32KiB", "32MiB", "20KiB", "7 days", "90d", "30s", "1000", "500", "11000", "≤", "max 4MiB", "1..", "range"]) {
    if (text.includes(lim)) limits.push(lim);
  }
  return {
    id,
    method: httpMethod,
    path: pathValue,
    auth,
    note: text.slice(0, 400),
    mutation,
    protocol,
    csrf: mutation && ["cookie", "authenticated", "admin", "operator"].includes(auth),
    limits,
    text,
  };
}

const text = fs.readFileSync(CATALOG, "utf8");
const manifests = new Map();
const seenIds = new Set();
for (const line of text.split(/\r?\n/)) {
  if (!line.startsWith("| API-")) continue;
  const row = parseRow(line);
  if (!row) continue;
  if (seenIds.has(row.id)) continue;
  seenIds.add(row.id);
  const family = row.id.split("-")[1];
  const idNum = Number(row.id.split("-").pop());
  const info = family === "GRD" && idNum >= 79
    ? { file: "flags.openapi.yaml", title: "Standalone strata-flags API" }
    : FILES[family];
  if (!info) continue;
  if (!manifests.has(info.file)) {
    manifests.set(info.file, {
      openapi: "3.1.0",
      info: {
        title: info.title,
        version: "1.0.0",
        description: "Generated from e2e/ui/API_CATALOG.md (source inventory until handwritten OpenAPI manifests replace it).",
      },
      servers: [{ url: "http://{host}.strata.local", variables: { host: { default: "guardian" } } }],
      tags: [],
      paths: {},
    });
  }
  const doc = manifests.get(info.file);
  const familyTag = family;
  if (!doc.tags.some((t) => t.name === familyTag)) doc.tags.push({ name: familyTag, description: `${familyTag} endpoints` });
  const pathItem = doc.paths[row.path] || (doc.paths[row.path] = {});
  const verb = String(row.method).toLowerCase();
  // A path can host multiple methods; duplicate IDs are avoided, duplicate method at same path gets a suffix note.
  if (pathItem[verb]) {
    // Keep first operation for the path/method; record additional catalog ID in an extension list.
    pathItem[verb]["x-strata-additional-ids"] = [
      ...(pathItem[verb]["x-strata-additional-ids"] || []),
      row.id,
    ];
    continue;
  }
  const op = {
    operationId: row.id.toLowerCase().replace(/-/g, "_"),
    summary: row.note.split("|")[0].trim().slice(0, 180) || row.id,
    tags: [familyTag],
    "x-strata-id": row.id,
    "x-strata-method": row.method.toUpperCase(),
    "x-strata-path": row.path,
    "x-strata-auth": row.auth,
    "x-strata-mutation": Boolean(row.mutation),
    "x-strata-csrf": Boolean(row.csrf),
    "x-strata-source": row.text.slice(0, 400),
    "x-strata-limits": row.limits,
    "x-strata-smoke": SMOKE_IDS.has(row.id),
    "x-strata-priority": SMOKE_IDS.has(row.id) ? "P0" : "P1",
  };
  if (row.protocol) op["x-strata-protocol"] = row.protocol;
  op.responses = { default: { description: "Documented contract response (see x-strata-source / API_CATALOG.md)" } };
  pathItem[verb] = op;
}

fs.mkdirSync(OUT_DIR, { recursive: true });
for (const [file, doc] of manifests.entries()) {
  const target = path.join(OUT_DIR, file);
  if (file.endsWith(".json")) {
    fs.writeFileSync(target, JSON.stringify(doc, null, 2) + "\n");
  } else {
    fs.writeFileSync(target, stringify(doc, { lineWidth: 120 }));
  }
  console.log(`wrote ${path.relative(ROOT, target)} (${Object.keys(doc.paths).length} paths)`);
}
console.log(`catalog API IDs parsed: ${seenIds.size}`);
