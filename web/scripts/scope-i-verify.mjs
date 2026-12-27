import { chromium } from 'playwright-core';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join } from 'path';
const WEB = process.env.WEB_BASE || 'http://127.0.0.1:5247';
const OUT = '/home/hatch/workspace/digital-fpa-inspection-system/web/screenshots/scope-i';
mkdirSync(OUT, { recursive: true });
function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter((d) => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub); if (existsSync(p)) return p;
    }
  throw new Error('no chromium');
}
let fails = 0;
const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n} ${x}`); };
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const settle = async () => { await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(700); };
const shot = async (n) => { await page.screenshot({ path: join(OUT, n) }); console.log('  saved', n); };
const overflow = () => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);

// login CTA fold
await page.goto(`${WEB}/login`, { waitUntil: 'networkidle' }); await settle();
const cta = await page.evaluate(() => { const b = document.querySelector('.login-btn').getBoundingClientRect(); return { top: b.top, bottom: b.bottom, vh: innerHeight }; });
ok('login CTA above fold 390x844', cta.bottom <= cta.vh, JSON.stringify(cta));
await shot('01-login-390.png');
// login
for (const pw of ['FpaQuality@2026x', 'ChangeMe@123', 'FpaQuality@2026x']) {
  await page.goto(`${WEB}/login`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#username', { timeout: 20000 }).catch(async () => {
    console.log('login form missing at', page.url(), (await page.locator('body').innerText().catch(() => '')).slice(0, 300));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#username', { timeout: 20000 });
  });
  await page.fill('#username', 'qm01'); await page.fill('#password', pw);
  await page.click('button[type=submit]'); await page.waitForTimeout(1600);
  if (await page.locator('#new-password').count()) {
    await page.fill('#new-password', 'FpaQuality@2026x'); await page.fill('#confirm-password', 'FpaQuality@2026x');
    await page.click('button[type=submit]'); await page.waitForTimeout(1600); continue;
  }
  if (!page.url().includes('/login')) break;
}
ok('qm01 signed in', !page.url().includes('/login'), page.url());
await settle();
ok('title after login route', /Digital FPA/.test(await page.title()), await page.title());

// dashboard range pills 390
await page.goto(`${WEB}/dashboard`, { waitUntil: 'networkidle' }); await settle();
const pills = await page.evaluate(() => {
  const seg = document.querySelector('.dash-segmented').getBoundingClientRect();
  const content = document.querySelector('.content').getBoundingClientRect();
  const btns = [...document.querySelectorAll('.dash-segmented button')].map(b => Math.round(b.getBoundingClientRect().height));
  return { segW: Math.round(seg.width), contentInner: Math.round(content.width - 32), btns, coarse: matchMedia('(pointer:coarse)').matches };
});
ok('dashboard pills full row + >=40 coarse', pills.segW >= pills.contentInner - 2 && pills.btns.every(h => h >= 40), JSON.stringify(pills));
ok('dashboard no h-overflow 390', !(await overflow()));
await shot('02-dashboard-390.png');

// QI KPI clip 390
await page.goto(`${WEB}/intelligence`, { waitUntil: 'networkidle' }); await settle();
const kpi = await page.evaluate(() => [...document.querySelectorAll('.kpi')].map(k => {
  const l = k.querySelector('.kpi-label'), s = k.querySelector('.kpi-sub');
  return { label: l?.textContent, labelClip: l ? l.scrollWidth > l.clientWidth + 1 : null, subClip: s ? s.scrollWidth > s.clientWidth + 1 : null, w: Math.round(k.getBoundingClientRect().width) };
}));
ok('QI KPI no clip 390', kpi.length > 0 && kpi.every(k => !k.labelClip && !k.subClip), JSON.stringify(kpi));
await shot('03-intelligence-390.png');

// templates toolbar wrap 390 + tap targets
await page.goto(`${WEB}/templates`, { waitUntil: 'networkidle' }); await settle();
const tpl = await page.evaluate(() => {
  const tb = document.querySelector('.templates-toolbar').getBoundingClientRect();
  const sel = document.querySelector('.templates-toolbar select').getBoundingClientRect();
  const chips = document.querySelector('.templates-toolbar .chip-row')?.getBoundingClientRect();
  const targets = [...document.querySelectorAll('.chip,.btn,.icon-btn,.tab')].filter(e => e.offsetParent).map(e => Math.round(e.getBoundingClientRect().height));
  return { tbW: Math.round(tb.width), selW: Math.round(sel.width), chipTop: chips ? Math.round(chips.top - tb.top) : null, minTarget: Math.min(...targets), targets: targets.length };
});
ok('templates toolbar wraps, no overflow', !(await overflow()) && tpl.selW <= tpl.tbW + 1, JSON.stringify(tpl));
const topbar = await page.evaluate(() => {
  const t = document.querySelector('.nav-toggle').getBoundingClientRect();
  const r = document.querySelector('.topbar-right').getBoundingClientRect();
  const title = document.querySelector('.topbar-title').getBoundingClientRect();
  return { toggleTop: Math.round(t.top), rightTop: Math.round(r.top), titleW: Math.round(title.width) };
});
ok('templates topbar one row (icons not wrapped)', Math.abs(topbar.toggleTop - topbar.rightTop) <= 4, JSON.stringify(topbar));
ok('tap targets >=40 coarse (templates)', tpl.minTarget >= 40, JSON.stringify(tpl));
await shot('04-templates-390.png');

// sticky table action 390 (machines)
await page.goto(`${WEB}/machines`, { waitUntil: 'networkidle' }); await settle();
const sticky = await page.evaluate(() => {
  const wrap = document.querySelector('.table-wrap');
  const td = wrap.querySelector('tbody td:last-child');
  wrap.scrollLeft = 500;
  const wr = wrap.getBoundingClientRect(), tr = td.getBoundingClientRect();
  return { scrollLeft: wrap.scrollLeft, wrapRight: Math.round(wr.right), tdRight: Math.round(tr.right), tdW: Math.round(tr.width), pos: getComputedStyle(td).position };
});
ok('sticky action column pinned right after scroll', sticky.pos === 'sticky' && Math.abs(sticky.tdRight - sticky.wrapRight) <= 2, JSON.stringify(sticky));
await shot('05-machines-sticky-390.png');

// drawer trap 390
await page.evaluate(() => window.scrollTo(0, 0));
await page.click('.nav-toggle'); await page.waitForTimeout(500);
const drawerFocus = await page.evaluate(() => document.activeElement?.className);
ok('drawer focus lands on close', /nav-close/.test(drawerFocus || ''), drawerFocus);
await shot('06-drawer-390.png');
let trapped = true;
for (let k = 0; k < 25; k++) {
  await page.keyboard.press('Tab');
  const inside = await page.evaluate(() => document.querySelector('.sidebar').contains(document.activeElement));
  if (!inside) { trapped = false; break; }
}
ok('drawer Tab trap (25 tabs stay inside)', trapped);
await page.keyboard.press('Escape'); await page.waitForTimeout(400);
const afterEsc = await page.evaluate(() => ({ cls: document.activeElement?.className, open: !!document.querySelector('.sidebar.open') }));
ok('drawer Escape closes + focus returns to hamburger', !afterEsc.open && /nav-toggle/.test(afterEsc.cls || ''), JSON.stringify(afterEsc));

// cmdk trap/return
await page.evaluate(() => document.querySelector('.cmdk-trigger').focus());
await page.click('.cmdk-trigger'); await page.waitForTimeout(500);
ok('cmdk opens, input focused', await page.evaluate(() => document.activeElement?.classList.contains('cmdk-input')));
await shot('07-cmdk-390.png');
let cmdkTrapped = true;
for (let k = 0; k < 15; k++) {
  await page.keyboard.press('Tab');
  const inside = await page.evaluate(() => document.querySelector('.cmdk')?.contains(document.activeElement));
  if (!inside) { cmdkTrapped = false; break; }
}
ok('cmdk Tab trap (15 tabs stay inside)', cmdkTrapped);
await page.keyboard.press('Escape'); await page.waitForTimeout(400);
const cmdkAfter = await page.evaluate(() => ({ cls: document.activeElement?.className, open: !!document.querySelector('.cmdk') }));
ok('cmdk Escape closes + focus returns to trigger', !cmdkAfter.open && /cmdk-trigger/.test(cmdkAfter.cls || ''), JSON.stringify(cmdkAfter));
// Ctrl+K toggle return
await page.keyboard.press('Control+k'); await page.waitForTimeout(400);
const ctrlOpen = await page.evaluate(() => !!document.querySelector('.cmdk'));
await page.keyboard.press('Control+k'); await page.waitForTimeout(400);
const ctrlAfter = await page.evaluate(() => ({ cls: document.activeElement?.className, open: !!document.querySelector('.cmdk') }));
ok('Ctrl+K toggles + returns focus', ctrlOpen && !ctrlAfter.open && /cmdk-trigger/.test(ctrlAfter.cls || ''), JSON.stringify(ctrlAfter));

// notifications pager
await page.goto(`${WEB}/notifications`, { waitUntil: 'networkidle' }); await settle();
const notif = await page.evaluate(() => ({
  rows: document.querySelectorAll('.feed-btn').length,
  pager: !!document.querySelector('.pager'),
  empty: /No notifications/.test(document.body.innerText),
}));
ok('notifications pager matches content (absent iff empty)', notif.rows > 0 ? notif.pager : !notif.pager, JSON.stringify(notif));
await shot('08-notifications-390.png');

// desktop: skip link + route focus/title
const page2 = await ctx.newPage();
await page2.setViewportSize({ width: 1440, height: 900 });
await page2.goto(`${WEB}/login`, { waitUntil: 'domcontentloaded' });
await page2.waitForSelector('#username', { timeout: 20000 });
await page2.fill('#username', 'qm01'); await page2.fill('#password', 'FpaQuality@2026x');
await page2.click('button[type=submit]'); await page2.waitForTimeout(1800);
await page2.goto(`${WEB}/dashboard`, { waitUntil: 'networkidle' }); await page2.waitForTimeout(900);
// Fresh reload: sequential focus starts at the top of the document,
// like a keyboard user landing on the page (no prior programmatic focus).
await page2.reload({ waitUntil: 'networkidle' }); await page2.waitForTimeout(900);
await page2.keyboard.press('Tab'); await page2.waitForTimeout(300);
const skip = await page2.evaluate(() => { const a = document.activeElement; const r = a.getBoundingClientRect(); return { cls: a.className, top: Math.round(r.top), text: a.textContent.trim() }; });
ok('skip link first Tab stop + visible', /skip-link/.test(skip.cls) && skip.top >= 0, JSON.stringify(skip));
await page2.screenshot({ path: join(OUT, '09-skip-link-1440.png') }); console.log('  saved 09-skip-link-1440.png');
await page2.keyboard.press('Enter'); await page2.waitForTimeout(300);
ok('skip link focuses main', await page2.evaluate(() => document.activeElement?.id === 'main-content'));
await page2.click('a[href="/machines"]'); await page2.waitForTimeout(1200);
const route = await page2.evaluate(() => ({ title: document.title, focusId: document.activeElement?.id, url: location.pathname }));
ok('route change: title + focus to main', route.title === 'Machines · Digital FPA' && route.focusId === 'main-content', JSON.stringify(route));

// tablet table 768
await page.setViewportSize({ width: 768, height: 1024 });
await page.goto(`${WEB}/machines`, { waitUntil: 'networkidle' }); await settle();
const tab768 = await page.evaluate(() => {
  const wrap = document.querySelector('.table-wrap'); if (!wrap) return null;
  const td = wrap.querySelector('tbody td:last-child'); if (!td) return { noRows: true };
  wrap.scrollLeft = 500;
  const wr = wrap.getBoundingClientRect(), tr = td.getBoundingClientRect();
  return { pos: getComputedStyle(td).position, delta: Math.round(Math.abs(tr.right - wr.right)) };
});
ok('sticky action 768 machines', !!tab768 && (tab768.noRows || (tab768.pos === 'sticky' && tab768.delta <= 2)), JSON.stringify(tab768));
await shot('10-machines-768.png');

console.log(fails ? `SCOPE-I VERIFY: ${fails} FAILURE(S)` : 'SCOPE-I VERIFY: ALL PASS');
await browser.close();
process.exitCode = fails ? 1 : 0;
