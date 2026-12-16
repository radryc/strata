import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const FRAMEWORK_DIR = path.resolve(HERE, "..");

function parseFlags(argv) {
  const flags = {
    headed: false,
    list: false,
    anonymous: false,
    aiReview: false,
    aiStrict: false,
    aiProvider: "",
    only: [],
    grep: "",
    artifacts: "",
    json: "",
    markdown: "",
    timeout: 30000,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      const value = argv[++i];
      if (value === undefined) throw new Error(`missing value for ${arg}`);
      return value;
    };
    switch (arg) {
      case "--headed": flags.headed = true; break;
      case "--list": flags.list = true; break;
      case "--anonymous": flags.anonymous = true; break;
      case "--ai-review": flags.aiReview = true; break;
      case "--ai-strict": flags.aiStrict = true; break;
      case "--ai-provider": flags.aiProvider = next().toLowerCase(); break;
      case "--only": flags.only.push(...next().split(",").map((s) => s.trim()).filter(Boolean)); break;
      case "--grep": flags.grep = next(); break;
      case "--artifacts-dir": flags.artifacts = next(); break;
      case "--json": flags.json = next(); break;
      case "--markdown": flags.markdown = next(); break;
      case "--timeout": flags.timeout = Number(next()); break;
      case "--help":
      case "-h":
        console.log(`strata UI E2E runner

Usage: node run.mjs [options]

Options:
  --headed                run Chromium visibly
  --only name[,name]      run only matching suites (platform, guardian, doctor, monofs, kestrel, atlas)
  --grep text             run only tests whose name contains text
  --list                  list suites/tests without running
  --anonymous             skip the shared SSO session setup
  --ai-review             send screenshots/failure context to a vision model (needs STRATA_E2E_AI_URL/KEY/MODEL)
  --ai-strict             fail a test if AI review returns verdict=fail
  --ai-provider name      AI provider preset: deepseek | opencode | openai (or env STRATA_E2E_AI_PROVIDER)
  --artifacts-dir dir     artifact directory (default e2e/ui/artifacts/<timestamp>)
  --json file             write machine-readable report
  --markdown file         write markdown report
  --timeout ms            per-test timeout (default 30000)
  -h, --help              show this help

Environment:
  STRATA_E2E_DOMAIN       default strata.local
  STRATA_E2E_GUARDIAN_URL, STRATA_E2E_DOCTOR_URL, STRATA_E2E_MONOFS_URL,
  STRATA_E2E_KESTREL_URL, STRATA_E2E_ATLAS_URL, STRATA_E2E_ATLAS_GATEWAY_URL,
  STRATA_E2E_AUTHENTIK_URL
  STRATA_E2E_USER         Authentik username (default akadmin)
  STRATA_E2E_PASSWORD     Authentik password (default password)
  STRATA_E2E_INCLUDE_WRITES=1  run UI mutation checks (creates/deletes an ephemeral partition)
  STRATA_E2E_AI_PROVIDER  AI provider preset: deepseek | opencode | openai
  STRATA_E2E_AI_ENV_FILE  optional KEY=VALUE file to read provider keys from (e.g. DEEPSEEK_KEY, OPEN_CODE)
  STRATA_E2E_AI_URL       OpenAI-compatible base URL for vision review, e.g. http://127.0.0.1:11434/v1
  STRATA_E2E_AI_KEY       API key for AI review (or DEEPSEEK_KEY / OPEN_CODE when using presets)
  STRATA_E2E_AI_MODEL     vision-capable model name (defaults: deepseek-flash, deepseek-v4.1-flash, gpt-4o-mini)`);
        process.exit(0);
      default:
        if (arg.startsWith("-")) throw new Error(`unknown option ${arg}`);
    }
  }
  return flags;
}

function normalizeBase(url) {
  return url.replace(/\/+$/, "");
}

function parseEnvFile(filePath) {
  const out = {};
  if (!filePath) return out;
  let resolved = filePath;
  if (resolved.startsWith("~/")) {
    resolved = path.join(process.env.HOME || "", resolved.slice(2));
  }
  let text = "";
  try {
    text = fs.readFileSync(resolved, "utf8");
  } catch {
    return out;
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    const key = line.slice(0, idx).trim().replace(/^export\s+/, "");
    let value = line.slice(idx + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    out[key] = value;
  }
  return out;
}

const AI_PROVIDERS = {
  deepseek: {
    endpoint: "https://api.deepseek.com",
    model: "deepseek-flash",
    keys: ["STRATA_E2E_AI_KEY", "DEEPSEEK_KEY", "DEEPSEEK_API_KEY"],
  },
  opencode: {
    endpoint: "https://opencode.ai/zen/v1",
    model: "deepseek-v4.1-flash",
    keys: ["STRATA_E2E_AI_KEY", "OPEN_CODE", "OPENCODE_API_KEY"],
  },
  openai: {
    endpoint: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
    keys: ["STRATA_E2E_AI_KEY", "OPENAI_API_KEY"],
  },
};

export function loadConfig(argv = process.argv.slice(2)) {
  const flags = parseFlags(argv);
  const domain = process.env.STRATA_E2E_DOMAIN || "strata.local";
  const fromEnv = (name, fallback) => normalizeBase(process.env[name] || `http://${name.toLowerCase()}.${domain}` || fallback);
  const urls = {
    guardian: normalizeBase(process.env.STRATA_E2E_GUARDIAN_URL || `http://guardian.${domain}`),
    doctor: normalizeBase(process.env.STRATA_E2E_DOCTOR_URL || `http://doctor.${domain}`),
    monofs: normalizeBase(process.env.STRATA_E2E_MONOFS_URL || `http://monofs.${domain}`),
    kestrel: normalizeBase(process.env.STRATA_E2E_KESTREL_URL || `http://kestrel.${domain}`),
    atlas: normalizeBase(process.env.STRATA_E2E_ATLAS_URL || `http://atlas.${domain}`),
    atlasGateway: normalizeBase(process.env.STRATA_E2E_ATLAS_GATEWAY_URL || `http://atlas-gateway.${domain}`),
    authentik: normalizeBase(process.env.STRATA_E2E_AUTHENTIK_URL || `http://authentik.${domain}`),
  };
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const artifactsDir = path.resolve(
    flags.artifacts || process.env.STRATA_E2E_ARTIFACTS || path.join(FRAMEWORK_DIR, "artifacts", stamp),
  );
  const envFile = process.env.STRATA_E2E_AI_ENV_FILE || "";
  const fileValues = parseEnvFile(envFile);
  const rawEnv = (name) => process.env[name] ?? fileValues[name] ?? "";
  const explicitProvider = (rawEnv("STRATA_E2E_AI_PROVIDER") || flags.aiProvider || "").toLowerCase();
  const providerName = explicitProvider || (rawEnv("DEEPSEEK_KEY") ? "deepseek" : rawEnv("OPEN_CODE") ? "opencode" : "openai");
  const provider = AI_PROVIDERS[providerName] || AI_PROVIDERS.openai;
  const aiUrl = (rawEnv("STRATA_E2E_AI_URL") || rawEnv("OPENAI_BASE_URL") || (providerName !== "openai" || explicitProvider ? provider.endpoint : "")).replace(/\/+$/, "");
  const aiKey = provider.keys.map(rawEnv).find((value) => value.trim()) || "";
  const aiModel = rawEnv("STRATA_E2E_AI_MODEL") || provider.model;
  const aiRequested = Boolean(flags.aiReview || flags.aiProvider || rawEnv("STRATA_E2E_AI_ENABLE") === "1" || rawEnv("STRATA_E2E_AI_REVIEW") === "1" || rawEnv("STRATA_E2E_AI_PROVIDER") || rawEnv("STRATA_E2E_AI_URL"));
  const ai = {
    enabled: aiRequested && Boolean(aiUrl) && (Boolean(aiKey) || providerName === "ollama"),
    requested: aiRequested,
    provider: providerName,
    endpoint: aiUrl || provider.endpoint,
    apiKey: aiKey,
    model: aiModel,
    strict: flags.aiStrict,
    envFile,
    reasoningEffort: rawEnv("STRATA_E2E_AI_REASONING_EFFORT") || (providerName === "deepseek" ? "low" : ""),
  };
  return {
    flags,
    domain,
    urls,
    auth: {
      user: process.env.STRATA_E2E_USER || "akadmin",
      password: process.env.STRATA_E2E_PASSWORD || "password",
    },
    authApps: ["guardian", "doctor", "monofs", "kestrel"],
    includeWrites: process.env.STRATA_E2E_INCLUDE_WRITES === "1",
    artifactsDir,
    ai,
    fromEnv,
  };
}
