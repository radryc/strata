const env = typeof __ENV !== "undefined" ? __ENV : {};

function base(value, fallback) {
  return String(value || fallback || "").replace(/\/+$/, "");
}

const domain = env.STRATA_E2E_DOMAIN || env.STRATA_LOAD_DOMAIN || "strata.local";

export const config = {
  domain,
  runId: env.STRATA_LOAD_RUN_ID || env.RUN_ID || `${env.PROFILE || "smoke"}-${Date.now()}`,
  profile: env.PROFILE || "smoke",
  scenario: env.SCENARIO || env.SCENARIO_NAME || "smoke",
  testid: env.TESTID || env.STRATA_LOAD_RUN_ID || env.RUN_ID || `${env.PROFILE || "smoke"}`,
  tenant: env.STRATA_LOAD_TENANT || env.STRATA_E2E_TENANT || "default",
  partition: env.STRATA_LOAD_PARTITION || env.STRATA_E2E_PARTITION || "doctor",
  sampleRate: Number(env.TRACE_SAMPLE_RATE || (env.PROFILE === "smoke" ? "1.0" : "0.1")),
  tailMs: Number(env.TAIL_MS || "250"),
  requestTimeout: env.REQUEST_TIMEOUT || "15s",
  allowMutations: env.LOAD_ENABLE_MUTATIONS === "1",
  loadgenPod: env.LOADGEN_POD || "external",
  urls: {
    guardian: base(env.STRATA_LOAD_GUARDIAN_URL || env.STRATA_E2E_GUARDIAN_URL, `http://guardian.${domain}`),
    doctor: base(env.STRATA_LOAD_DOCTOR_URL || env.STRATA_E2E_DOCTOR_URL, `http://doctor.${domain}`),
    monofs: base(env.STRATA_LOAD_MONOFS_URL || env.STRATA_E2E_MONOFS_URL, `http://monofs.${domain}`),
    kestrel: base(env.STRATA_LOAD_KESTREL_URL || env.STRATA_E2E_KESTREL_URL, `http://kestrel.${domain}`),
    atlas: base(env.STRATA_LOAD_ATLAS_URL || env.STRATA_E2E_ATLAS_URL, `http://atlas.${domain}`),
    atlasGateway: base(env.STRATA_LOAD_ATLAS_GATEWAY_URL || env.STRATA_E2E_ATLAS_GATEWAY_URL, `http://atlas-gateway.${domain}`),
    agent: base(env.STRATA_LOAD_AGENT_URL || env.STRATA_E2E_AGENT_URL, `http://agent.${domain}`),
    lbEdge: base(env.STRATA_LOAD_LB_URL || env.STRATA_E2E_LB_URL || env.STRATA_E2E_LB_EDGE_URL, `http://lb-edge.${domain}`),
    forge: base(env.STRATA_LOAD_FORGE_URL || env.STRATA_E2E_FORGE_URL, ""),
    hub: base(env.STRATA_LOAD_HUB_URL || env.STRATA_E2E_HUB_URL, ""),
  },
  tokens: {
    guardian: env.GUARDIAN_ACCESS_POLICY_TOKEN || env.MONOFS_TOKEN || env.GUARDIAN_TOKEN || "",
    guardianInternal: env.GUARDIAN_ACCESS_POLICY_TOKEN || env.MONOFS_TOKEN || "",
    doctor: env.DOCTOR_BREAK_GLASS_TOKEN || env.STRATA_LOAD_DOCTOR_TOKEN || "",
    monofs: env.MONOFS_TOKEN || env.STRATA_LOAD_MONOFS_TOKEN || "",
    agent: env.AGENT_API_TOKEN || env.STRATA_LOAD_AGENT_TOKEN || "",
    atlas: env.ATLAS_TOKEN || env.STRATA_LOAD_ATLAS_TOKEN || "",
    lbEdge: env.LB_EDGE_TOKEN || env.LB_INTERNAL_TOKEN || env.MONOFS_TOKEN || env.STRATA_LOAD_LB_TOKEN || "",
    nightwatch: env.NIGHTWATCH_PROXY_TOKEN || "",
    forge: env.FORGE_TOKEN || env.STRATA_LOAD_FORGE_TOKEN || "",
    atlasVirtualKey: env.LOAD_ATLAS_VIRTUAL_KEY || "",
  },
  cookies: {
    guardian: env.LOAD_GUARDIAN_COOKIE || env.GUARDIAN_COOKIE || "",
    doctor: env.LOAD_DOCTOR_COOKIE || "",
    kestrel: env.LOAD_KESTREL_COOKIE || env.KESTREL_COOKIE || "",
  },
  kestrelWriteProject: env.KESTREL_WRITE_PROJECT || "",
};

export function requireToken(name) {
  const value = config.tokens[name];
  if (!value) throw new Error(`missing required token for ${name} (set the matching *_TOKEN environment variable; see docs/testing/load-runbook.md)`);
  return value;
}

export function weightedChoice(items) {
  // items: [{weight, ...}]
  const total = items.reduce((sum, item) => sum + Number(item.weight || 0), 0);
  let roll = Math.random() * total;
  for (const item of items) {
    roll -= Number(item.weight || 0);
    if (roll <= 0) return item;
  }
  return items[items.length - 1];
}

export function partitionQuery(extra = "") {
  const baseQuery = `tenant=${encodeURIComponent(config.tenant)}&partition=${encodeURIComponent(config.partition)}`;
  return extra ? `${baseQuery}&${extra}` : baseQuery;
}
