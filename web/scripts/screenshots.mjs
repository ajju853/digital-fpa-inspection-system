// Headless screenshots for milestone comparison (login + dashboard + review queue).
// Prereqs: backend running, `npm run preview` or dev server at WEB_BASE, playwright-core + chromium.
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync } from 'fs';
import { join } from 'path';

const WEB = process.env.WEB_BASE || 'http://localhost:5173';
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

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await page.screenshot({ path: 'screenshots/login.png' });
console.log('saved screenshots/login.png');

await page.fill('#username', 'qm01');
await page.fill('#password', 'ChangeMe@123');
await page.click('button[type=submit]');
await page.waitForURL('**/dashboard', { timeout: 15000 });
await page.waitForTimeout(1800);
await page.screenshot({ path: 'screenshots/dashboard.png' });
console.log('saved screenshots/dashboard.png');

await page.click('a[href="/reviews"]'); await page.waitForLoadState('networkidle');
await page.waitForTimeout(900);
await page.screenshot({ path: 'screenshots/review-queue.png' });
console.log('saved screenshots/review-queue.png');

await page.click('a[href="/machines"]'); await page.waitForLoadState('networkidle');
await page.waitForTimeout(900);
await page.screenshot({ path: 'screenshots/machines.png' });
console.log('saved screenshots/machines.png');

console.log('console errors:', errors.length ? errors : 'none');
await browser.close();
