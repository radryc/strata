import { config } from "./config.js";

const profile = (config.profile || "smoke").toLowerCase();

const strict = {
  checks: ["rate>0.99"],
  dropped_iterations: ["count==0"],
  "endpoint_errors": ["rate<0.01"],
  "endpoint_duration": ["p(95)<500", "p(99)<1000"],
};

const budgets = {
  doctor_query: ["p(95)<150", "p(99)<300"],
  doctor_sql: ["p(95)<1000", "p(99)<1500"],
  doctor_alerting: ["p(95)<250", "p(99)<500"],
  guardian: ["p(95)<150", "p(99)<350"],
  monofs: ["p(95)<200", "p(99)<500"],
  kestrel_read: ["p(95)<100", "p(99)<300"],
  kestrel_write: ["p(95)<300", "p(99)<600"],
  atlas: ["p(95)<100", "p(99)<300"],
  atlas_gateway: ["p(95)<50", "p(99)<100"],
  agent: ["p(95)<150", "p(99)<300"],
  agent_ws: ["p(95)<200", "p(99)<500"],
  lb_edge: ["p(95)<50", "p(99)<250"],
  composite: ["p(95)<300", "p(99)<800"],
};

export function thresholdsFor(profileName, expectations = {}) {
  const p = (profileName || profile).toLowerCase();
  if (p === "smoke") {
    return {
      checks: ["rate>0.99"],
      dropped_iterations: ["count==0"],
    };
  }
  if (p === "stress") {
    // Overload profile: allow backpressure errors but never crash/5xx storms.
    return {
      checks: ["rate>0.85"],
      "endpoint_errors": ["rate<0.15"],
    };
  }
  if (p === "knee") {
    // Measurement profile: non-aborting thresholds; report latency curve.
    return {
      checks: ["rate>0.90"],
    };
  }
  const out = { ...strict };
  for (const name of expectations.endpoints || []) {
    const key = name in budgets ? name : null;
    if (key) out[`endpoint_duration{endpoint:${name}}`] = budgets[key];
  }
  if (expectations.endpointBudget) {
    for (const [endpoint, query] of Object.entries(expectations.endpointBudget)) {
      out[`endpoint_duration{endpoint:${endpoint}}`] = query;
    }
  }
  return out;
}

export const budgetsByProfile = budgets;
