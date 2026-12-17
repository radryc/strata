import { config, weightedChoice } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, post, checkOk } from "../lib/http.js";
import { hasAuth } from "../lib/auth.js";
import { summary } from "../lib/summary.js";

const scenarios = {
  kestrel_read: openModel(config.profile, { name: "kestrel-read", baselineRate: 50, baseRate: 30 }),
};

if (config.kestrelWriteProject) {
  scenarios.kestrel_write = openModel(config.profile, {
    name: "kestrel-write",
    baselineRate: 15,
    baseRate: 10,
    // keep writer concurrency bounded to isolate SQLite write serialization
  });
  scenarios.kestrel_write.exec = "kestrelWrite";
}

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios,
  thresholds: thresholdsFor(config.profile, { endpoints: ["kestrel_read", "kestrel_write"] }),
};

const READ_ENDPOINTS = [
  { weight: 15, path: "/api/v1/me" },
  { weight: 10, path: "/api/v1/meta" },
  { weight: 15, path: "/api/v1/projects" },
  { weight: 15, path: "/api/v1/inbox" },
  { weight: 15, path: "/api/v1/events?limit=20" },
  { weight: 10, path: "/api/v1/oncall" },
  { weight: 10, path: "/healthz" },
];

export function setup() {
  if (!hasAuth("kestrel")) {
    throw new Error("Kestrel load scenario requires LOAD_KESTREL_COOKIE (OIDC mode) or KESTREL_API_TOKEN; run-load.sh can establish the cookie automatically");
  }
  return { runId: config.runId, profile: config.profile };
}

export default function () {
  const item = weightedChoice(READ_ENDPOINTS);
  if (item.path === "/healthz") {
    get("kestrel", item.path, { endpoint: "kestrel_read", authNone: true, expectedStatuses: [200] });
  } else {
    get("kestrel", item.path, { endpoint: "kestrel_read", expectedStatuses: [200], check: checkOk });
  }
}

// Separate write function used by the kestrel_write executor when
// KESTREL_WRITE_PROJECT is configured.
export function kestrelWrite() {
  const p = encodeURIComponent(config.kestrelWriteProject);
  const percent = ["kestrel_write", "kestrel_write_title"];
  if (Math.random() < 0.5) {
    post("kestrel", `/api/v1/projects/${p}/issues`, { title: `load ${config.runId} ${Date.now()}`, body: "ephemeral load fixture", priority: "low" }, {
      endpoint: "kestrel_write",
      expectedStatuses: [200, 201, 403, 404],
      check: checkOk,
    });
  } else {
    post("kestrel", `/api/v1/projects/${p}/issues`, { title: `load ${config.runId}`, body: "ephemeral load fixture" }, {
      endpoint: "kestrel_write",
      expectedStatuses: [200, 201, 403, 404],
      check: checkOk,
    });
  }
}

export function handleSummary(data) {
  return summary(data);
}
