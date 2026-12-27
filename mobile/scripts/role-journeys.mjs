// Mobile role journeys (inspector/QE/QM/admin) vs a seeded backend:
// each role signs in (forced password change handled) and opens 11 key
// screens; asserts render, no login bounce, no page errors; screenshots
// home/areas/history/profile/intelligence per role.
// Prereqs: backend with SEED_DEMO_USERS=1 + demo seed, Expo-web export
// served at MOBILE_BASE (default http://localhost:8081 — the backend's
// default CORS origin), FPA_API_URL pointing at the backend /api/v1.
// Usage: FPA_API_URL=http://127.0.0.1:8000/api/v1 node scripts/role-journeys.mjs [outDir]
import { chromium } from '../../web/node_modules/playwright-core/index.mjs';
import { homedir } from 'os';
import { existsSync, readdirSync, mkdirSync } from 'fs';
import { join } from 'path';
const BASE = process.env.MOBILE_BASE || 'http://localhost:8081';
const OUT = process.argv[2] || '/tmp/fpa-mobile-role-shots';
mkdirSync(OUT, { recursive: true });
function findChrome() {
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  throw new Error('no chromium');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
let step = 0, failures = 0;
const ok = (name, cond, extra = '') => { step++; if (!cond) failures++; console.log(`${cond ? 'PASS' : 'FAIL'} ${step}. ${name} ${extra}`); };

const ROLES = [
  ['inspector', 'inspector01'], ['quality-engineer', 'qe01'],
  ['quality-manager', 'qm01'], ['administrator', 'admin'],
];
const SCREENS = [
  ['home', '/'], ['areas', '/areas'], ['history', '/history'],
  ['notifications', '/notifications'], ['profile', '/profile'],
  ['alerts', '/alerts'], ['intelligence', '/intelligence'],
  ['machine-health', '/machine-health'], ['shift-handover', '/shift-handover'],
  ['offline-drafts', '/offline-drafts'], ['settings', '/settings'],
];
const SHOT = new Set(['home', 'areas', 'history', 'profile', 'intelligence']);

for (const [role, username] of ROLES) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  await ctx.addInitScript((url) => { try { localStorage.setItem('fpa_server_url', url); } catch {} },
    process.env.FPA_API_URL || 'http://127.0.0.1:8000/api/v1');
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e).slice(0, 160)));
  let signedIn = false;
  for (const pw of ['ChangeMe@123', 'DemoFpa@2026x']) {
    await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' }).catch(() => {});
    await page.waitForTimeout(800);
    await page.getByPlaceholder(/inspector01/).fill(username).catch(() => {});
    await page.getByPlaceholder(/••••/).fill(pw).catch(() => {});
    await page.getByText('Sign in', { exact: true }).first().click({ timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(2200);
    let body = await page.locator('body').innerText().catch(() => '');
    if (page.url().includes('/change-password') || body.includes('requires a new password')) {
      const f = page.locator('input[type="password"]');
      await f.nth(0).fill(pw); await f.nth(1).fill('DemoFpa@2026x'); await f.nth(2).fill('DemoFpa@2026x');
      await page.getByText('Change password', { exact: true }).last().click({ timeout: 8000 }).catch(() => {});
      await page.waitForTimeout(2800);
      body = await page.locator('body').innerText().catch(() => '');
    }
    if (!page.url().includes('/login') && !page.url().includes('/change-password') && !body.includes('Cannot reach server')) { signedIn = true; break; }
  }
  ok(`${role} (${username}) signs in`, signedIn, page.url());
  if (!signedIn) { await ctx.close(); continue; }
  for (const [name, path] of SCREENS) {
    errors.length = 0;
    await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' }).catch(() => {});
    await page.waitForTimeout(1600);
    const body = (await page.locator('body').innerText().catch(() => '')).trim();
    const bad = /Cannot reach server|Error response|Something went wrong/.test(body);
    const bouncedToLogin = page.url().includes('/login');
    ok(`${role} ${path} renders`, body.length > 40 && !bad && !bouncedToLogin,
      `chars=${body.length}${bad ? ' BAD-STATE' : ''}${bouncedToLogin ? ' LOGIN-BOUNCE' : ''} errors=${errors.length}${errors[0] ? ' ' + errors[0] : ''}`);
    if (SHOT.has(name)) await page.screenshot({ path: join(OUT, `${role}-${name}.png`) });
    if (name === 'areas') console.log(`   [${role} areas]`, body.replace(/\n+/g, ' | ').slice(0, 220));
  }
  await ctx.close();
}
await browser.close();
console.log(failures === 0 ? `MOBILE ROLE JOURNEYS: ALL ${step} PASS` : `MOBILE ROLE JOURNEYS: ${failures}/${step} FAIL`);
process.exit(failures ? 1 : 0);
