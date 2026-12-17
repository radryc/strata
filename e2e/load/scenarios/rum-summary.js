import { config } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

const TENANT = __ENV.STRATA_RUM_TENANT || "default";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    rum_summary: openModel(config.profile, { name: "rum-summary", baselineRate: 20, baseRate: 20 }),
  },
  thresholds: thresholdsFor(config.profile, {
    endpoints: ["rum_summary"],
    endpointBudget: { rum_summary: ["p(95)<500", "p(99)<1000"] },
  }),
};

export function setup() {
  return { runId: config.runId, profile: config.profile, scenario: config.scenario, tenant: TENANT };
}

export default function () {
  get("doctor", `/v1/rum/summary?tenant=${encodeURIComponent(TENANT)}`, {
    endpoint: "rum_summary",
    expectedStatuses: [200],
    check: checkOk,
  });
}

export function handleSummary(data) {
  return summary(data);
}
