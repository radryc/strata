import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    guardian: openModel(config.profile, { name: "guardian", baselineRate: 30, baseRate: 20 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["guardian"] }),
};

const p = encodeURIComponent(config.partition);
const COOKIE_ENDPOINTS = [
  { weight: 25, method: "GET", path: "/api/overview", expectedStatuses: [200] },
  { weight: 15, path: `/api/partitions/${p}`, expectedStatuses: [200] },
  { weight: 10, path: `/api/partitions/${p}/topology`, expectedStatuses: [200] },
  { weight: 15, path: "/api/rollouts?all=true", expectedStatuses: [200] },
  { weight: 10, path: `/api/flags?${partitionQuery()}`, expectedStatuses: [200, 400, 502] },
  { weight: 10, path: "/api/sets", expectedStatuses: [200] },
  { weight: 10, path: "/api/pushers?limit=20", expectedStatuses: [200] },
];
const M2M_ENDPOINTS = [
  { weight: 30, path: "/api/m2m/overview", expectedStatuses: [200] },
  { weight: 25, path: "/api/m2m/partitions", expectedStatuses: [200] },
  { weight: 15, path: `/api/m2m/partitions/${p}`, expectedStatuses: [200] },
  { weight: 15, path: "/api/m2m/pushers?limit=20", expectedStatuses: [200] },
  { weight: 15, path: "/api/m2m/federation/partitions", expectedStatuses: [200] },
];

export function setup() {
  return { authMode: config.cookies.guardian ? "cookie" : "m2m-token" };
}

export default function () {
  const useCookie = Boolean(config.cookies.guardian);
  const items = useCookie ? COOKIE_ENDPOINTS : M2M_ENDPOINTS;
  const item = weightedChoice(items);
  get("guardian", item.path, {
    endpoint: "guardian",
    expectedStatuses: item.expectedStatuses,
    m2m: !useCookie,
    check: checkOk,
  });
  if (config.allowMutations && Math.random() < 0.02) {
    post("guardian", `/api/partitions/${p}/validate`, {}, {
      endpoint: "guardian",
      m2m: !useCookie,
      expectedStatuses: [200, 400, 403, 422],
    });
  }
}

export function handleSummary(data) {
  return summary(data);
}
