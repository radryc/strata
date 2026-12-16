import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = path.resolve(HERE, "..", "..");

let cached = null;

function parseEnvFile(filePath) {
  const out = {};
  if (!filePath) return out;
  let resolved = filePath;
  if (resolved.startsWith("~/")) resolved = path.join(process.env.HOME || "", resolved.slice(2));
  let text = "";
  try {
    text = fs.readFileSync(resolved, "utf8");
  } catch {
    return out;
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    const key = line.slice(0, idx).trim().replace(/^export\s+/, "");
    let value = line.slice(idx + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    out[key] = value;
  }
  return out;
}

function kubectlJson(args) {
  try {
    const out = execFileSync("kubectl", args, { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 5000 });
    return JSON.parse(out);
  } catch {
    return null;
  }
}

function kubeSecret(namespace, name) {
  if (process.env.STRATA_E2E_NO_KUBECTL === "1") return {};
  const secret = kubectlJson(["-n", namespace, "get", "secret", name, "-o", "json"]);
  const out = {};
  if (!secret?.data) return out;
  for (const [key, value] of Object.entries(secret.data)) {
    try {
      out[key] = Buffer.from(value, "base64").toString("utf8");
    } catch {
      /* ignore malformed data */
    }
  }
  return out;
}

function load() {
  if (cached) return cached;
  const envFile = process.env.STRATA_E2E_ENV_FILE || process.env.STRATA_E2E_SECRETS_FILE || path.join(REPO_ROOT, ".strata", "dev.env");
  const fileValues = parseEnvFile(envFile);
  const strataSecrets = kubeSecret("strata", "strata-secrets");
  const promAuth = kubeSecret("strata", "strata-prometheus-auth");
  const authentik = kubeSecret("authentik", "authentik");
  // Cluster secrets are the live source of truth for a running deployment;
  // .strata/dev.env is the fallback for offline/no-kubectl runs. Process env
  // always wins (checked first in get()).
  const merge = { ...fileValues, ...strataSecrets };
  const get = (...names) => {
    for (const name of names) {
      if (!name) continue;
      if (process.env[name] !== undefined && process.env[name] !== "") return process.env[name];
      if (merge[name] !== undefined && merge[name] !== "") return merge[name];
    }
    return "";
  };
  cached = { envFile, fileValues, strataSecrets, promAuth, authentik, get };
  return cached;
}

export function resolveSecret(...names) {
  return load().get(...names);
}

function normalizeBase(url) {
  return String(url || "").replace(/\/+$/, "");
}

export function buildUrls(domain = process.env.STRATA_E2E_DOMAIN || "strata.local") {
  const url = (envName, host, optional = false) => {
    if (process.env[envName]) return normalizeBase(process.env[envName]);
    if (optional) return "";
    return normalizeBase(`http://${host}.${domain}`);
  };
  return {
    domain,
    urls: {
      guardian: url("STRATA_E2E_GUARDIAN_URL", "guardian"),
      doctor: url("STRATA_E2E_DOCTOR_URL", "doctor"),
      monofs: url("STRATA_E2E_MONOFS_URL", "monofs"),
      kestrel: url("STRATA_E2E_KESTREL_URL", "kestrel"),
      atlas: url("STRATA_E2E_ATLAS_URL", "atlas"),
      atlasGateway: url("STRATA_E2E_ATLAS_GATEWAY_URL", "atlas-gateway"),
      authentik: url("STRATA_E2E_AUTHENTIK_URL", "authentik"),
      agent: normalizeBase(process.env.STRATA_E2E_AGENT_URL || `http://agent.${domain}`),
      lbEdge: normalizeBase(process.env.STRATA_E2E_LB_URL || process.env.STRATA_E2E_LB_EDGE_URL || `http://lb-edge.${domain}`),
      forge: process.env.STRATA_E2E_FORGE_URL ? normalizeBase(process.env.STRATA_E2E_FORGE_URL) : "",
      hub: process.env.STRATA_E2E_HUB_URL ? normalizeBase(process.env.STRATA_E2E_HUB_URL) : "",
      grafana: url("STRATA_E2E_GRAFANA_URL", "grafana"),
      prometheus: url("STRATA_E2E_PROMETHEUS_URL", "prometheus"),
      nightwatch: process.env.STRATA_E2E_NIGHTWATCH_URL ? normalizeBase(process.env.STRATA_E2E_NIGHTWATCH_URL) : "",
    },
  };
}

export function buildAuth() {
  const { get, promAuth, authentik } = load();
  const password = process.env.STRATA_E2E_PASSWORD || get("AUTHENTIK_BOOTSTRAP_PASSWORD") || authentik.AUTHENTIK_BOOTSTRAP_PASSWORD || "password";
  const tokens = {
    guardian: get("STRATA_E2E_GUARDIAN_TOKEN", "GUARDIAN_ACCESS_POLICY_TOKEN", "GUARDIAN_M2M_TOKEN", "MONOFS_TOKEN"),
    guardianInternal: get("STRATA_E2E_GUARDIAN_INTERNAL_TOKEN", "GUARDIAN_ACCESS_POLICY_TOKEN", "MONOFS_TOKEN"),
    doctor: get("STRATA_E2E_DOCTOR_TOKEN", "DOCTOR_BREAK_GLASS_TOKEN"),
    doctorIngest: get("STRATA_E2E_DOCTOR_INGEST_TOKEN", "DOCTOR_INGEST_AUTH_TOKEN"),
    monofs: get("STRATA_E2E_MONOFS_TOKEN", "MONOFS_TOKEN"),
    agent: get("STRATA_E2E_AGENT_TOKEN", "AGENT_API_TOKEN"),
    atlas: get("STRATA_E2E_ATLAS_TOKEN", "ATLAS_TOKEN"),
    lbEdge: get("STRATA_E2E_LB_TOKEN", "LB_EDGE_TOKEN", "MONOFS_TOKEN"),
    kestrel: get("STRATA_E2E_KESTREL_TOKEN", "KESTREL_API_TOKEN"),
    forge: get("STRATA_E2E_FORGE_TOKEN", "FORGE_TOKEN"),
    nightwatch: get("STRATA_E2E_NIGHTWATCH_TOKEN", "NIGHTWATCH_PROXY_TOKEN"),
    prometheusUser: process.env.STRATA_E2E_PROMETHEUS_USER || promAuth.username || "admin",
    prometheusPassword: process.env.STRATA_E2E_PROMETHEUS_PASSWORD || promAuth.password || "",
    grafanaUser: process.env.STRATA_E2E_GRAFANA_USER || "admin",
    grafanaPassword: process.env.STRATA_E2E_GRAFANA_PASSWORD || get("GRAFANA_ADMIN_PASSWORD") || "admin",
  };
  const normalized = {};
  for (const [key, value] of Object.entries(tokens)) normalized[key] = value || "";
  return {
    user: process.env.STRATA_E2E_USER || get("STRATA_E2E_USER") || "akadmin",
    password,
    tokens: normalized,
    personas: {
      admin: { user: process.env.STRATA_E2E_USER || "akadmin", password },
      maintainer: {
        user: process.env.STRATA_E2E_MAINTAINER_USER || "",
        password: process.env.STRATA_E2E_MAINTAINER_PASSWORD || "",
      },
      viewer: {
        user: process.env.STRATA_E2E_VIEWER_USER || "",
        password: process.env.STRATA_E2E_VIEWER_PASSWORD || "",
      },
      noPartition: {
        user: process.env.STRATA_E2E_NO_PARTITION_USER || "",
        password: process.env.STRATA_E2E_NO_PARTITION_PASSWORD || "",
      },
    },
  };
}

export function tokenStatus(auth) {
  return Object.fromEntries(Object.entries(auth.tokens).map(([k, v]) => [k, Boolean(v)]));
}
