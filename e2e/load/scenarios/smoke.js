import { check } from "k6";
import { config, weightedChoice, partitionQuery } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    smoke: openModel("smoke", { name: "smoke", rate: 5, smokeDuration: "20s" }),
  },
  thresholds: thresholdsFor("smoke"),
};

const ENDPOINTS = [
  { weight: 20, service: "guardian", path: "/api/m2m/overview", endpoint: "guardian", expectedStatuses: [200], m2m: true },
  { weight: 10, service: "guardian", path: "/api/m2m/partitions", endpoint: "guardian", expectedStatuses: [200], m2m: true },
  { weight: 25, service: "doctor", path: `/api/v1/query?query=vector(1)&${partitionQuery()}`, endpoint: "doctor_query", expectedStatuses: [200] },
  { weight: 10, service: "doctor", path: `/v1/logs/search?${partitionQuery("limit=5")}`, endpoint: "doctor_query", expectedStatuses: [200] },
  { weight: 10, service: "monofs", path: "/api/status", endpoint: "monofs", expectedStatuses: [200] },
  { weight: 5, service: "monofs", path: "/api/repositories", endpoint: "monofs", expectedStatuses: [200] },
  { weight: 5, service: "kestrel", path: "/healthz", endpoint: "kestrel_read", authNone: true, expectedStatuses: [200] },
  { weight: 5, service: "atlas", path: "/healthz", endpoint: "atlas", authNone: true, expectedStatuses: [200] },
  { weight: 5, service: "atlas", path: "/v1/pools", endpoint: "atlas", expectedStatuses: [200] },
  { weight: 5, service: "atlasGateway", path: "/healthz", endpoint: "atlas_gateway", authNone: true, expectedStatuses: [200] },
];

export function setup() {
  return { runId: config.runId, profile: config.profile, scenario: config.scenario };
}

export default function () {
  const item = weightedChoice(ENDPOINTS);
  get(item.service, item.path, {
    endpoint: item.endpoint,
    expectedStatuses: item.expectedStatuses,
    m2m: item.m2m,
    check: item.authNone ? null : checkOk,
  });
}

export function handleSummary(data) {
  return summary(data);
}
