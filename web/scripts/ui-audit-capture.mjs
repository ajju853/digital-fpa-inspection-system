// UI audit capture: every web page at 1316px + 1600px with DOM checks
// (horizontal overflow, truncated text, duplicate headings, tiny targets,
// unlabelled inputs). Prereqs: backend with DEMO seed + web dev server.
// Usage: WEB_BASE=http://localhost:5200 node scripts/ui-audit-capture.mjs [outDir]
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync, writeFileSync } from 'fs';
import { join } from 'path';

const WEB = process.env.WEB_BASE || 'http://localhost:5200';
const OUT = process.argv[2] || '/tmp/fpa-webaudit/shots';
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
const ROUTES = [
  ['login', '/login'], ['dashboard', '/dashboard'], ['reviews', '/reviews'],
  ['inspections', '/inspections'], ['machines', '/machines'], ['parts', '/parts'],
  ['bulk-import', '/bulk-import'], ['qr-labels', '/qr-labels'], ['gauges', '/gauges'],
  ['golden-samples', '/golden-samples'], ['templates', '/templates'], ['grades', '/grades'],
  ['intelligence', '/intelligence'], ['reports', '/reports'], ['users', '/users'],
  ['audit', '/audit'], ['settings', '/settings'], ['notifications', '/notifications'],
  ['tv', '/tv'],
];
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)); });
page.on('pageerror', e => errors.push(String(e).slice(0, 200)));

const settle = async () => {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForFunction(
    () => !/Loading…|Loading\.\.\.|Loading live/.test(document.body.innerText),
    { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(700);
};
const spaNav = async (path) => {
  await page.evaluate((p) => {
    history.pushState({}, '', p);
    dispatchEvent(new PopStateEvent('popstate'));
  }, path);
  await page.waitForTimeout(400);
  await settle();
};
const checks = () => page.evaluate(() => {
  const vw = innerWidth;
  const out = { url: location.pathname, vw, docScrollW: document.documentElement.scrollWidth };
  out.hOverflow = out.docScrollW > vw + 1;
  // elements sticking out past viewport right edge
  out.sticking = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width && r.right > vw + 2 && r.left < vw) {
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed' || cs.visibility === 'hidden') continue;
      out.sticking.push(`${el.tagName.toLowerCase()}.${(el.className || '').toString().split(' ')[0]} right=${Math.round(r.right)} "${(el.textContent || '').trim().slice(0, 40)}"`);
      if (out.sticking.length >= 6) break;
    }
  }
  // truncated single-line text
  out.truncated = [];
  for (const el of document.querySelectorAll('td, th, .btn, button, .nav-item, h1, h2, h3, .card-title, label')) {
    if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) {
      const t = (el.textContent || '').trim().slice(0, 50);
      if (t) out.truncated.push(`${el.tagName.toLowerCase()}.${(el.className || '').toString().split(' ')[0]} "${t}" ${el.scrollWidth}>${el.clientWidth}`);
      if (out.truncated.length >= 8) break;
    }
  }
  const heads = [...document.querySelectorAll('h1,h2')].map(h => h.textContent.trim());
  out.headings = heads;
  out.dupHeadings = heads.filter((h, i) => heads.indexOf(h) !== i);
  // tiny click targets
  out.tinyTargets = [];
  for (const el of document.querySelectorAll('button, a[href], select, input')) {
    const r = el.getBoundingClientRect();
    if (r.width && r.height && r.height < 28 && el.offsetParent !== null) {
      out.tinyTargets.push(`${el.tagName.toLowerCase()} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30)}" h=${Math.round(r.height)}`);
      if (out.tinyTargets.length >= 6) break;
    }
  }
  // inputs without accessible label
  out.unlabelled = [];
  for (const el of document.querySelectorAll('input, select, textarea')) {
    if (el.type === 'hidden' || el.offsetParent === null) continue;
    const labelled = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby')
      || (el.id && document.querySelector(`label[for="${el.id}"]`)) || el.closest('label');
    if (!labelled) out.unlabelled.push(`${el.tagName.toLowerCase()}#${el.id || '?'} placeholder="${el.placeholder || ''}"`);
    if (out.unlabelled.length >= 8) break;
  }
  out.bodyTextStart = document.body.innerText.replace(/\s+/g, ' ').slice(0, 160);
  return out;
});

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
await settle();
const report = [];
for (const w of [1600, 1316]) {
  await page.setViewportSize({ width: w, height: 1000 });
  await page.screenshot({ path: join(OUT, `login-${w}.png`) });
  report.push({ page: 'login', width: w, ...(await checks()) });
  break; // login once at 1600; second width after auth loop below reuses session
}
// login as admin
await page.fill('#username', process.env.FPA_USER || 'admin');
await page.fill('#password', process.env.FPA_PASSWORD || 'ChangeMe@123');
await page.click('button[type=submit]');
await page.waitForTimeout(2500);
console.log('after login url:', page.url());
// if forced password change screen, handle it
if (/change|password/i.test(page.url()) || await page.locator('text=Change password').count()) {
  const inputs = page.locator('input[type=password]');
  if (await inputs.count() >= 2) {
    await inputs.nth(0).fill('ChangeMe@123');
    await inputs.nth(1).fill('DemoFpa@2026x');
    if (await inputs.count() >= 3) await inputs.nth(2).fill('DemoFpa@2026x');
    await page.click('button[type=submit]').catch(() => {});
    await page.waitForTimeout(2000);
    console.log('after pw change url:', page.url());
  }
}
for (const w of [1600, 1316]) {
  await page.setViewportSize({ width: w, height: 1000 });
  for (const [name, path] of ROUTES.slice(1)) {
    await spaNav(path);
    if (name === 'inspections') {
      // also capture first detail
      await page.screenshot({ path: join(OUT, `${name}-${w}.png`) });
      report.push({ page: name, width: w, ...(await checks()) });
      const view = page.locator('button[aria-label^="View inspection"]').first();
      if (await view.count()) {
        await view.click().catch(() => {});
        await settle();
        await page.screenshot({ path: join(OUT, `inspection-detail-${w}.png`) });
        report.push({ page: 'inspection-detail', width: w, ...(await checks()) });
      }
      continue;
    }
    await page.screenshot({ path: join(OUT, `${name}-${w}.png`) });
    report.push({ page: name, width: w, ...(await checks()) });
    console.log(name, w, page.url());
  }
}
writeFileSync(join(OUT, 'dom-checks.json'), JSON.stringify({ errors, report }, null, 1));
console.log('console errors:', errors.length ? errors.slice(0, 10) : 'none');
await browser.close();
