import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join } from 'path';
const WEB = 'http://127.0.0.1:5199';
const OUT = '/home/hatch/workspace/digital-fpa-inspection-system/web/screenshots/webfix';
mkdirSync(OUT, { recursive: true });
function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub); if (existsSync(p)) return p;
    }
  throw new Error('no chromium');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const errors = [];
async function login(page, user) {
  await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
  await page.fill('#username', user);
  await page.fill('#password', 'Demo@12345');
  await page.click('button[type=submit]');
  await page.waitForURL('**/dashboard', { timeout: 20000 });
  await page.waitForTimeout(1500);
}
const shot = async (page, name, wait = 900) => {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForTimeout(wait);
  await page.screenshot({ path: join(OUT, name) });
  console.log('saved', name, page.url());
};

// QM desktop: dashboard (trend immediate, badge), reviews, detail, tv, grades, audit, reports, machines
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push(String(e)));
await login(page, 'demo.qm01');
const badge = await page.locator('.nav-badge').first().textContent().catch(() => null);
console.log('SIDEBAR BADGE:', badge);
await shot(page, '01-dashboard.png', 400); // short wait: trend must already be full
await page.click('a[href="/reviews"]');
await page.waitForTimeout(1200);
console.log('CHIPS:', await page.locator('.chip-row').first().innerText());
console.log('WAITING PILLS:', await page.locator('td .pill').evaluateAll(els => els.slice(0, 12).map(e => e.className + ':' + e.textContent.trim())));
await shot(page, '02-reviews.png');
await page.locator('button[aria-label^="Review inspection"]').first().click();
await page.waitForURL('**/inspections/*'); await shot(page, '03-detail.png', 1200);
await page.goto(`${WEB}/tv`); await shot(page, '04-tv.png', 1800);
console.log('TV COUNTS:', await page.locator('.tv-counts').innerText().catch(() => 'n/a'));
// back into shell via dashboard link is absent on TV; use history back then nav
await page.goBack(); await page.waitForTimeout(800);
for (const [href, name] of [['/grades','05-grades.png'],['/audit','06-audit.png'],['/reports','07-reports.png'],['/machines','08-machines.png'],['/templates','09-templates.png']]) {
  await page.click(`a[href="${href}"]`).catch(async () => { await page.goto(WEB + href); });
  await shot(page, name, 1200);
  if (href === '/machines') console.log('MACHINE AREAS:', await page.locator('tbody tr td:nth-child(3)').evaluateAll(els => [...new Set(els.map(e => e.textContent.trim()))]));
  if (href === '/audit') console.log('AUDIT ACTIONS:', await page.locator('tbody tr td:nth-child(2)').evaluateAll(els => els.slice(0,8).map(e => e.innerHTML.slice(0,80))));
}

// Tablet 834 + mobile 390: drawer nav, no clip
for (const [w, h, label] of [[834, 1112, 'tablet'], [390, 844, 'mobile']]) {
  const p = await browser.newPage({ viewport: { width: w, height: h } });
  p.on('pageerror', e => errors.push(String(e)));
  await login(p, 'demo.qm01');
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  console.log(label, 'h-overflow px:', overflow, 'hamburger visible:', await p.locator('.nav-toggle').isVisible());
  await shot(p, `10-${label}-dashboard.png`, 600);
  await p.click('.nav-toggle'); await p.waitForTimeout(500);
  console.log(label, 'drawer open:', await p.locator('.sidebar.open').count(), 'badge:', await p.locator('.nav-badge').first().textContent().catch(() => null));
  await shot(p, `11-${label}-drawer.png`, 300);
  await p.click('a[href="/reviews"]'); await p.waitForTimeout(1000);
  console.log(label, 'drawer closed after nav:', await p.locator('.sidebar.open').count());
  await shot(p, `12-${label}-reviews.png`, 600);
  await p.close();
}

// Admin RBAC: no Quality Review nav/badge
const adm = await browser.newPage({ viewport: { width: 1440, height: 950 } });
await login(adm, 'demo.admin01');
console.log('ADMIN review nav count:', await adm.locator('a[href="/reviews"]').count());
await shot(adm, '13-admin-dashboard.png', 600);

console.log('console errors:', errors.length ? errors.slice(0, 8) : 'none');
await browser.close();
