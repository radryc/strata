import { config, weightedChoice } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    lb_edge: openModel(config.profile, { name: "lb-edge", baselineRate: 80, baseRate: 40 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["lb_edge"] }),
};

const ENDPOINTS = [
  { weight: 30, path: "/api/overview" },
  { weight: 25, path: "/api/routes" },
  { weight: 15, path: "/services" },
  { weight: 10, path: "/api/drains" },
  { weight: 5, path: "/healthz", authNone: true },
  { weight: 15, path: "/api/me" },
];

export default function () {
  const item = weightedChoice(ENDPOINTS);
  get("lbEdge", item.path, { endpoint: "lb_edge", authNone: Boolean(item.authNone), expectedStatuses: [200], check: item.authNone ? null : checkOk });
  const mutatePort = __ENV.LOAD_LB_MUTATE_PORT;
  if (config.allowMutations && mutatePort && Math.random() < 0.02) {
    const action = Math.random() < 0.5 ? "drain" : "restore";
    post("lbEdge", `/api/routes/${encodeURIComponent(mutatePort)}/${action}`, action === "drain" ? { reason: `load ${config.runId}`, ttl: "15s" } : {}, {
      endpoint: "lb_edge",
      expectedStatuses: [200, 404, 503],
    });
  }
}

export function handleSummary(data) {
  return summary(data);
}
