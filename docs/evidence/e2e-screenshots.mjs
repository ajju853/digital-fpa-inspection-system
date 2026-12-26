// E2E journey screenshots on seeded DEMO data (5,000 inspections).
// Prereqs: backend :8011 (seeded demo DB), web preview :4181 proxied to it,
// mobile dist served :8192 (API calls rewritten to :8011 below).
// Usage: node docs/evidence/e2e-screenshots.mjs   (run from repo root)
import { chromium } from '../../web/node_modules/playwright-core/index.mjs';
import { homedir } from 'os';
import { existsSync, readdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4191';
const MOBILE = process.env.MOBILE_BASE || 'http://127.0.0.1:8192';
const API = process.env.FPA_API_ORIGIN || 'http://127.0.0.1:8011';

function findChrome() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  throw new Error('No cached chromium found; set CHROME_PATH');
}

const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const errors = [];

// ---------- Web portal (QM) ----------
{
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1.5 });
  page.on('pageerror', e => errors.push('web: ' + e));
  const shot = async (name) => {
    await page.waitForTimeout(1600);
    await page.screenshot({ path: join(ROOT, 'web/screenshots', name), timeout: 60000 });
    console.log('saved web/screenshots/' + name);
  };
  await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
  await shot('e2e-01-login.png');
  await page.fill('#username', 'qm01');
  await page.fill('#password', 'ChangeMe@123');
  await page.click('button[type=submit]');
  await page.waitForURL('**/dashboard', { timeout: 90000 });
  await shot('e2e-02-dashboard.png');
  for (const [href, name] of [['/reviews', 'e2e-03-review-queue.png'],
                              ['/machines', 'e2e-04-machines.png'],
                              ['/inspections', 'e2e-05-inspections.png'],
                              ['/reports', 'e2e-06-reports.png'],
                              ['/audit', 'e2e-07-audit.png']]) {
    // In-app navigation (full reload drops the in-memory session token).
    await page.click(`a[href="${href}"]`).catch(async () => {
      await page.goto(WEB + href, { waitUntil: 'networkidle' }).catch(() => {});
    });
    await page.waitForTimeout(1200);
    await shot(name);
  }
  await page.close();
}

// ---------- Mobile app (Inspector, Expo web export 390x844) ----------
{
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  page.on('pageerror', e => errors.push('mobile: ' + e));
  // dist was exported against :8001; rewrite API calls to the seeded :8011.
  await page.route(/localhost:(8000|8001)/, async (route) => {
    const url = route.request().url().replace(/localhost:(8000|8001)/, '127.0.0.1:8011');
    await route.continue({ url });
  });
  const shot = async (name) => {
    await page.waitForTimeout(1400);
    await page.screenshot({ path: join(ROOT, 'mobile/screenshots', name), timeout: 60000 });
    console.log('saved mobile/screenshots/' + name);
  };
  await page.goto(`${MOBILE}/login`, { waitUntil: 'networkidle' });
  await shot('e2e-01-login.png');
  await page.getByPlaceholder(/inspector01/).fill('inspector01');
  await page.getByPlaceholder(/••••/).fill('ChangeMe@123');
  await page.getByText('Sign in', { exact: true }).filter({ visible: true }).first().click();
  // Wait for home after login (no full reload: session is in-memory on web).
  await page.getByText(/Browse areas|Start inspection|Good/i).first()
    .waitFor({ timeout: 20000 }).catch(() => {});
  await shot('e2e-02-home.png');
  const tap = async (text) => {
    await page.getByText(text, { exact: false }).filter({ visible: true }).first()
      .click({ timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(1200);
  };
  await tap('Browse areas');
  await shot('e2e-03-areas.png');
  await page.goBack().catch(() => {});
  await page.waitForTimeout(1000);
  await tap('History');
  await shot('e2e-04-history.png');
  await tap('Alerts');
  await shot('e2e-05-notifications.png');
  await tap('Pending');
  await shot('e2e-06-pending.png');
  await tap('Profile');
  await shot('e2e-07-profile.png');
  await page.close();
}

console.log('page errors:', errors.length ? errors : 'none');
await browser.close();
