import { Page } from '@playwright/test';

/**
 * Navigate and wait until React hydration is done.
 * WebKit hydrates slower than Chromium: filling a controlled input before
 * hydration causes React to reset it to its server value on mount, which
 * silently breaks form flows. networkidle is the reliable gate here.
 */
export async function gotoHydrated(page: Page, path: string) {
  // domcontentloaded + bounded networkidle: some pages keep background
  // requests alive indefinitely, and an unbounded networkidle wait can eat
  // the whole test timeout. Auth submits are hydration-gated in-app
  // (disabled until mounted), so domcontentloaded is safe here.
  await page.goto(path, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => undefined);
}

/**
 * fill() + verify through hydration: filling before React hydrates can be
 * silently reset to the server value on mount. Retry across that window —
 * once hydration has happened the value sticks. (Auth submit buttons are
 * also disabled until mounted in-app, so a raced click waits instead of
 * submitting empty credentials.)
 */
export async function fillStable(locator: ReturnType<Page['getByLabel']>, value: string) {
  for (let attempt = 0; attempt < 4; attempt += 1) {
    await locator.fill(value);
    await locator.page().waitForTimeout(300);
    if ((await locator.inputValue()) === value) return;
  }
  await locator.fill(value);
}
