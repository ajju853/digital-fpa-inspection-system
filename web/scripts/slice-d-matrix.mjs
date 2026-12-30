// Slice D: web + TV Playwright matrix — all routes x 5 roles x desktop/mobile
// vs isolated seeded backend (scripts/seed_uat_sandbox.py --reset).
// Usage: WEB_BASE=http://127.0.0.1:15173 UAT_PASSWORD=... node scripts/slice-d-matrix.mjs [outDir]
import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync, writeFileSync } from 'fs';
import { join } from 'path';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:15173';
const PW = process.env.UAT_PASSWORD || '';
const OUT = process.argv[2] || '/tmp/sliceD/shots';
mkdirSync(OUT, { recursive: true });
if (!PW) { console.error('UAT_PASSWORD required'); process.exit(2); }

const ROUTES = ['/dashboard','/reviews','/inspections','/containment','/ncr','/patrol',
  '/changeover','/suppliers','/iqc','/suppliers/reports','/machines','/parts',
  '/golden-samples','/templates','/grades','/reports','/intelligence','/users',
  '/audit','/settings','/bulk-import','/qr-labels','/gauges','/notifications','/tv'];
const ROLES = [['inspector','inspector01'],['qe','qe01'],['qm','qm01'],
  ['admin','admin'],['store-receiver','store01']];
const VIEWPORTS = [['desktop',{width:1440,height:900}],['mobile',{width:390,height:844}]];

function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome','chrome-linux/chrome']) {
      const p = join(root, dir, sub); if (existsSync(p)) return p;
    }
  throw new Error('no chromium in ~/.cache/ms-playwright');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const results = [];
const shotDone = new Set();

async function settle(page) {
  await page.waitForLoadState('networkidle', { timeout: 2500 }).catch(() => {});
  await page.waitForFunction(
    () => !/Loading…|Loading\.\.\./.test(document.body.innerText), { timeout: 6000 }).catch(() => {});
  await page.waitForTimeout(200);
}
async function spaNav(page, path) {
  await page.evaluate((p) => { history.pushState({}, '', p); dispatchEvent(new PopStateEvent('popstate')); }, path);
  await page.waitForTimeout(300);
  await settle(page);
}

for (const [vpName, viewport] of VIEWPORTS) {
  for (const [role, username] of ROLES) {
    const ctx = await browser.newContext({ viewport, isMobile: vpName === 'mobile', hasTouch: vpName === 'mobile' });
    const page = await ctx.newPage();
    let pageErrors = [], consoleErrors = [], api5xx = [], api4xx = [];
    page.on('pageerror', e => pageErrors.push(String(e).slice(0, 200)));
    page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 200)); });
    page.on('response', r => {
      if (!r.url().includes('/api/')) return;
      if (r.status() >= 500) api5xx.push(`${r.status()} ${r.url().split('/api/')[1]}`);
      else if (r.status() >= 400) api4xx.push(`${r.status()} ${r.url().split('/api/')[1]}`);
    });
    // login
    await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' });
    await page.fill('#username', username);
    await page.fill('#password', PW);
    await page.click('button[type=submit]');
    await page.waitForTimeout(1500); await settle(page);
    const signedIn = !page.url().includes('/login');
    results.push({ vp: vpName, role, route: '/login→home', status: signedIn ? 'PASS' : 'FAIL',
      finalUrl: page.url().replace(WEB, ''), note: signedIn ? '' : 'login failed' });
    if (!signedIn) { await ctx.close(); continue; }
    await page.screenshot({ path: join(OUT, `${vpName}-${role}-home.png`) });

    const routes = [...ROUTES];
    // inspection detail: discover a real id from the register link
    for (const route of routes) {
      pageErrors = []; consoleErrors = []; api5xx = []; api4xx = [];
      try {
        if (route === '/tv') { await page.goto(`${WEB}/tv`, { waitUntil: 'networkidle' }); await settle(page); }
        else await spaNav(page, route);
        if (route === '/inspections') {
          const href = await page.locator('a[href^="/inspections/"]').first().getAttribute('href').catch(() => null);
          if (href && !routes.includes(href)) routes.splice(routes.indexOf(route) + 1, 0, href);
        }
        const body = (await page.locator('body').innerText().catch(() => '')).trim();
        const blocked = /No access to this section/.test(body);
        const errState = /Couldn.t load|Something went wrong/.test(body);
        const overflow = await page.evaluate(() =>
          document.documentElement.scrollWidth - window.innerWidth).catch(() => 0);
        const onLogin = page.url().includes('/login');
        const fail = errState || pageErrors.length > 0 || api5xx.length > 0 ||
          body.length < 30 || onLogin || overflow > 2;
        const slug = route.replace(/^\//, '').replace(/[/:]/g, '-') || 'root';
        const shotKey = `${vpName}-${slug}`;
        if ((!blocked && !shotDone.has(shotKey)) || fail) {
          await page.screenshot({ path: join(OUT, `${vpName}-${role}-${slug}.png`) });
          if (!blocked) shotDone.add(shotKey);
        }
        results.push({ vp: vpName, role, route,
          status: fail ? 'FAIL' : (blocked ? 'GUARD-BLOCKED' : 'PASS'),
          finalUrl: page.url().replace(WEB, ''), chars: body.length, overflowPx: overflow,
          pageErrors, consoleErrors: consoleErrors.slice(0, 3), api5xx, api4xx: [...new Set(api4xx)].slice(0, 5),
          note: errState ? 'error-state UI' : onLogin ? 'bounced to login' : '' });
      } catch (e) {
        results.push({ vp: vpName, role, route, status: 'FAIL', note: String(e).slice(0, 200) });
        await page.screenshot({ path: join(OUT, `${vpName}-${role}-${route.replace(/\W/g,'-')}-FAIL.png`) }).catch(() => {});
      }
    }
    await ctx.close();
  }
}
// TV unauthenticated, wallboard size
{
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await page.goto(`${WEB}/tv`, { waitUntil: 'networkidle' }); await settle(page);
  const body = (await page.locator('body').innerText()).trim();
  await page.screenshot({ path: join(OUT, 'tv-wallboard-1920.png') });
  results.push({ vp: 'tv1920', role: 'unauthenticated', route: '/tv',
    status: errs.length === 0 && body.length > 100 && !page.url().includes('/login') ? 'PASS' : 'FAIL',
    finalUrl: page.url().replace(WEB, ''), chars: body.length, pageErrors: errs,
    note: body.slice(0, 160).replace(/\n+/g, ' | ') });
  await ctx.close();
}
await browser.close();

const counts = {};
for (const r of results) counts[r.status] = (counts[r.status] || 0) + 1;
writeFileSync(join(OUT, 'matrix-results.json'), JSON.stringify({ web: WEB, counts, results }, null, 2));
console.log('COUNTS', JSON.stringify(counts), 'total', results.length);
for (const r of results.filter(r => r.status === 'FAIL'))
  console.log('FAIL', r.vp, r.role, r.route, r.note || '', JSON.stringify(r.pageErrors || []),
    JSON.stringify(r.api5xx || []), 'overflow', r.overflowPx, 'chars', r.chars, 'url', r.finalUrl);
process.exit(counts.FAIL ? 1 : 0);
