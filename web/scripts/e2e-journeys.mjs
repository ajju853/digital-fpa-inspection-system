// Web E2E journeys (area 9/10): every portal page against the real backend.
// Prereqs: backend running with DEMO seed (SEED_DEMO_USERS=1), web dev/preview
// server proxying /api to it, playwright-core + cached chromium.
// Usage: WEB_BASE=http://localhost:5173 node scripts/e2e-journeys.mjs [outDir]
// Main journey user is qm01 (Quality Manager: every page incl. review queue;
// Administrator deliberately has no inspections:review). A second pass checks
// inspector01 nav restriction + route guards. Demo passwords: ChangeMe@123,
// rotated to DemoFpa@2026x by the forced-change flow on a fresh seed.
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const WEB = process.env.WEB_BASE || 'http://localhost:5173';
const OUT = process.argv[2]
  || join(dirname(fileURLToPath(import.meta.url)), '..', 'screenshots', 'e2e-journeys');
mkdirSync(OUT, { recursive: true });

function findChrome() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter((d) => d.startsWith('chromium-')).sort().reverse()) {
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  }
  throw new Error('No cached chromium found; set CHROME_PATH');
}

let step = 0; let failures = 0;
const ok = (name, cond, extra = '') => {
  step += 1;
  if (!cond) failures += 1;
  console.log(`${cond ? 'PASS' : 'FAIL'} ${step}. ${name} ${extra}`);
};

const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
let pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e).slice(0, 200)));
page.on('console', (m) => { if (m.type() === 'error') pageErrors.push(m.text().slice(0, 200)); });

const settle = async () => {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForFunction(
    () => !/Loading…|Loading\.\.\.|Loading live/.test(document.body.innerText),
    { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(600);
};
const spaNav = async (path) => {
  const link = page.locator(`a[href="${path}"]`).first();
  if (await link.count()) { await link.click({ timeout: 8000 }).catch(() => {}); }
  if (!page.url().endsWith(path)) {
    await page.evaluate((p) => {
      history.pushState({}, '', p);
      dispatchEvent(new PopStateEvent('popstate'));
    }, path);
  }
  await page.waitForTimeout(400);
  await settle();
};
const shot = async (name) => { await page.screenshot({ path: join(OUT, name) }); console.log('  saved', name); };

async function login(username) {
  for (const pw of ['ChangeMe@123', 'DemoFpa@2026x']) {
    await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
    await page.fill('#username', username);
    await page.fill('#password', pw);
    await page.click('button[type=submit]');
    await page.waitForTimeout(1500);
    if (await page.locator('#new-password').count()) {
      // Forced change on fresh seed: rotate, then sign in afresh.
      await page.fill('#new-password', 'DemoFpa@2026x');
      await page.fill('#confirm-password', 'DemoFpa@2026x');
      await page.click('button[type=submit]');
      await page.waitForTimeout(1500);
      continue;
    }
    if (!page.url().includes('/login')) return true;
  }
  return !page.url().includes('/login');
}

// --- Login journey: wrong password is rejected in-place -------------------
await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await shot('01-login.png');
await page.fill('#username', 'qm01');
await page.fill('#password', 'WrongPass@999');
await page.click('button[type=submit]');
await page.waitForTimeout(1500);
const loginErr = await page.locator('.login-error').textContent().catch(() => '');
ok('login: wrong password shows error, stays on /login',
  page.url().includes('/login') && !!loginErr?.trim(), JSON.stringify(loginErr?.trim()));
ok('login: qm01 signs in (forced-change handled)', await login('qm01'), page.url());
await settle();

// --- Every page: renders, no error state, no page errors, no h-overflow ---
const PAGES = [
  ['02-dashboard', '/dashboard'], ['03-register', '/inspections'],
  ['05-review-queue', '/reviews'], ['06-machines', '/machines'],
  ['07-parts', '/parts'], ['08-bulk-import', '/bulk-import'],
  ['09-qr-labels', '/qr-labels'], ['10-gauges', '/gauges'],
  ['11-golden-samples', '/golden-samples'], ['12-quality-intelligence', '/intelligence'],
  ['13-reports', '/reports'], ['14-users', '/users'], ['15-audit', '/audit'],
  ['16-settings', '/settings'], ['17-templates', '/templates'],
  ['18-grades', '/grades'], ['19-notifications', '/notifications'],
];
for (const [name, path] of PAGES) {
  pageErrors = [];
  await spaNav(path);
  const body = await page.locator('main').innerText().catch(() => '');
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1);
  const errState = /Couldn’t load|Couldn't load|No access to this section/.test(body);
  ok(`${path} renders real content`, body.trim().length > 80 && !errState,
    `chars=${body.trim().length}${errState ? ' ERROR-STATE' : ''}`);
  ok(`${path} no page errors / no horizontal overflow`,
    pageErrors.length === 0 && !overflow,
    `${overflow ? 'OVERFLOW ' : ''}${pageErrors.slice(0, 2).join(' | ')}`);
  await shot(`${name}.png`);
  if (path === '/inspections') {
    // Detail journey: open first inspection from the register.
    pageErrors = [];
    const view = page.locator('button[aria-label^="View inspection"]').first();
    const row = page.locator('tbody tr').first();
    if (await view.count()) await view.click();
    else if (await row.count()) await row.click();
    await page.waitForTimeout(400); await settle();
    const detailBody = await page.locator('main').innerText().catch(() => '');
    ok('inspection detail opens from register',
      /\/inspections\/.+/.test(page.url()) && detailBody.trim().length > 80
        && !/Couldn’t load|Couldn't load/.test(detailBody), page.url());
    await shot('04-inspection-detail.png');
  }
}

// --- Shop-floor TV (outside shell) ----------------------------------------
pageErrors = [];
await spaNav('/tv?rotate=0');
const tvBody = await page.locator('body').innerText();
ok('/tv renders machine board', /MOULDING|Moulding|ASSEMBLY|FIREWALL/i.test(tvBody)
  && !/Couldn’t load|Couldn't load/.test(tvBody), `chars=${tvBody.trim().length}`);
ok('/tv no page errors', pageErrors.length === 0, pageErrors.slice(0, 2).join(' | '));
await shot('20-shop-floor-tv.png');

// --- Inspector restriction journey -----------------------------------------
await spaNav('/notifications');
await page.click('button[aria-label="Sign out"]');
await page.waitForTimeout(800);
ok('inspector01 signs in', await login('inspector01'), page.url());
await settle();
const nav = (await page.locator('.nav-item').allTextContents()).map((s) => s.trim());
ok('inspector nav has no dashboard/users/audit/settings/machines',
  !nav.some((n) => /Dashboard|Users|Audit|Settings|Machines|Parts|Reports/.test(n)),
  nav.join(' | '));
await shot('21-inspector-home.png');
for (const path of ['/dashboard', '/users', '/audit', '/settings']) {
  await spaNav(path);
  const body = await page.locator('main').innerText().catch(() => '');
  ok(`inspector direct ${path} is guard-blocked`,
    body.includes('No access to this section'));
}

console.log(failures ? `E2E JOURNEYS: ${failures} FAILURE(S) of ${step}` : `E2E JOURNEYS: ALL ${step} PASS`);
await browser.close();
process.exitCode = failures ? 1 : 0;
