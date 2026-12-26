import { chromium } from 'playwright-core';
import { homedir } from 'os'; import { join } from 'path'; import { readdirSync, existsSync } from 'fs';
const root = join(homedir(), '.cache/ms-playwright');
let exe; for (const d of readdirSync(root).filter(x=>x.startsWith('chromium-')).sort().reverse()) { const p=join(root,d,'chrome-linux64/chrome'); if(existsSync(p)){exe=p;break;} }
const browser = await chromium.launch({ executablePath: exe, args:['--no-sandbox'] });
const page = await browser.newPage({ viewport:{width:1500,height:950} });
const errors=[]; page.on('pageerror',e=>errors.push(String(e)));
await page.goto('http://localhost:4173/login',{waitUntil:'networkidle'});
await page.fill('#username','admin'); await page.fill('#password','ChangeMe@123');
await page.click('button[type=submit]'); await page.waitForURL('**/dashboard'); await page.waitForTimeout(1200);
for (const route of ['reviews','inspections','machines','parts','templates','grades','reports','users','audit','settings','notifications']) {
  await page.click(`a[href="/${route}"]`); await page.waitForTimeout(1100);
  const h1 = await page.textContent('h1').catch(()=>'(no h1)');
  const body = await page.textContent('main');
  console.log(route, '->', h1?.trim(), '| errorState:', body.includes('Couldn’t load') ? 'YES' : 'no');
}
// inspection detail from register
await page.click('a[href="/inspections"]'); await page.waitForTimeout(1000);
await page.click('tbody tr'); await page.waitForTimeout(1200);
console.log('detail ->', (await page.textContent('h1'))?.trim(), '| tabs:', await page.locator('.tab').count());
// logout + inspector nav restriction
await page.click('button[aria-label="Sign out"]'); await page.waitForTimeout(600);
await page.fill('#username','inspector01'); await page.fill('#password','ChangeMe@123');
await page.click('button[type=submit]'); await page.waitForTimeout(1400);
const nav = await page.locator('.nav-item').allTextContents();
console.log('inspector nav:', nav.map(s=>s.trim()).join(' | '), '| url:', page.url());
console.log('pageerrors:', errors.length?errors:'none');
await browser.close();
