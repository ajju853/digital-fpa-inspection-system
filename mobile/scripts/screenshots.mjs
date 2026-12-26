// Mobile screenshots via Expo web export at 390x844 against the real backend.
// Prereqs: backend on :8001 (EXPO_PUBLIC_API_URL baked at export), dist served
// at MOBILE_BASE (default http://localhost:8081), playwright-core in ../web.
import { chromium } from '../../web/node_modules/playwright-core/index.mjs';
import { homedir } from 'os';
import { existsSync, readdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const BASE = process.env.MOBILE_BASE || 'http://localhost:8081';
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', 'screenshots');
function findChrome() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const root = join(homedir(), '.cache/ms-playwright');
  for (const dir of readdirSync(root).filter(d => d.startsWith('chromium-')).sort().reverse())
    for (const sub of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = join(root, dir, sub);
      if (existsSync(p)) return p;
    }
  throw new Error('No cached chromium found; set CHROME_PATH');
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
const errors = [];
page.on('pageerror', e => errors.push(String(e)));
const shot = async (name) => { await page.waitForTimeout(1100); await page.screenshot({ path: join(OUT, name) }); console.log('saved', name); };
const tapText = async (text, opts = {}) => {
  const loc = page.getByText(text, { exact: typeof text === 'string' }).filter({ visible: true }).first();
  await loc.scrollIntoViewIfNeeded().catch(() => {});
  await loc.click({ timeout: 8000, ...opts });
  await page.waitForTimeout(900);
};

// Login
await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' });
await shot('01-login.png');
await page.getByPlaceholder(/inspector01/).fill('inspector01');
await page.getByPlaceholder(/••••/).fill('ChangeMe@123');
await tapText('Sign in');
for (let attempt = 0; attempt < 4; attempt++) {
  await page.waitForTimeout(2500);
  await page.goto(`${BASE}/`, { waitUntil: 'networkidle' }).catch(() => {});
  const ok = await page.getByText('Browse areas', { exact: true }).waitFor({ timeout: 8000 }).then(() => true).catch(() => false);
  if (ok) break;
  if (attempt === 3) throw new Error('Home did not load after login');
}
await page.waitForTimeout(1200);
await shot('02-home.png');

// Areas -> Machines -> Part info (creates a real draft inspection on the demo backend)
await tapText('Browse areas').catch(async () => { await page.goto(`${BASE}/areas`); await page.waitForTimeout(900); });
await shot('03-areas.png');
await tapText('Moulding');
await shot('04-machines.png');
// QR scanner screen (camera fallback on web)
await page.goto(`${BASE}/scan-qr`); await page.waitForTimeout(1400);
await shot('05-scan-qr.png');
await page.goBack(); await page.waitForTimeout(900);
// First machine row -> part info
const machineRow = page.locator('text=/Machine 01/').filter({ visible: true }).first();
await machineRow.click({ timeout: 8000 }).catch(async () => {
  await page.mouse.click(195, 320); await page.waitForTimeout(900);
});
await page.waitForTimeout(1400);
await shot('06-part-info.png');
// Pick first part, lot, continue
await page.mouse.click(120, 262);
await page.waitForTimeout(700);
const lot = page.getByPlaceholder(/LOT-/);
if (await lot.count()) await lot.fill('LOT-DEMO-UI-001');
await tapText('Continue to barcode scan').catch(() => {});
await page.waitForTimeout(1400);
await shot('07-barcode.png');
// Manual barcode entry x3 (reason required)
for (let i = 1; i <= 3; i++) {
  const code = page.getByPlaceholder(/Type \/ paste code/);
  const reason = page.getByPlaceholder(/label damaged/);
  if (await reason.count()) await reason.fill('Screenshot demo entry');
  if (await code.count()) await code.fill(`DEMO-BC-UI-00${i}`);
  await tapText('Use this code').catch(() => {});
  await page.waitForTimeout(1100);
}
await shot('08-barcode-verify.png');
await tapText('Continue to checklist').catch(() => {});
await page.waitForTimeout(1400);
await shot('09-checklist.png');
// Grades + summary via direct routes (draft state persists in-page)
await page.goto(`${BASE}/grades`); await page.waitForTimeout(1300);
await shot('10-grades.png');
await page.goto(`${BASE}/summary`); await page.waitForTimeout(1300);
await shot('11-summary.png');
// Tabs / lists
for (const [route, name] of [
  ['/history', '12-history.png'],
  ['/pending', '13-pending.png'],
  ['/notifications', '14-notifications.png'],
  ['/offline-drafts', '15-offline-drafts.png'],
  ['/profile', '16-profile.png'],
]) {
  await page.goto(`${BASE}${route}`); await page.waitForTimeout(1300);
  await shot(name);
}
console.log('page errors:', errors.length ? errors.slice(0, 5) : 'none');
await browser.close();
