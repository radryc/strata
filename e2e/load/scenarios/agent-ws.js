import ws from "k6/ws";
import { check, sleep } from "k6";
import { Trend, Rate } from "k6/metrics";
import { config, weightedChoice } from "../lib/config.js";
import { openModel } from "../lib/profiles.js";
import { thresholdsFor } from "../lib/thresholds.js";
import { get, checkOk } from "../lib/http.js";
import { summary } from "../lib/summary.js";

const wsPong = new Rate("ws_pong");
const wsConnect = new Trend("ws_connect_ms", true);

const rest = openModel(config.profile, { name: "agent-rest", baselineRate: 30, baseRate: 15 });
const wsDuration = __ENV.DURATION_SECONDS ? `${__ENV.DURATION_SECONDS}s` : (config.profile === "smoke" ? "15s" : "5m");
const wsVus = Number(__ENV.WS_VUS || (config.profile === "smoke" ? 2 : 10));

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
  scenarios: {
    agent_rest: rest,
    agent_ws: {
      executor: "constant-vus",
      vus: wsVus,
      duration: wsDuration,
      gracefulStop: "10s",
      exec: "agentWs",
      tags: { scenario: config.scenario, profile: config.profile, testid: config.testid },
    },
  },
  thresholds: {
    ...thresholdsFor(config.profile, { endpoints: ["agent", "agent_ws"] }),
    ws_pong: ["rate>0.95"],
  },
};

const REST_ENDPOINTS = [
  { weight: 15, path: "/api/health", authNone: true },
  { weight: 15, path: "/api/agent", authNone: true },
  { weight: 20, path: "/api/sessions" },
  { weight: 20, path: "/api/nightwatch/overview" },
  { weight: 15, path: "/api/nightwatch/brief" },
  { weight: 15, path: "/api/nightwatch/incidents?limit=5" },
];

export function setup() {
  if (!config.tokens.agent) throw new Error("Agent load scenario requires AGENT_API_TOKEN");
  return { runId: config.runId, profile: config.profile };
}

export default function () {
  const item = weightedChoice(REST_ENDPOINTS);
  get("agent", item.path, { endpoint: "agent", authNone: Boolean(item.authNone), expectedStatuses: [200], check: item.authNone ? null : checkOk });
}

export function agentWs() {
  const wsBase = config.urls.agent.replace(/^http/, "ws");
  const url = `${wsBase}/ws/chat?token=${encodeURIComponent(config.tokens.agent)}`;
  const start = Date.now();
  let ponged = false;
  const res = ws.connect(url, { tags: { scenario: config.scenario, profile: config.profile } }, (socket) => {
    socket.on("open", () => {
      wsConnect.add(Date.now() - start);
      socket.send(JSON.stringify({ type: "ping" }));
    });
    socket.on("message", (message) => {
      if (!ponged && String(message).includes('"pong"')) {
        ponged = true;
        wsPong.add(1);
        socket.close();
      }
    });
    socket.on("close", () => {
      if (!ponged) wsPong.add(0);
    });
    socket.setTimeout(() => {
      if (!ponged) wsPong.add(0);
      socket.close();
    }, 5000);
  });
  check(res, { "ws status 101": (r) => r && r.status === 101 });
}

export function handleSummary(data) {
  return summary(data);
}
