import fs from "node:fs";
import path from "node:path";

function parseJsonResponse(text) {
  if (!text) throw new Error("empty AI response");
  const trimmed = text.trim().replace(/^```(?:json)?/i, "").replace(/```$/i, "").trim();
  try {
    return JSON.parse(trimmed);
  } catch {
    const start = trimmed.indexOf("{");
    const end = trimmed.lastIndexOf("}");
    if (start >= 0 && end > start) return JSON.parse(trimmed.slice(start, end + 1));
    throw new Error(`AI response was not JSON: ${trimmed.slice(0, 240)}`);
  }
}

function lastJsonValue(text) {
  const raw = String(text || "");
  let candidates = [];
  let depth = 0;
  let start = -1;
  let inString = false;
  let escaped = false;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (inString) {
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') { inString = true; continue; }
    if (ch === "{") {
      if (depth === 0) start = i;
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
      if (depth === 0 && start >= 0) {
        try { candidates.push(JSON.parse(raw.slice(start, i + 1))); } catch { /* keep scanning */ }
        start = -1;
      }
    }
  }
  return candidates.length ? candidates[candidates.length - 1] : null;
}

async function chatOnce(config, messages, maxTokens) {
  const endpoint = `${config.ai.endpoint}/chat/completions`;
  const headers = { "Content-Type": "application/json" };
  if (config.ai.apiKey) headers.Authorization = `Bearer ${config.ai.apiKey}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const body = {
      model: config.ai.model,
      temperature: 0.1,
      max_tokens: maxTokens,
      messages,
    };
    const effort = config.ai.reasoningEffort || (config.ai.provider === "deepseek" ? "low" : "");
    if (effort) body.reasoning_effort = effort;
    const response = await fetch(endpoint, {
      method: "POST",
      headers,
      signal: controller.signal,
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      const text = await response.text().catch(() => "");
      throw new Error(`AI endpoint ${response.status}: ${text.slice(0, 200)}`);
    }
    const data = await response.json();
    const message = data?.choices?.[0]?.message || {};
    let content = message.content;
    if (Array.isArray(content)) {
      content = content.map((part) => (typeof part === "string" ? part : part.text || "")).join("");
    }
    if (!String(content || "").trim()) {
      const finish = data?.choices?.[0]?.finish_reason || "unknown";
      if (finish === "length") return { retry: true, error: `empty AI response (finish_reason=length)` };
      const fallback = lastJsonValue(message.reasoning_content || message.reasoning || "");
      if (fallback) return { content: JSON.stringify(fallback) };
      throw new Error(`empty AI response (finish_reason=${finish})`);
    }
    return { content: String(content) };
  } finally {
    clearTimeout(timer);
  }
}

async function chat(config, messages, maxTokens = 3500) {
  const first = await chatOnce(config, messages, maxTokens);
  if (!first.retry) return first.content;
  // Reasoning models such as DeepSeek Flash can spend the whole first budget
  // on reasoning_content for large screenshots; retry once with a larger cap.
  const retryTokens = Math.max(maxTokens * 2, 6000);
  const second = await chatOnce(config, messages, retryTokens);
  if (!second.retry) return second.content;
  throw new Error(second.error || "empty AI response");
}

export async function aiReviewScreenshot(config, filePath, context = {}) {
  if (!config.ai.enabled) return null;
  try {
    const image = fs.readFileSync(filePath).toString("base64");
    const prompt = [
      "You are a strict UI QA reviewer for the Strata platform.",
      "Inspect this full-page screenshot for visual defects: blank/error pages, overlapping or clipped content,",
      "unreadable contrast, broken layout, stuck loading states, empty charts where data is expected,",
      "misleading error banners, and obvious accessibility problems.",
      "Return strict JSON only with shape:",
      '{"verdict":"pass|warn|fail","summary":"one sentence","issues":[{"severity":"high|medium|low","title":"...","detail":"..."}]}',
      "Use fail only for clearly broken user-visible state.",
      "Context: screenshots may show full-page captures of an app shell with internal scrolling; content extending below the viewport is normal, not clipping, unless it overlaps or is unexpectedly hidden.",
      "If a modal, command palette, or mobile navigation drawer is intentionally open in the test, treat its overlay as expected UI rather than a defect unless it is clearly broken.",
      "",
      `App: ${context.app || "unknown"}`,
      `Route: ${context.route || "unknown"}`,
      `Test: ${context.test || "unknown"}`,
      `URL: ${context.url || "unknown"}`,
    ].join("\n");
    const text = await chat(config, [
      {
        role: "user",
        content: [
          { type: "text", text: prompt },
          { type: "image_url", image_url: { url: `data:image/png;base64,${image}` } },
        ],
      },
    ]);
    const parsed = parseJsonResponse(text);
    return {
      path: filePath,
      verdict: parsed.verdict || "warn",
      summary: parsed.summary || "",
      issues: Array.isArray(parsed.issues) ? parsed.issues : [],
    };
  } catch (err) {
    return {
      path: filePath,
      verdict: "error",
      summary: `AI review failed: ${err.message}`,
      issues: [],
    };
  }
}

export async function aiTriageFailure(config, filePath, details) {
  if (!config.ai.enabled) return null;
  try {
    const parts = [{ type: "text", text: `Diagnose this UI E2E failure and suggest the most likely product bug vs test flake in <=3 bullets and strict JSON {"verdict":"product-bug|test-issue|environment","summary":"..."}.\n\nFailure: ${details.error}\nURL: ${details.url}\nConsole: ${JSON.stringify(details.consoleErrors || [])}\nFailed requests: ${JSON.stringify(details.failedRequests || [])}\nServer errors: ${JSON.stringify(details.serverErrors || [])}` }];
    if (filePath && fs.existsSync(filePath)) {
      parts.push({ type: "image_url", image_url: { url: `data:image/png;base64,${fs.readFileSync(filePath).toString("base64")}` } });
    }
    const text = await chat(config, [{ role: "user", content: parts }], 2500);
    const parsed = parseJsonResponse(text);
    return { verdict: parsed.verdict || "unknown", summary: parsed.summary || text.slice(0, 300) };
  } catch (err) {
    return { verdict: "error", summary: `AI triage failed: ${err.message}` };
  }
}
