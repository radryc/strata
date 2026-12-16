async function visible(locator) {
  try {
    return (await locator.count()) > 0 && (await locator.first().isVisible());
  } catch {
    return false;
  }
}

async function clickFirst(page, selectors) {
  for (const selector of selectors) {
    const locator = page.locator(selector).first();
    if (await visible(locator)) {
      await locator.click({ timeout: 5000 }).catch(() => {});
      return true;
    }
  }
  return false;
}

async function fillFirst(page, selectors, value) {
  for (const selector of selectors) {
    const locator = page.locator(selector).first();
    if (await visible(locator)) {
      await locator.fill(value);
      return true;
    }
  }
  return false;
}

/**
 * Complete an Authentik OIDC browser flow. Handles username, password, and
 * implicit-consent pages, and also works when the Authentik session already
 * exists (SSO) and silently redirects back to the app.
 */
export async function completeLogin(page, appUrl, config, timeoutMs = 30000) {
  const appHost = new URL(appUrl).host;
  const deadline = Date.now() + timeoutMs;
  let sawLoginForm = false;
  while (Date.now() < deadline) {
    const current = new URL(page.url());
    if (current.host === appHost && !current.pathname.startsWith("/auth/")) {
      await page.waitForLoadState("domcontentloaded").catch(() => {});
      return { loggedIn: true, sawLoginForm, url: page.url() };
    }
    const onAuthentik = current.hostname.startsWith("authentik.");
    if (onAuthentik || current.pathname.startsWith("/auth/")) {
      const filledUser = await fillFirst(
        page,
        [
          'input[name="uidField"]',
          'input[name="username"]',
          'input[type="email"]',
          'input[autocomplete="username"]',
          'input[placeholder*="Username"]',
          'input[placeholder*="username"]',
          'input[placeholder*="Email"]',
        ],
        config.auth.user,
      );
      if (filledUser) {
        sawLoginForm = true;
        await clickFirst(page, [
          'button[type="submit"]',
          'input[type="submit"]',
          'button:has-text("Log in")',
          'button:has-text("Continue")',
          'button:has-text("Sign in")',
        ]);
        await page.waitForTimeout(500);
        continue;
      }
      const filledPass = await fillFirst(
        page,
        ['input[name="password"]', 'input[type="password"]', 'input[autocomplete="current-password"]'],
        config.auth.password,
      );
      if (filledPass) {
        sawLoginForm = true;
        await clickFirst(page, [
          'button[type="submit"]',
          'input[type="submit"]',
          'button:has-text("Log in")',
          'button:has-text("Continue")',
          'button:has-text("Sign in")',
        ]);
        await page.waitForTimeout(700);
        continue;
      }
      // Consent / authorization page or transient redirect.
      const clicked = await clickFirst(page, [
        'button:has-text("Continue")',
        'button:has-text("Authorize")',
        'button:has-text("Allow")',
        'button[type="submit"]',
      ]);
      if (!clicked) await page.waitForTimeout(350);
      continue;
    }
    await page.waitForTimeout(250);
  }
  throw new Error(`login flow did not return to ${appHost}; stuck at ${page.url()}`);
}

export async function loginApp(page, config, app) {
  const base = config.urls[app];
  if (!base) throw new Error(`unknown app ${app}`);
  await page.goto(`${base}/`, { waitUntil: "domcontentloaded", timeout: 30000 });
  return completeLogin(page, base, config);
}

/**
 * Log in once per app in a temporary context and return Playwright
 * storageState (cookies/localStorage) for reuse by authenticated suites.
 */
export async function establishSession(browser, config) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();
  const failures = [];
  for (const app of config.authApps) {
    try {
      const loginTimer = Date.now();
      const result = await loginApp(page, config, app);
      console.log(`  ✓ auth login ${app} (${Date.now() - loginTimer}ms, form=${result.sawLoginForm})`);
    } catch (err) {
      failures.push({ app, error: err.message });
      console.log(`  ✗ auth login ${app}: ${err.message}`);
    }
  }
  const storageState = await context.storageState();
  await context.close();
  return { storageState, failures };
}
