// Headless screenshots of the current web portal against the real backend.
// Prereqs: backend running with DEMO seed, web served at WEB_BASE (proxying
// /api to the backend), playwright-core + chromium.
// Captures: login, dashboard, review queue, inspections, inspection detail,
// machines, reports, users (admin). Tokens are in-memory only, so navigation
// is via in-app links (a full reload would sign out).
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const WEB = process.env.WEB_BASE || 'http://localhost:5173';
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', 'screenshots');
mkdirSync(OUT, { recursive: true });
function findChrome() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse()) {
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  }
  throw new Error('No cached chromium found; set CHROME_PATH');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1.5 });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push(String(e)));
const shot = async (name, wait = 1200) => {
  await page.waitForLoadState('networkidle').catch(() => {});
  // Wait out skeleton/loading states so shots show real data.
  await page.waitForFunction(
    () => !/Loading live quality data|Loading…|Loading\.\.\./.test(document.body.innerText),
    { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(wait);
  await page.screenshot({ path: join(OUT, name) });
  console.log('saved', name, page.url());
};
const nav = async (href) => { await page.click(`a[href="${href}"]`, { timeout: 10000 }); };

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await shot('login.png', 600);

// Demo admin; on a fresh seed the first login forces a password change
// (rotated to DemoFpa@2026x on the demo backend), so try both.
let loggedIn = false;
for (const pw of [process.env.FPA_PASSWORD || 'ChangeMe@123', 'DemoFpa@2026x']) {
  await page.fill('#username', process.env.FPA_USER || 'qm01');
  await page.fill('#password', pw);
  await page.click('button[type=submit]');
  loggedIn = await page.waitForURL('**/dashboard', { timeout: 12000 }).then(() => true).catch(() => false);
  if (loggedIn) break;
  if (!page.url().includes('/login')) break;
}
if (!loggedIn) throw new Error('Web login did not reach dashboard: ' + page.url());
await shot('dashboard.png', 3000);

await nav('/reviews'); await shot('review-queue.png');
await nav('/inspections'); await shot('inspections.png');
// First inspection detail via its View button
await page.locator('button[aria-label^="View inspection"]').nth(3).click({ timeout: 10000 });
await page.waitForURL('**/inspections/*', { timeout: 10000 });
await shot('inspection-detail.png', 1600);
await nav('/machines'); await shot('machines.png');
await nav('/reports'); await shot('reports.png');
await nav('/users'); await shot('users.png');

console.log('console errors:', errors.length ? errors.slice(0, 8) : 'none');
await browser.close();
