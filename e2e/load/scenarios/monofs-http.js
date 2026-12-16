import { config, weightedChoice } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    monofs_http: openModel(config.profile, { name: "monofs-http", baselineRate: 60, baseRate: 30 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["monofs"] }),
};

const ENDPOINTS = [
  { weight: 20, method: "GET", path: "/api/status" },
  { weight: 20, method: "GET", path: "/api/repositories" },
  { weight: 15, method: "GET", path: "/api/routers" },
  { weight: 10, method: "GET", path: "/api/fetchers" },
  { weight: 10, method: "GET", path: "/api/fetchers/storage-objects" },
  { weight: 5, method: "GET", path: "/api/registry/stats" },
  { weight: 5, method: "GET", path: "/api/search/stats" },
  { weight: 15, method: "POST", path: "/api/search", body: { query: "", max_results: 10 } },
];

export default function () {
  const item = weightedChoice(ENDPOINTS);
  if (item.method === "POST") post("monofs", item.path, item.body, { endpoint: "monofs", expectedStatuses: [200, 400, 503], check: checkOk });
  else get("monofs", item.path, { endpoint: "monofs", expectedStatuses: [200], check: checkOk });
}

export function handleSummary(data) {
  return summary(data);
}
