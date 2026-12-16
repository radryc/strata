import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    composite: openModel(config.profile, { name: "composite", baselineRate: 80, baseRate: 40, soakDuration: "30m" }),
  },
  thresholds: thresholdsFor(config.profile, {
    endpoints: ["guardian", "doctor_query", "monofs", "kestrel_read", "atlas", "lb_edge", "agent"],
  }),
};

const p = encodeURIComponent(config.partition);
const MIX = [
  { weight: 18, service: "guardian", path: "/api/m2m/overview", endpoint: "guardian", m2m: true },
  { weight: 10, service: "guardian", path: `/api/m2m/partitions/${p}`, endpoint: "guardian", m2m: true },
  { weight: 20, service: "doctor", path: `/api/v1/query?query=vector(1)&${partitionQuery()}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/v1/logs/search?${partitionQuery("limit=10")}`, endpoint: "doctor_query" },
  { weight: 10, service: "monofs", path: "/api/status", endpoint: "monofs" },
  { weight: 8, service: "monofs", path: "/api/repositories", endpoint: "monofs" },
  { weight: 8, service: "kestrel", path: "/api/v1/inbox", endpoint: "kestrel_read" },
  { weight: 6, service: "atlas", path: "/v1/pools", endpoint: "atlas" },
  { weight: 5, service: "lbEdge", path: "/api/overview", endpoint: "lb_edge" },
  { weight: 5, service: "agent", path: "/api/nightwatch/overview", endpoint: "agent" },
  { weight: 5, service: "doctor", path: `/v1/sql/query?${partitionQuery()}`, endpoint: "doctor_sql", method: "POST", body: { dataset: "logs", query: "SELECT 1", limit: 1 } },
];

export function setup() {
  return { runId: config.runId, profile: config.profile, scenario: config.scenario };
}

export default function () {
  const item = weightedChoice(MIX);
  if (item.method === "POST") {
    post(item.service, item.path, item.body, { endpoint: item.endpoint, expectedStatuses: [200], check: checkOk });
  } else {
    get(item.service, item.path, { endpoint: item.endpoint, m2m: item.m2m, expectedStatuses: [200], check: checkOk });
  }
}

export function handleSummary(data) {
  return summary(data);
}
