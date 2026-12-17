import { config } from "./config.js";

function envNumber(name, fallback) {
  const raw = __ENV[name];
  if (raw === undefined || raw === "") return fallback;
  const value = Number(raw);
  return Number.isFinite(value) ? value : fallback;
}

/**
 * Build an open-model executor configuration for the active load profile.
 * Arrival-rate executors keep firing at the target rate when the SUT stalls so
 * coordinated-omission-free p99/p99.9 spikes are visible. No trailing sleep is
 * used in iterations.
 */
export function openModel(profile, options = {}) {
  const duration = options.duration || envNumber("DURATION_SECONDS", 0);
  const rate = options.rate || envNumber("RATE", 0);
  const maxVUs = options.maxVUs || envNumber("MAX_VUS", 0);
  const preAllocatedVUs = options.preAllocatedVUs || envNumber("PRE_ALLOCATED_VUS", 0);
  const p = (profile || config.profile || "smoke").toLowerCase();
  const tags = { scenario: options.name || config.scenario, profile: p, testid: config.testid };

  if (p === "smoke") {
    return {
      executor: "constant-arrival-rate",
      rate: rate || (options.smokeRate || 5),
      timeUnit: "1s",
      duration: duration ? `${duration}s` : (options.smokeDuration || "20s"),
      preAllocatedVUs: preAllocatedVUs || 5,
      maxVUs: maxVUs || 20,
      gracefulStop: "10s",
      tags,
    };
  }
  if (p === "knee" || p === "stress") {
    const startRate = rate || (options.baseRate || 10);
    const peakRate = envNumber("PEAK_RATE", p === "stress" ? startRate * 8 : startRate * 4);
    const stageSeconds = duration || envNumber("STAGE_SECONDS", p === "stress" ? 60 : 45);
    const warmup = envNumber("WARMUP_SECONDS", 30);
    const cooldown = envNumber("COOLDOWN_SECONDS", 20);
    return {
      executor: "ramping-arrival-rate",
      startRate,
      timeUnit: "1s",
      preAllocatedVUs: preAllocatedVUs || Math.max(20, Math.ceil(peakRate)),
      maxVUs: maxVUs || Math.max(100, Math.ceil(peakRate * 4)),
      stages: [
        { target: startRate, duration: `${warmup}s` },
        { target: peakRate, duration: `${stageSeconds}s` },
        { target: peakRate, duration: `${stageSeconds}s` },
        { target: startRate, duration: `${cooldown}s` },
      ],
      gracefulStop: "30s",
      tags,
    };
  }
  if (p === "spike") {
    const base = rate || (options.baseRate || 20);
    const burst = envNumber("BURST_RATE", base * 5);
    const burstSec = envNumber("BURST_SECONDS", 30);
    const spikeBaseSec = envNumber("SPIKE_BASE_SECONDS", 30);
    const rampSec = envNumber("SPIKE_RAMP_SECONDS", 10);
    return {
      executor: "ramping-arrival-rate",
      startRate: base,
      timeUnit: "1s",
      preAllocatedVUs: preAllocatedVUs || Math.max(20, base * 2),
      maxVUs: maxVUs || Math.max(120, burst * 3),
      stages: [
        { target: base, duration: `${spikeBaseSec}s` },
        { target: burst, duration: `${rampSec}s` },
        { target: burst, duration: `${burstSec}s` },
        { target: base, duration: `${spikeBaseSec}s` },
        { target: base, duration: `${spikeBaseSec}s` },
      ],
      gracefulStop: "30s",
      tags,
    };
  }
  // baseline / soak / regression
  const targetRate = rate || (options.baselineRate || 20);
  let targetDuration = duration ? `${duration}s` : (options.baselineDuration || "5m");
  if (p === "soak" && !duration) targetDuration = options.soakDuration || "30m";
  return {
    executor: "constant-arrival-rate",
    rate: targetRate,
    timeUnit: "1s",
    duration: targetDuration,
    preAllocatedVUs: preAllocatedVUs || Math.max(10, Math.ceil(targetRate / 2)),
    maxVUs: maxVUs || Math.max(50, targetRate * 3),
    gracefulStop: "30s",
    tags,
  };
}
