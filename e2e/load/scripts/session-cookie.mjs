#!/usr/bin/env node
/**
 * Establish one reusable OIDC cookie header per requested app for load tests.
 * Output is JSON on stdout; never logs token/cookie values.
 */
import { chromium } from "../../ui/node_modules/playwright/index.mjs";
import { loadConfig } from "../../ui/lib/config.mjs";
import { establishSession, cookieHeaderForUrl } from "../../ui/lib/auth.mjs";

const idx = process.argv.indexOf("--apps");
const apps = (idx >= 0 ? process.argv[idx + 1] : "guardian,kestrel").split(",").map((s) => s.trim()).filter(Boolean);
const config = loadConfig([]);
// Keep stdout strictly machine-readable JSON for run-load.sh; auth login
// progress logs go to stderr.
const stdoutWrite = process.stdout.write.bind(process.stdout);
console.log = (...args) => console.error(...args);
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.STRATA_E2E_CHROMIUM_PATH || undefined,
});
try {
  const session = await establishSession(browser, { ...config, authApps: apps });
  const out = {};
  for (const app of apps) out[app] = cookieHeaderForUrl(session.storageState, config.urls[app]);
  stdoutWrite(`${JSON.stringify(out)}\n`);
} finally {
  await browser.close().catch(() => {});
}
