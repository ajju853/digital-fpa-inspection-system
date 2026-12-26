// Verify forced change-password flow in the web portal.
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync } from 'fs';
import { join } from 'path';
const WEB = process.env.WEB_BASE || 'http://localhost:5200';
const OUT = process.argv[2] || '/tmp/fpa-webaudit/shots-fixed';
function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse()) {
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  }
  throw new Error('no chromium');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1316, height: 1000 } });
await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await page.fill('#username', 'audituser');
await page.fill('#password', 'TempPass@123');
await page.click('button[type=submit]');
await page.waitForTimeout(2000);
console.log('after login:', page.url(), await page.locator('h2').first().innerText());
await page.screenshot({ path: join(OUT, 'change-password-1316.png') });
await page.fill('#new-password', 'NewPass@456');
await page.fill('#confirm-password', 'NewPass@456');
await page.click('button[type=submit]');
await page.waitForTimeout(2000);
console.log('after change:', page.url(), await page.locator('h2').first().innerText());
await page.screenshot({ path: join(OUT, 'after-change-login-1316.png') });
await page.fill('#username', 'audituser');
await page.fill('#password', 'NewPass@456');
await page.click('button[type=submit]');
await page.waitForTimeout(2500);
console.log('after relogin:', page.url());
await page.screenshot({ path: join(OUT, 'audituser-home-1316.png') });
await browser.close();
