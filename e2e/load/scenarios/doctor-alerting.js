import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    doctor_alerting: openModel(config.profile, { name: "doctor-alerting", baselineRate: 40, baseRate: 20 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["doctor_alerting"] }),
};

const ENDPOINTS = [
  { weight: 25, method: "GET", path: `/v1/alerts?${partitionQuery()}` },
  { weight: 15, method: "GET", path: `/v1/alerts/inventory?${partitionQuery()}` },
  { weight: 10, method: "GET", path: `/v1/alerts/capabilities?${partitionQuery()}` },
  { weight: 15, method: "GET", path: `/v1/slos?${partitionQuery()}` },
  { weight: 10, method: "GET", path: `/v1/incidents?${partitionQuery()}` },
  { weight: 10, method: "GET", path: `/v1/alert-sets?${partitionQuery()}` },
  { weight: 10, method: "GET", path: `/v1/alerts/rules?${partitionQuery()}` },
  { weight: 5, method: "POST", path: `/v1/alerts/rules/preview?${partitionQuery()}`, body: { expr: "vector(1) > 0" } },
];

export default function () {
  const item = weightedChoice(ENDPOINTS);
  if (item.method === "POST") post("doctor", item.path, item.body, { endpoint: "doctor_alerting", expectedStatuses: [200], check: checkOk });
  else get("doctor", item.path, { endpoint: "doctor_alerting", expectedStatuses: [200], check: checkOk });
}

export function handleSummary(data) {
  return summary(data);
}
