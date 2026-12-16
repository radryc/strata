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

async function chat(config, messages, maxTokens = 900) {
  const endpoint = `${config.ai.endpoint}/chat/completions`;
  const headers = { "Content-Type": "application/json" };
  if (config.ai.apiKey) headers.Authorization = `Bearer ${config.ai.apiKey}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const response = await fetch(endpoint, {
      method: "POST",
      headers,
      signal: controller.signal,
      body: JSON.stringify({
        model: config.ai.model,
        temperature: 0.1,
        max_tokens: maxTokens,
        messages,
      }),
    });
    if (!response.ok) {
      const body = await response.text().catch(() => "");
      throw new Error(`AI endpoint ${response.status}: ${body.slice(0, 200)}`);
    }
    const data = await response.json();
    const content = data?.choices?.[0]?.message?.content;
    if (Array.isArray(content)) {
      return content.map((part) => (typeof part === "string" ? part : part.text || "")).join("");
    }
    return String(content || "");
  } finally {
    clearTimeout(timer);
  }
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
    const text = await chat(config, [{ role: "user", content: parts }], 500);
    const parsed = parseJsonResponse(text);
    return { verdict: parsed.verdict || "unknown", summary: parsed.summary || text.slice(0, 300) };
  } catch (err) {
    return { verdict: "error", summary: `AI triage failed: ${err.message}` };
  }
}
