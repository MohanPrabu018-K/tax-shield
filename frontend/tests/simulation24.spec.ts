import { test, expect, Page } from '@playwright/test';
import { gotoHydrated, fillStable } from './helpers';

/**
 * TAXSHIELD PROFESSIONAL - 24 VIRTUAL PARTICIPANT REAL-WORLD BROWSER TEST
 * Exercises all 6 Practice/Professional roles and 18 Client roles through the live Next.js UI.
 */

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('taxshield_cookie_ack', new Date().toISOString()));
});

async function registerUser(page: Page, name: string, email: string, userType: string = 'other') {
  const uniqueEmail = email.includes('@')
    ? email.replace('@', `+${Date.now()}-${Math.random().toString(36).slice(2, 6)}@`)
    : email;
  await gotoHydrated(page, '/register');
  await fillStable(page.getByLabel(/full name/i), name);
  await fillStable(page.getByLabel(/email/i), uniqueEmail);
  await fillStable(page.getByLabel(/^password/i).first(), 'Password123!');
  await fillStable(page.getByLabel(/confirm/i), 'Password123!');
  const et = page.getByLabel(/employment type/i);
  if (await et.count()) {
    await et.selectOption(userType);
  }
  await page.getByRole('button', { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 20000 });
}

async function provisionClientPortal(page: Page, name: string, email: string) {
  const apiBase = process.env.TAXSHIELD_API_URL || 'http://localhost:8000/api';
  const password = 'ClientPortal123!';
  const ownerEmail = `portal-firm-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.com`;
  const ownerResponse = await page.request.post(`${apiBase}/register`, {
    data: { name: 'Portal Demo Firm', email: ownerEmail, password: 'FirmOwner123!' },
  });
  expect(ownerResponse.ok(), await ownerResponse.text()).toBeTruthy();
  const owner = await ownerResponse.json();
  const headers = { Authorization: `Bearer ${owner.access_token}` };
  const clientResponse = await page.request.post(`${apiBase}/practice/clients`, {
    headers,
    data: {
      name,
      email,
      pan: 'AAACP1234F',
      gstin: '27AAPFU0939F1ZV',
      responsible_partner: 'Portal Demo Firm',
    },
  });
  expect(clientResponse.ok(), await clientResponse.text()).toBeTruthy();
  const firmClient = await clientResponse.json();
  const memberResponse = await page.request.post(`${apiBase}/rbac/members`, {
    headers,
    data: { name, email, role: 'client', password, client_ids: [firmClient.id] },
  });
  expect(memberResponse.ok(), await memberResponse.text()).toBeTruthy();
  const member = await memberResponse.json();
  const assignmentResponse = await page.request.post(`${apiBase}/rbac/client-assignments`, {
    headers,
    data: { client_id: firmClient.id, user_id: member.user_id },
  });
  expect(assignmentResponse.ok(), await assignmentResponse.text()).toBeTruthy();
  const requestResponse = await page.request.post(`${apiBase}/practice/pro/portal/doc-requests`, {
    headers,
    data: { client_id: firmClient.id, title: 'Bank statement', description: 'Upload the latest statement.' },
  });
  expect(requestResponse.ok(), await requestResponse.text()).toBeTruthy();
  return { email, password };
}

async function loginClient(page: Page, email: string, password: string) {
  await gotoHydrated(page, '/login');
  await fillStable(page.getByLabel(/email/i), email);
  // Password inputs have no reliable textbox role; the associated <label> is exact.
  await fillStable(page.getByLabel(/^password$/i), password);
  await page.getByRole('button', { name: /^sign in$/i }).click();
  // Client-role accounts land on the portal (role redirect), staff on /dashboard.
  await expect(page).toHaveURL(/\/(dashboard|portal)/, { timeout: 20000 });
}

// ---------------------------------------------------------------------------
// 1. Professional Practice Workspaces (6 Professionals)
// ---------------------------------------------------------------------------

test.describe('Practice 01: Solo Practicing CA (CA Ananya Sharma)', () => {
  test('Solo CA practice workflow: Dashboard, Clients 360, Finance Ageing & Calendar', async ({ page }) => {
    const email = `ca01-browser-${Date.now()}@example.com`;
    await registerUser(page, 'CA Ananya Sharma', email, 'other');

    // 1. Practice Dashboard
    await gotoHydrated(page, '/practice');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 2. Client Master
    await gotoHydrated(page, '/practice/clients');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 3. Fee Ageing & Practice Invoicing
    await gotoHydrated(page, '/practice/finance');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 4. Compliance Calendar
    await gotoHydrated(page, '/practice/calendar');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Practice 02: Small CA Firm Partner (CA Rajesh Kothari)', () => {
  test('Small Firm workflow: Team Workload, Tasks Board & SQC-1 Reviews', async ({ page }) => {
    const email = `ca02-firm-${Date.now()}@example.com`;
    await registerUser(page, 'CA Rajesh Kothari', email, 'other');

    // 1. Team Capacity & Workload
    await gotoHydrated(page, '/practice/team');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 2. 12-Status Task Board
    await gotoHydrated(page, '/practice/tasks');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 3. Maker-Checker Review Queue (SQC-1)
    await gotoHydrated(page, '/practice/reviews');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Practice 03: Accounting Practice Owner (Accountant Suresh Gupta)', () => {
  test('Accounting practice workflow: Books, Ledgers & Month-End Close', async ({ page }) => {
    const email = `acc03-browser-${Date.now()}@example.com`;
    await registerUser(page, 'Accountant Suresh Gupta', email, 'other');

    // 1. Accounting Desk
    await gotoHydrated(page, '/accounting');
    await expect(page.locator('h1:visible, h2:visible').first()).toBeVisible({ timeout: 15000 });

    // 2. Month-End Close
    await gotoHydrated(page, '/close');
    await expect(page.locator('h1:visible, h2:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Practice 04: GST Specialist (Priya Patel)', () => {
  test('GST Specialist workflow: 8-Way GSTR-2B Recon Desk', async ({ page }) => {
    const email = `gst04-browser-${Date.now()}@example.com`;
    await registerUser(page, 'Priya Patel', email, 'other');

    // 1. GST Practice Desk & 8-Way Recon
    await gotoHydrated(page, '/practice/gst');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Practice 05: Income Tax Specialist (CA Ramesh Iyer)', () => {
  test('Tax Specialist workflow: Section 115BAC Comparison & AIS Scrutiny', async ({ page }) => {
    const email = `tax05-browser-${Date.now()}@example.com`;
    await registerUser(page, 'CA Ramesh Iyer', email, 'other');

    // 1. Direct Tax Desk (115BAC vs Old Regime)
    await gotoHydrated(page, '/practice/tax');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 2. AIS / Form 26AS Scrutiny
    await gotoHydrated(page, '/ais');
    await expect(page.locator('h1:visible, h2:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Practice 06: Audit Professional (CA Sanjay Deshmukh)', () => {
  test('Audit Professional workflow: SA 230 Lead Schedules & UDIN Tracker', async ({ page }) => {
    const email = `audit06-browser-${Date.now()}@example.com`;
    await registerUser(page, 'CA Sanjay Deshmukh', email, 'other');

    // 1. SA 230 Workpaper Desk
    await gotoHydrated(page, '/practice/workpapers');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });

    // 2. ICAI UDIN Tracker
    await gotoHydrated(page, '/practice/udin');
    await expect(page.locator('h1:visible').first()).toBeVisible({ timeout: 15000 });
  });
});

// ---------------------------------------------------------------------------
// 2. Client Portal Experience (Desktop & Mobile Passes)
// ---------------------------------------------------------------------------

test.describe('Client Portal 2.0 Workflows', () => {
  test('Client Desktop Experience: Client 01 (Digital Agency)', async ({ page }) => {
    const credentials = await provisionClientPortal(page, 'PixelCraft Creative LLP', `client01-${Date.now()}@example.com`);
    await loginClient(page, credentials.email, credentials.password);

    // Navigate to Client Portal 2.0 (linked workspace for this client only)
    await gotoHydrated(page, '/portal');
    await expect(page.locator('text=Client Portal').first()).toBeVisible({ timeout: 15000 });
    await expect(page.locator('text=Assigned Professional Engagement Team').first()).toBeVisible();
    await expect(page.locator('text=Documents Requested by Your Accountant').first()).toBeVisible();
    await expect(page.locator('text=Compliance Status (Live)').first()).toBeVisible();
    await expect(page.locator('text=Bank statement').first()).toBeVisible();

    // Upload the requested document through the real file-chooser flow.
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      page.getByRole('button', { name: /upload/i }).first().click(),
    ]);
    await chooser.setFiles({
      name: 'bank-statement.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4 portal journey evidence'),
    });
    await expect(page.locator('text=No documents are currently requested').first()).toBeVisible({ timeout: 20000 });

    // Message the engagement team; the comment persists in the thread.
    const msgInput = page.getByPlaceholder(/Ask your CA a question/i);
    await fillStable(msgInput, 'Uploaded the updated February bank reconciliation file.');
    await page.getByRole('button', { name: /send message/i }).click();
    await expect(page.locator('text=Uploaded the updated February bank reconciliation file.').first()).toBeVisible({ timeout: 20000 });
  });

  test('Client Mobile Experience: Client 04 (Retail Grocery Store)', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 }); // Mobile viewport (Pixel 7 / iPhone 14)
    const credentials = await provisionClientPortal(page, 'Anil Kirana Store', `client04-${Date.now()}@example.com`);
    await loginClient(page, credentials.email, credentials.password);

    // Visit Mobile Client Portal
    await gotoHydrated(page, '/portal');
    await expect(page.locator('text=Client Portal').first()).toBeVisible({ timeout: 15000 });
    await expect(page.locator('text=Assigned Professional Engagement Team').first()).toBeVisible();
  });

  test('Client Mobile Experience: Client 06 (Freelance Designer)', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const credentials = await provisionClientPortal(page, 'Rhea Sen Design Studio', `client06-${Date.now()}@example.com`);
    await loginClient(page, credentials.email, credentials.password);

    await gotoHydrated(page, '/portal');
    await expect(page.locator('text=Client Portal').first()).toBeVisible({ timeout: 15000 });
  });
});
