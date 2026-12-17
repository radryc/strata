import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    doctor_query: openModel(config.profile, { name: "doctor-query", baselineRate: 100, baseRate: 50 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["doctor_query", "doctor_sql"] }),
};

const now = Math.floor(Date.now() / 1000);
const ENDPOINTS = [
  { weight: 20, service: "doctor", path: `/api/v1/query?query=vector(1)&${partitionQuery()}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/api/v1/query?query=sum(up)&${partitionQuery()}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/api/v1/query_range?query=vector(1)&start=${now - 3600}&end=${now}&step=60&${partitionQuery()}`, endpoint: "doctor_query" },
  { weight: 25, service: "doctor", path: `/v1/logs/search?${partitionQuery("limit=20&q=")}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/v1/traces/recent?${partitionQuery("limit=20")}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/v1/traces/recent?${partitionQuery("limit=20")}`, endpoint: "doctor_query" },
  { weight: 10, service: "doctor", path: `/v1/sql/query?${partitionQuery()}`, endpoint: "doctor_sql", method: "POST", body: { dataset: "logs", query: "SELECT 1", limit: 1 } },
  { weight: 5, service: "doctor", path: `/v1/services/discover?${partitionQuery()}`, endpoint: "doctor_query" },
];

export function setup() {
  return { runId: config.runId, profile: config.profile };
}

export default function () {
  const item = weightedChoice(ENDPOINTS);
  if (item.method === "POST") {
    post(item.service, item.path, item.body, { endpoint: item.endpoint, expectedStatuses: [200], check: checkOk });
  } else {
    get(item.service, item.path, { endpoint: item.endpoint, expectedStatuses: [200], check: checkOk });
  }
}

export function handleSummary(data) {
  return summary(data);
}
