import fs from "node:fs";
import path from "node:path";
import { aiReviewScreenshot, aiTriageFailure } from "./ai.mjs";

function safeName(value) {
  return String(value).toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80) || "test";
}

function matchAny(patterns, text) {
  return (patterns || []).some((p) => (p instanceof RegExp ? p.test(text) : String(p).includes(text)));
}

async function settle(page, ms = 500) {
  await page.waitForLoadState("networkidle", { timeout: 4000 }).catch(() => {});
  if (ms > 0) await page.waitForTimeout(ms);
}

async function layoutMetrics(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const body = document.body;
    const visible = (el) => {
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };
    const text = (body?.innerText || "").trim();
    const brokenImages = [...document.images]
      .filter((img) => visible(img) && img.complete && img.naturalWidth === 0)
      .map((img) => img.currentSrc || img.src)
      .slice(0, 10);
    const loadingNodes = [...document.querySelectorAll("body *")]
      .filter((el) => visible(el) && el.children.length === 0 && /^(loading|loading…|loading\.\.\.|fetching|please wait)/i.test((el.textContent || "").trim()))
      .map((el) => (el.textContent || "").trim())
      .slice(0, 5);
    const interactive = [...document.querySelectorAll("button, a[href], [role=button]")].filter(visible);
    const unlabeled = interactive
      .filter((el) => {
        const label = el.getAttribute("aria-label") || el.getAttribute("title") || el.innerText || "";
        if (label.trim()) return false;
        const img = el.querySelector("img[alt]");
        return !(img && img.getAttribute("alt")?.trim());
      })
      .map((el) => el.outerHTML.slice(0, 120))
      .slice(0, 8);
    const headings = [...document.querySelectorAll("h1, h2")].filter(visible).map((h) => (h.textContent || "").trim()).filter(Boolean).slice(0, 8);
    const nav = performance.getEntriesByType("navigation")[0];
    return {
      title: document.title,
      url: location.href,
      textLength: text.length,
      horizontalOverflow: Math.max(0, doc.scrollWidth - doc.clientWidth),
      verticalOverflow: Math.max(0, doc.scrollHeight - doc.clientHeight),
      brokenImages,
      loadingNodes,
      unlabeledInteractive: unlabeled,
      interactiveCount: interactive.length,
      headings,
      performance: nav
        ? {
            domContentLoadedMs: Math.round(nav.domContentLoadedEventEnd),
            loadMs: Math.round(nav.loadEventEnd),
            transferSize: nav.transferSize,
          }
        : null,
      viewport: { width: window.innerWidth, height: window.innerHeight },
    };
  });
}

export async function runTestCase({ browser, storageState, suite, test, config, reporter }) {
  const started = Date.now();
  const testDir = path.join(config.artifactsDir, safeName(suite.name), safeName(test.name));
  fs.mkdirSync(testDir, { recursive: true });
  const context = await browser.newContext({
    storageState: test.anonymous ? undefined : storageState,
    viewport: test.viewport || { width: 1440, height: 900 },
    ignoreHTTPSErrors: true,
    acceptDownloads: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(test.timeout || config.flags.timeout);
  const tracing = test.trace !== false;
  if (tracing) {
    await context.tracing.start({ screenshots: true, snapshots: true, sources: false }).catch(() => {});
  }

  const consoleErrors = [];
  const pageErrors = [];
  const failedRequests = [];
  const serverErrors = [];
  const clientErrors = [];
  const aiScreenshots = [];
  const artifacts = [];
  const navLog = [];
  const allowedStatuses = test.allowedStatuses || [];

  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    const text = msg.text();
    if (matchAny(test.allowConsole, text)) return;
    consoleErrors.push({ text, location: msg.location() });
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));
  page.on("requestfailed", (req) => {
    const failure = req.failure()?.errorText || "";
    if (/ERR_ABORTED|NS_BINDING_ABORTED/i.test(failure)) return;
    if (matchAny(test.allowRequestFailure, req.url())) return;
    failedRequests.push({ method: req.method(), url: req.url(), error: failure });
  });
  page.on("response", (res) => {
    const status = res.status();
    if (status >= 500) {
      if (!matchAny(allowedStatuses, `${status} ${res.url()}`)) serverErrors.push({ status, url: res.url() });
    } else if (status >= 400) {
      if (!matchAny(allowedStatuses, `${status} ${res.url()}`)) clientErrors.push({ status, url: res.url() });
    }
  });
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame()) navLog.push(frame.url());
  });

  let currentApp = test.app || "guardian";
  const ctx = {
    page,
    context,
    config,
    suite,
    test,
    artifactsDir: testDir,
    url(app, pathname = "/") {
      const base = config.urls[app];
      if (!base) throw new Error(`unknown app ${app}`);
      if (/^https?:\/\//.test(pathname)) return pathname;
      return `${base}${pathname.startsWith("/") ? pathname : `/${pathname}`}`;
    },
    async open(app, pathname = "/", opts = {}) {
      currentApp = app;
      const response = await page.goto(ctx.url(app, pathname), {
        waitUntil: opts.waitUntil || "domcontentloaded",
        timeout: opts.timeout || 30000,
      });
      await settle(page, opts.settle ?? 600);
      return response;
    },
    async settle(ms = 400) {
      await settle(page, ms);
    },
    assert(condition, message) {
      if (!condition) throw new Error(message);
    },
    equal(actual, expected, message) {
      if (actual !== expected) throw new Error(`${message}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
    },
    includes(haystack, needle, message) {
      if (!String(haystack).includes(needle)) throw new Error(`${message}: expected ${JSON.stringify(needle)} in ${JSON.stringify(String(haystack).slice(0, 300))}`);
    },
    async screenshot(label, opts = {}) {
      const file = path.join(testDir, `${safeName(label)}.png`);
      await page.screenshot({ path: file, fullPage: opts.fullPage !== false });
      const rel = path.relative(config.artifactsDir, file).split(path.sep).join("/");
      artifacts.push(rel);
      reporter.artifact(file);
      if (config.ai.enabled) {
        const result = await aiReviewScreenshot(config, file, {
          app: currentApp,
          route: new URL(page.url()).pathname + new URL(page.url()).hash,
          test: test.name,
          url: page.url(),
        });
        if (result) {
          result.path = rel;
          aiScreenshots.push(result);
          const icon = result.verdict === "pass" ? "✓" : result.verdict === "fail" ? "✗" : "!";
          console.log(`      AI ${icon} ${result.verdict}: ${result.summary}`);
        }
      }
      return file;
    },
    async a11ySnapshot(label) {
      try {
        const snap = await page.locator("body").ariaSnapshot();
        const file = path.join(testDir, `${safeName(label)}.aria.yml`);
        fs.writeFileSync(file, snap);
        artifacts.push(path.relative(config.artifactsDir, file).split(path.sep).join("/"));
        reporter.artifact(file);
        return snap;
      } catch {
        return "";
      }
    },
    async checkLayout(opts = {}) {
      const metrics = await layoutMetrics(page);
      const failures = [];
      if (metrics.textLength < (opts.minText ?? 20)) failures.push(`page looks blank (text length ${metrics.textLength})`);
      if (metrics.horizontalOverflow > (opts.maxOverflow ?? 4)) failures.push(`horizontal overflow ${metrics.horizontalOverflow}px`);
      if (metrics.brokenImages.length > 0) failures.push(`broken images: ${metrics.brokenImages.join(", ")}`);
      if (!opts.allowLoading && metrics.loadingNodes.length > 0) failures.push(`stuck loading indicators: ${metrics.loadingNodes.join(", ")}`);
      if (opts.requireHeadings && metrics.headings.length === 0) failures.push("no visible h1/h2 heading");
      if (opts.maxUnlabeled != null && metrics.unlabeledInteractive.length > opts.maxUnlabeled) {
        failures.push(`too many unlabeled interactive elements (${metrics.unlabeledInteractive.length})`);
      }
      if (opts.maxLoadMs && metrics.performance?.loadMs > opts.maxLoadMs) {
        failures.push(`page load ${metrics.performance.loadMs}ms exceeds budget ${opts.maxLoadMs}ms`);
      }
      if (failures.length) throw new Error(`layout check failed: ${failures.join("; ")}`);
      return metrics;
    },
    async apiRequest(app, pathname, opts = {}) {
      const response = await context.request.fetch(ctx.url(app, pathname), {
        method: opts.method || "GET",
        headers: opts.headers,
        data: opts.data,
        failOnStatusCode: false,
        timeout: opts.timeout || 20000,
      });
      const status = response.status();
      const text = await response.text();
      let json = null;
      try { json = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
      return { status, text, json, headers: response.headers(), url: response.url() };
    },
    async apiJson(app, pathname, opts = {}) {
      const res = await ctx.apiRequest(app, pathname, opts);
      if (!opts.allowStatuses?.includes(res.status) && (res.status < 200 || res.status >= 300)) {
        throw new Error(`API ${pathname} returned ${res.status}: ${res.text.slice(0, 200)}`);
      }
      if (res.json === null && !opts.allowEmpty) throw new Error(`API ${pathname} did not return JSON: ${res.text.slice(0, 200)}`);
      return res;
    },
    async visibleText(selector) {
      return (await page.locator(selector).first().innerText()).trim();
    },
    async hasText(text, timeout = 5000) {
      await page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout });
    },
    allowStatusMatch(patterns) {
      allowedStatuses.push(...patterns);
    },
    notes: {},
    metrics: null,
    screenshots: artifacts,
    aiScreenshots,
    note(key, value) { ctx.notes[key] = value; },
  };

  let finalUrl = page.url();
  let status = "passed";
  let errorMessage = "";
  let errorStack = "";
  let triage = null;
  let failureScreenshot = null;
  try {
    await Promise.race([
      test.run(ctx),
      new Promise((_, reject) => setTimeout(() => reject(new Error(`test timeout after ${test.timeout || config.flags.timeout}ms`)), test.timeout || config.flags.timeout + 5000)),
    ]);
    // Automatic hygiene checks unless explicitly disabled.
    if (!test.skipErrorChecks) {
      if (pageErrors.length) throw new Error(`uncaught page error: ${pageErrors[0]}`);
      if (consoleErrors.length) throw new Error(`console error: ${consoleErrors[0].text}`);
      if (failedRequests.length) throw new Error(`failed request: ${failedRequests[0].method} ${failedRequests[0].url} (${failedRequests[0].error})`);
      if (serverErrors.length) throw new Error(`server error: ${serverErrors[0].status} ${serverErrors[0].url}`);
    }
    if (config.ai.strict && aiScreenshots.some((s) => s.verdict === "fail")) {
      const bad = aiScreenshots.find((s) => s.verdict === "fail");
      throw new Error(`AI visual review failed: ${bad.summary}`);
    }
    ctx.metrics = await layoutMetrics(page).catch(() => null);
    finalUrl = page.url();
  } catch (err) {
    finalUrl = page.url();
    status = "failed";
    errorMessage = err?.message || String(err);
    errorStack = err?.stack || "";
    failureScreenshot = path.join(testDir, "failure.png");
    await page.screenshot({ path: failureScreenshot, fullPage: true }).catch(() => {});
    if (fs.existsSync(failureScreenshot)) {
      artifacts.push(path.relative(config.artifactsDir, failureScreenshot).split(path.sep).join("/"));
      reporter.artifact(failureScreenshot);
    }
    if (config.ai.enabled) {
      triage = await aiTriageFailure(config, failureScreenshot, {
        error: errorMessage,
        url: page.url(),
        consoleErrors,
        failedRequests,
        serverErrors,
      });
    }
  }

  if (tracing) {
    const tracePath = path.join(testDir, "trace.zip");
    await context.tracing.stop({ path: tracePath }).catch(() => {});
    if (status === "failed" && fs.existsSync(tracePath)) {
      artifacts.push(path.relative(config.artifactsDir, tracePath).split(path.sep).join("/"));
      reporter.artifact(tracePath);
    } else if (fs.existsSync(tracePath)) {
      fs.rmSync(tracePath, { force: true });
    }
  }
  await context.close().catch(() => {});

  let ai = null;
  if (aiScreenshots.length) {
    const verdicts = aiScreenshots.map((s) => s.verdict);
    const verdict = verdicts.includes("fail") ? "fail" : verdicts.includes("warn") || verdicts.includes("error") ? "warn" : "pass";
    ai = {
      verdict,
      summary: aiScreenshots.map((s) => s.summary).filter(Boolean).join(" | "),
      screenshots: aiScreenshots,
    };
  }
  return {
    suite: suite.name,
    name: test.name,
    status,
    durationMs: Date.now() - started,
    error: errorMessage || undefined,
    stack: errorStack || undefined,
    url: finalUrl,
    navigation: navLog.slice(-10),
    notes: ctx.notes,
    consoleErrors,
    pageErrors,
    failedRequests,
    serverErrors,
    clientErrors,
    metrics: ctx.metrics,
    artifacts,
    ai,
    aiTriage: triage,
  };
}
