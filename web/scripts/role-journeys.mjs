// Web role journeys — nav + route guards per role (inspector/QE/QM/admin)
// vs a seeded backend. Each role signs in (forced change handled), nav
// links are printed, home is screenshotted, and 6 key routes are checked
// for error states/page errors (guard-blocked is reported, not a failure).
// Usage: WEB_BASE=http://localhost:5173 node scripts/role-journeys.mjs [outDir]
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join } from 'path';
const WEB = process.env.WEB_BASE || 'http://localhost:5173';
const OUT = process.argv[2] || '/tmp/fpa-web-role-shots';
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
let step = 0, failures = 0;
const ok = (name, cond, extra = '') => { step++; if (!cond) failures++; console.log(`${cond ? 'PASS' : 'FAIL'} ${step}. ${name} ${extra}`); };
const settle = async (page) => {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForFunction(() => !/Loading…|Loading\.\.\./.test(document.body.innerText), { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(500);
};
for (const [role, username] of [['inspector','inspector01'],['quality-engineer','qe01'],['quality-manager','qm01'],['administrator','admin']]) {
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e).slice(0, 160)));
  let signedIn = false;
  for (const pw of ['DemoFpa@2026x', 'ChangeMe@123']) {
    await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
    await page.fill('#username', username);
    await page.fill('#password', pw);
    await page.click('button[type=submit]');
    await page.waitForTimeout(1600);
    if (await page.locator('#new-password').count()) {
      await page.fill('#new-password', 'DemoFpa@2026x');
      await page.fill('#confirm-password', 'DemoFpa@2026x');
      await page.click('button[type=submit]');
      await page.waitForTimeout(1600);
      continue;
    }
    if (!page.url().includes('/login')) { signedIn = true; break; }
  }
  ok(`${role} web signs in`, signedIn, page.url());
  if (!signedIn) { await ctx.close(); continue; }
  await settle(page);
  const nav = await page.locator('nav a, aside a').allInnerTexts().catch(() => []);
  console.log(`   [${role} nav]`, nav.map(s => s.replace(/\n+/g, ' ').trim()).filter(Boolean).join(' | '));
  await page.screenshot({ path: join(OUT, `${role}-home.png`) });
  for (const path of ['/dashboard', '/inspections', '/reviews', '/users', '/machines', '/reports']) {
    errors.length = 0;
    // SPA navigation only: web tokens are memory-only by design
    // (docs/SECURITY.md), so a full reload legitimately returns to /login.
    const link = page.locator(`a[href="${path}"]`).first();
    if (await link.count()) await link.click({ timeout: 8000 }).catch(() => {});
    if (!page.url().endsWith(path)) {
      await page.evaluate((p) => {
        history.pushState({}, '', p);
        dispatchEvent(new PopStateEvent('popstate'));
      }, path);
      await page.waitForTimeout(400);
    }
    await settle(page);
    const body = (await page.locator('main').innerText().catch(() => '')).trim();
    const blocked = /No access to this section/.test(body);
    const errState = /Couldn’t load|Couldn't load/.test(body);
    ok(`${role} ${path}`, !errState && errors.length === 0 && body.length > 30,
      `${blocked ? 'GUARD-BLOCKED' : 'rendered'} chars=${body.length} errors=${errors.length}${errors[0] ? ' ' + errors[0] : ''} url=${page.url().replace(WEB, '')}`);
  }
  await ctx.close();
}
await browser.close();
console.log(failures === 0 ? `WEB ROLE JOURNEYS: ALL ${step} PASS` : `WEB ROLE JOURNEYS: ${failures}/${step} FAIL`);
process.exit(failures ? 1 : 0);
