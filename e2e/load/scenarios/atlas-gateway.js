import { config, weightedChoice } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    atlas_control: openModel(config.profile, { name: "atlas-gateway", baselineRate: 40, baseRate: 20 }),
  },
  thresholds: thresholdsFor(config.profile, { endpoints: ["atlas", "atlas_gateway"] }),
};

const CONTROL = [
  { weight: 30, path: "/v1/pools" },
  { weight: 20, path: "/v1/poolsets" },
  { weight: 20, path: "/v1/workloads" },
  { weight: 20, path: "/v1/keys" },
];

export default function () {
  const item = weightedChoice(CONTROL);
  get("atlas", item.path, { endpoint: "atlas", expectedStatuses: [200], check: checkOk });
  if (Math.random() < 0.25) {
    get("atlasGateway", "/healthz", { endpoint: "atlas_gateway", authNone: true, expectedStatuses: [200] });
  }
  if (config.tokens.atlasVirtualKey && Math.random() < 0.10) {
    post("atlasGateway", "/v1/chat/completions", { model: "gpt-4o-mini", messages: [] }, {
      endpoint: "atlas_gateway",
      authNone: true,
      bearer: config.tokens.atlasVirtualKey,
      expectedStatuses: [200, 401, 403, 429, 503],
    });
  }
}

export function handleSummary(data) {
  return summary(data);
}
