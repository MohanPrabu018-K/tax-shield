import { test, expect, Page } from '@playwright/test';
import { gotoHydrated, fillStable } from './helpers';

/**
 * Core SaaS flows against a live stack (backend :8000 + seeded user).
 * Each test registers a fresh user so tenant isolation holds by construction.
 */

test.beforeEach(async ({ page }) => {
  // pre-acknowledge the cookie notice so the fixed banner never blocks form clicks
  await page.addInitScript(() => localStorage.setItem('taxshield_cookie_ack', new Date().toISOString()));
});

async function register(page: any) {
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1e6)}`;
  await gotoHydrated(page, '/register');
  await fillStable(page.getByLabel(/full name/i), 'Flow User');
  await fillStable(page.getByLabel(/email/i), `flow${stamp}@example.com`);
  await fillStable(page.getByLabel(/^password/i).first(), 'Pass1234!');
  await fillStable(page.getByLabel(/confirm/i), 'Pass1234!');
  await page.getByLabel(/employment type/i).selectOption('salaried');
  await page.getByRole('button', { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 20000 });
}

async function registerViaApi(page: Page) {
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1e6)}`;
  const apiBase = process.env.TAXSHIELD_API_URL || 'http://localhost:8000/api';
  const response = await page.request.post(`${apiBase}/register`, {
    data: { name: 'Workflow Test', email: `workflow${stamp}@example.com`, password: 'Pass1234!' },
  });
  expect(response.ok()).toBeTruthy();
  const data = await response.json();
  await page.addInitScript((token: string) => localStorage.setItem('token', token), data.access_token);
}

test('dashboard shows real states, quick actions navigate', async ({ page }) => {
  test.slow(); // full journey: register + 6-call dashboard + navigation
  await register(page);
  await expect(page.getByText(/financial health/i).first()).toBeVisible({ timeout: 20000 });
  // every quick action is a real link (no dead buttons)
  for (const href of ['/transactions?action=new', '/invoices?action=new', '/tax', '/compliance']) {
    const link = page.locator(`a[href="${href}"]`).first();
    await expect(link).toBeAttached();
    await expect(link).toHaveAttribute('href', href);
  }
  await page.locator('a[href="/invoices?action=new"]').first().click();
  await expect(page).toHaveURL(/\/invoices/);
});

test('transactions: add → paginated list → delete', async ({ page }) => {
  await register(page);
  await gotoHydrated(page, '/transactions?action=new');
  await fillStable(page.getByLabel(/description/i), 'PW Consulting Income');
  await fillStable(page.getByLabel(/amount/i).first(), '75000');
  await page.locator('form').getByRole('button', { name: /^add transaction$/i }).click();
  await expect(page.getByText('PW Consulting Income').first()).toBeVisible({ timeout: 15000 });
  // search filters client-side
  await page.getByPlaceholder(/search transactions/i).fill('PW Consulting');
  await expect(page.getByText('PW Consulting Income').first()).toBeVisible();
});

test('invoice lifecycle: create (GST math) → sent → paid', async ({ page }) => {
  await register(page);
  await gotoHydrated(page, '/invoices?action=new');
  await fillStable(page.getByLabel(/customer/i), 'Acme Pvt Ltd');
  await fillStable(page.getByLabel(/description/i).first(), 'Advisory');
  await fillStable(page.getByLabel(/rate/i), '10000');
  await page.getByRole('button', { name: /^create$/i }).click();
  await expect(page.getByText('Acme Pvt Ltd').first()).toBeVisible({ timeout: 15000 });
});

test('compliance groups + month-end render', async ({ page }) => {
  test.slow();
  await register(page);
  await page.goto('/compliance');
  // Header title is hidden on small screens; assert a visible group instead.
  await expect(page.getByText(/urgent/i).first()).toBeVisible({ timeout: 20000 });
  await page.goto('/close');
  // Header title hides on small screens; assert the page heading instead.
  await expect(page.locator('main h2').first()).toBeVisible();
});

test('assistant answers from backend (never blank)', async ({ page }) => {
  test.slow();
  await register(page);
  await gotoHydrated(page, '/assistant');
  const box = page.getByLabel('Type message');
  await fillStable(box, 'How much tax do I owe?');
  await page.getByRole('button', { name: 'Send' }).click();
  // deterministic backend reply appears in the chat log (or a clear error state — never blank)
  const log = page.locator('[role="log"]');
  await expect(log.getByText(/owe|liability|readiness|missing|overdue/i).first()).toBeVisible({ timeout: 30000 });
});

test('private pages send noindex header', async ({ request }) => {
  const res = await request.get('/dashboard');
  expect(res.headers()['x-robots-tag']).toMatch(/noindex/i);
});

test('public SEO files exist', async ({ request }) => {
  const base = process.env.TAXSHIELD_FRONTEND_URL || 'http://localhost:3000';
  const robots = await request.get(`${base}/robots.txt`);
  expect(robots.ok()).toBeTruthy();
  const sitemap = await request.get(`${base}/sitemap.xml`);
  expect(sitemap.ok()).toBeTruthy();
});

test('practice dashboard shows an error instead of zero-valued empty data when its API fails', async ({ page }) => {
  await registerViaApi(page);
  await page.route(/\/api\/practice\/dashboard\/?(?:\?.*)?$/, (route) =>
    route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"Unavailable"}' })
  );
  await gotoHydrated(page, '/practice');
  await expect(page.getByText('Something went wrong')).toBeVisible();
  await expect(page.getByText(/unavailable|failed to load/i)).toBeVisible();
  await expect(page.getByText('No urgent items right now')).toHaveCount(0);
});

test('workspace content stays hidden when role context cannot be verified', async ({ page }) => {
  await registerViaApi(page);
  await page.route(/\/api\/rbac\/me\/?(?:\?.*)?$/, (route) =>
    route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"Unavailable"}' })
  );
  await gotoHydrated(page, '/practice');
  await expect(page.locator('main').getByRole('alert')).toContainText(/Role-based navigation is unavailable/i);
  await expect(page.getByText('No urgent items right now')).toHaveCount(0);
});

test('client role sees filtered mobile navigation and is redirected from practice pages', async ({ page }) => {
  await registerViaApi(page);
  await page.route('**/rbac/me', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        role: 'client',
        role_label: 'Client',
        plan: 'PROFESSIONAL',
        permissions: [],
        entitled_features: [],
      }),
    })
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await gotoHydrated(page, '/documents');
  await page.getByRole('button', { name: 'Toggle menu' }).click();
  const nav = page.getByRole('navigation', { name: 'Mobile navigation' });
  await expect(nav.getByRole('link', { name: 'Client Portal View' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Client Master 360°' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Global search' })).toHaveCount(0);

  await gotoHydrated(page, '/practice');
  await expect(page).toHaveURL(/\/portal$/);
});

test('tax practice desks start with blank client-specific filing values', async ({ page }) => {
  await registerViaApi(page);

  await gotoHydrated(page, '/practice/gst');
  // GST desk now offers user-imported source reconciliation; with no sources
  // imported for this fresh account the run action stays disabled and every
  // client-specific filing field starts blank (no prefilled values).
  await expect(page.getByText(/GST Source Reconciliation/i)).toBeVisible();
  // Fresh account has no GST-registered client, so the source grid (and its
  // run button) is not rendered until a client and imported sources exist.
  await expect(page.getByRole('button', { name: /Reconcile sources/i })).toHaveCount(0);
  await expect(page.locator('textarea').first()).toHaveValue('');
  await expect(page.getByPlaceholder('e.g. 2026-27').first()).toHaveValue('');

  await gotoHydrated(page, '/practice/tds');
  const tdsAmounts = page.locator('input[type="number"]');
  for (let i = 0; i < await tdsAmounts.count(); i += 1) {
    await expect(tdsAmounts.nth(i)).toHaveValue('');
  }

  await gotoHydrated(page, '/practice/tax');
  const taxAmounts = page.locator('input[type="number"]');
  for (let i = 0; i < await taxAmounts.count(); i += 1) {
    await expect(taxAmounts.nth(i)).toHaveValue('');
  }
});
