import { config } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { post, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

const TENANT = __ENV.STRATA_RUM_TENANT || "default";
const ORIGIN = __ENV.STRATA_RUM_ORIGIN || "http://doctor.strata.local";
const BATCH_SIZE = Math.max(1, Math.min(200, Number(__ENV.STRATA_RUM_BATCH || "50")));

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    rum_ingest: openModel(config.profile, { name: "rum-ingest", baselineRate: 10, baseRate: 10 }),
  },
  thresholds: thresholdsFor(config.profile, {
    endpoints: ["rum_ingest"],
    endpointBudget: { rum_ingest: ["p(95)<500", "p(99)<1000"] },
  }),
};

export function setup() {
  return { runId: config.runId, profile: config.profile, scenario: config.scenario, tenant: TENANT };
}

function eventsFor(iteration) {
  const events = [];
  const base = `https://bench.acme.example/app/${iteration % 7}`;
  const push = (event) => events.push({ sessionId: `bench-s-${iteration % 100}`, url: base, ...event });
  for (let i = 0; i < BATCH_SIZE; i++) {
    const kind = i % 10;
    if (kind === 0) {
      push({ type: "page" });
    } else if (kind === 1 || kind === 2) {
      push({ type: "vital", name: "LCP", value: 1200 + ((iteration + i) % 900) });
    } else if (kind === 3) {
      push({ type: "vital", name: "INP", value: 40 + ((iteration + i) % 180) });
    } else if (kind === 4) {
      push({ type: "vital", name: "CLS", value: ((iteration + i) % 20) / 100 });
    } else if (kind === 5) {
      push({ type: "vital", name: "FCP", value: 600 + ((iteration + i) % 500) });
    } else if (kind === 6) {
      push({ type: "vital", name: "TTFB", value: 120 + ((iteration + i) % 240) });
    } else if (kind === 7) {
      push({ type: "resource", name: "script", value: 30 + ((iteration + i) % 200) });
    } else {
      push({
        type: "error",
        message: `synthetic benchmark error ${i % 5}`,
        stack: `at handler (${base}/app.js:${10 + (i % 20)}:2)`,
      });
    }
  }
  return events;
}

export default function () {
  post(
    "doctor",
    "/v1/rum/ingest",
    { tenant: TENANT, events: eventsFor(__ITER) },
    {
      endpoint: "rum_ingest",
      authNone: true,
      headers: { Origin: ORIGIN },
      expectedStatuses: [202],
      check: checkOk,
    }
  );
}

export function handleSummary(data) {
  return summary(data);
}
