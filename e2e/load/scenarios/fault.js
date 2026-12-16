import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

// Fault-injection profile: run composite-style traffic at ~50% of the selected
// baseline while an operator/script injects a controlled fault (for example
// killing a non-leader monofs node or pausing Valkey), then verify recovery.
// Expected transitions include bounded 502/503/504 error windows.
export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    fault: openModel("baseline", {
      name: "fault",
      baselineRate: Number(__ENV.FAULT_RATE || 20),
      baselineDuration: __ENV.FAULT_DURATION || "5m",
    }),
  },
  thresholds: {
    checks: ["rate>0.80"],
    "endpoint_errors": ["rate<0.25"],
  },
};

const p = encodeURIComponent(config.partition);
const MIX = [
  { weight: 25, service: "guardian", path: "/api/m2m/overview", endpoint: "guardian", m2m: true },
  { weight: 25, service: "doctor", path: `/api/v1/query?query=vector(1)&${partitionQuery()}`, endpoint: "doctor_query" },
  { weight: 15, service: "doctor", path: `/v1/logs/search?${partitionQuery("limit=10")}`, endpoint: "doctor_query" },
  { weight: 15, service: "monofs", path: "/api/status", endpoint: "monofs" },
  { weight: 10, service: "monofs", path: "/api/fetchers", endpoint: "monofs" },
  { weight: 5, service: "doctor", path: `/v1/sql/query?${partitionQuery()}`, endpoint: "doctor_sql", method: "POST", body: { dataset: "logs", query: "SELECT 1", limit: 1 } },
  { weight: 5, service: "lbEdge", path: "/api/overview", endpoint: "lb_edge" },
];

export default function () {
  const item = weightedChoice(MIX);
  const expectedStatuses = [200, 502, 503, 504];
  if (item.method === "POST") post(item.service, item.path, item.body, { endpoint: item.endpoint, expectedStatuses });
  else get(item.service, item.path, { endpoint: item.endpoint, m2m: item.m2m, expectedStatuses });
}

export function handleSummary(data) {
  return summary(data);
}
