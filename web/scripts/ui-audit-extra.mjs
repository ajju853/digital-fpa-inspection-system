// Extra UI audit captures: QE review queue + sticky panel, modals, menus.
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join } from 'path';
const WEB = process.env.WEB_BASE || 'http://localhost:5200';
const OUT = process.argv[2] || '/tmp/fpa-webaudit/shots2';
mkdirSync(OUT, { recursive: true });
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
const settle = async () => { await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(900); };
const nav = async (p) => { await page.evaluate((x) => { history.pushState({}, '', x); dispatchEvent(new PopStateEvent('popstate')); }, p); await settle(); };
const shot = async (n) => { await page.screenshot({ path: join(OUT, n) }); console.log('saved', n, page.url()); };

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await page.fill('#username', 'qe01');
await page.fill('#password', 'DemoFpa@2026x');
await page.click('button[type=submit]');
await page.waitForTimeout(2500);
console.log('qe url', page.url());
await nav('/reviews'); await shot('reviews-qe-1316.png');
// open first review item
const btn = page.locator('button:has-text("Review"), a:has-text("Review"), button:has-text("Open")').first();
if (await btn.count()) { await btn.click().catch(() => {}); await settle(); await shot('review-detail-qe-1316.png');
  await page.evaluate(() => window.scrollTo(0, 900)); await page.waitForTimeout(600);
  await shot('review-detail-scrolled-1316.png');
}
// admin modals: logout via storage clear + reload login as admin
await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await page.fill('#username', 'admin');
await page.fill('#password', 'DemoFpa@2026x');
await page.click('button[type=submit]');
await page.waitForTimeout(2500);
await nav('/machines');
await page.click('button:has-text("Add Machine")').catch(() => {});
await settle(); await shot('machines-add-modal-1316.png');
await page.keyboard.press('Escape'); await page.waitForTimeout(400);
// overflow menu on last visible row (viewport clipping check)
const menus = page.locator('button[aria-label*="actions" i], button[aria-haspopup="menu"]');
console.log('menu buttons', await menus.count());
if (await menus.count()) {
  await menus.last().scrollIntoViewIfNeeded().catch(() => {});
  await menus.last().click().catch(() => {});
  await page.waitForTimeout(600);
  await shot('machines-menu-open-1316.png');
}
await nav('/reports');
await page.locator('button:has-text("Generate")').nth(1).click().catch(() => {});
await settle(); await shot('reports-generate-modal-1316.png');
await browser.close();
