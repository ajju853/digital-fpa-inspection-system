// Slice D probes: inspection detail (row click), bad login, unknown route, TV filter.
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync, writeFileSync } from 'fs';
import { join } from 'path';
const WEB = process.env.WEB_BASE || 'http://127.0.0.1:15173';
const PW = process.env.UAT_PASSWORD || '';
const OUT = process.argv[2] || '/tmp/sliceD/shots';
mkdirSync(OUT, { recursive: true });
function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome','chrome-linux/chrome']) {
      const p = join(root, dir, sub); if (existsSync(p)) return p;
    }
  throw new Error('no chromium');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const results = [];
const settle = async (page) => {
  await page.waitForLoadState('networkidle', { timeout: 2500 }).catch(() => {});
  await page.waitForFunction(() => !/Loading…|Loading\.\.\./.test(document.body.innerText),
    { timeout: 6000 }).catch(() => {});
  await page.waitForTimeout(250);
};
const spaNav = async (page, path) => {
  await page.evaluate((p) => { history.pushState({}, '', p); dispatchEvent(new PopStateEvent('popstate')); }, path);
  await page.waitForTimeout(300); await settle(page);
};

for (const [vp, viewport] of [['desktop',{width:1440,height:900}],['mobile',{width:390,height:844}]]) {
  for (const [role, username] of [['inspector','inspector01'],['qe','qe01'],['qm','qm01'],['admin','admin'],['store-receiver','store01']]) {
    const ctx = await browser.newContext({ viewport, isMobile: vp === 'mobile', hasTouch: vp === 'mobile' });
    const page = await ctx.newPage();
    const errs = [], api5 = [];
    page.on('pageerror', e => errs.push(String(e).slice(0, 200)));
    page.on('response', r => { if (r.url().includes('/api/') && r.status() >= 500) api5.push(`${r.status()} ${r.url()}`); });
    await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
    await page.fill('#username', username); await page.fill('#password', PW);
    await page.click('button[type=submit]'); await page.waitForTimeout(1500); await settle(page);
    await spaNav(page, '/inspections');
    const row = page.locator('tr.clickable').first();
    let note = '';
    if (await row.count()) { await row.click().catch(e => { note = String(e).slice(0, 120); }); await settle(page); }
    else note = 'no clickable row (guard or empty)';
    const body = (await page.locator('body').innerText().catch(() => '')).trim();
    const blocked = /No access to this section/.test(body);
    const onDetail = /\/inspections\/.+/.test(page.url());
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth).catch(() => 0);
    if (onDetail && role === 'qm') await page.screenshot({ path: join(OUT, `${vp}-qm-inspection-detail.png`) });
    results.push({ vp, role, probe: 'inspection-detail', status:
      blocked ? 'GUARD-BLOCKED' : (onDetail && errs.length === 0 && api5.length === 0 && overflow <= 2 && body.length > 100 ? 'PASS' : 'FAIL'),
      finalUrl: page.url().replace(WEB, ''), chars: body.length, overflowPx: overflow, pageErrors: errs, api5xx: api5, note });
    // unknown route -> home/login redirect, no crash
    errs.length = 0;
    await spaNav(page, '/no-such-route-xyz');
    const b2 = (await page.locator('body').innerText().catch(() => '')).trim();
    results.push({ vp, role, probe: 'unknown-route',
      status: errs.length === 0 && b2.length > 30 ? 'PASS' : 'FAIL',
      finalUrl: page.url().replace(WEB, ''), chars: b2.length, pageErrors: [...errs] });
    await ctx.close();
  }
}
// bad login
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const errs = [];
  page.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
  await page.fill('#username', 'qm01'); await page.fill('#password', 'WrongPass@999');
  await page.click('button[type=submit]'); await page.waitForTimeout(1500);
  const body = (await page.locator('body').innerText()).trim();
  await page.screenshot({ path: join(OUT, 'desktop-bad-login.png') });
  results.push({ vp: 'desktop', role: 'qm', probe: 'bad-login',
    status: page.url().includes('/login') && errs.length === 0 ? 'PASS' : 'FAIL',
    finalUrl: page.url().replace(WEB, ''), note: body.slice(0, 200).replace(/\n+/g, ' | '), pageErrors: errs });
  await ctx.close();
}
// TV area filter click (unauth)
{
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  const page = await ctx.newPage(); const errs = [];
  page.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await page.goto(`${WEB}/tv`, { waitUntil: 'networkidle' }); await settle(page);
  const btn = page.getByRole('button', { name: /Moulding/ }).first();
  let note = 'no Moulding button';
  if (await btn.count()) { await btn.click(); await page.waitForTimeout(600); note = 'clicked Moulding filter'; }
  const body = (await page.locator('body').innerText()).trim();
  await page.screenshot({ path: join(OUT, 'tv-moulding-filter.png') });
  results.push({ vp: 'tv1920', role: 'unauthenticated', probe: 'tv-area-filter',
    status: errs.length === 0 && /MLD-01/.test(body) ? 'PASS' : 'FAIL',
    chars: body.length, pageErrors: errs, note });
  await ctx.close();
}
await browser.close();
const counts = {}; for (const r of results) counts[r.status] = (counts[r.status] || 0) + 1;
writeFileSync(join(OUT, 'probe-results.json'), JSON.stringify({ counts, results }, null, 2));
console.log('PROBE COUNTS', JSON.stringify(counts), 'total', results.length);
for (const r of results) console.log(r.status, r.vp, r.role, r.probe, r.finalUrl || '', r.note || '', JSON.stringify(r.pageErrors || []));
process.exit(counts.FAIL ? 1 : 0);
