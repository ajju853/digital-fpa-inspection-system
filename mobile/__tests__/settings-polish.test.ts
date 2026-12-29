import * as fs from 'fs';
import * as path from 'path';

const src = fs.readFileSync(path.join(__dirname, '..', 'app/settings.tsx'), 'utf8');
// English wording lives in the core i18n fragment; settings uses t('key').
const coreEn = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/core.ts'), 'utf8');

describe('settings polish — 7 fixes', () => {
  it('rounded 14px inputs, mono API URL, no duplicate inner label', () => {
    expect(src).toContain('borderRadius: 14');
    expect(src).toContain('minHeight: 48');
    expect(src).toContain('mono hideLabel');
    expect(src).toContain('FONT.mono');
    expect(src).not.toContain('borderRadius: 999, paddingLeft: 18');
  });

  it('operator-first order: Appearance, Language, Server, shortcuts, password, security', () => {
    const idx = (s: string) => src.indexOf(s);
    expect(idx("<GroupLabel>{t('settings.appearance')}</GroupLabel>")).toBeLessThan(idx("t('language.title')"));
    expect(idx("t('language.title')")).toBeLessThan(idx("<GroupLabel>{t('settings.serverApiBase')}</GroupLabel>"));
    expect(idx("<GroupLabel>{t('settings.serverApiBase')}</GroupLabel>")).toBeLessThan(idx('Grouped navigation rows'));
    expect(idx('Grouped navigation rows')).toBeLessThan(idx("<GroupLabel>{t('settings.changePassword')}</GroupLabel>"));
    expect(idx("<GroupLabel>{t('settings.changePassword')}</GroupLabel>")).toBeLessThan(idx("t('shared.security')"));
    expect(coreEn).toContain('"settings.appearance": "Appearance"');
    expect(coreEn).toContain('"settings.serverApiBase": "Server API base"');
    expect(coreEn).toContain('"settings.changePassword": "Change password"');
    expect(coreEn).toContain('"shared.security": "Security"');
  });

  it('setup help collapsed by default with HTTPS row', () => {
    expect(src).toContain('useState(false)');
    expect(src).toContain("t('settings.httpsRequired')");
    expect(coreEn).toContain('"settings.httpsRequired": "HTTPS required in production"');
    expect(src).toContain("t('settings.setupHelp')");
    expect(coreEn).toContain('"settings.setupHelp": "Setup help ▾"');
    expect(src).toContain('devHelpOpen ? (');
    expect(src).toContain("t('settings.devHelp'");
    expect(coreEn).toContain('adb reverse');
  });

  it('1-line obsidian toggles, lime reserved for CTAs, full a11y labels kept', () => {
    expect(src).toContain("['obsidian', 'settings.obsidian', 'settings.obsidianA11y']");
    expect(src).toContain("['daylight', 'settings.daylight', 'settings.daylightA11y']");
    expect(coreEn).toContain('"settings.obsidian": "Obsidian"');
    expect(coreEn).toContain('"settings.obsidianA11y": "Obsidian (dark)"');
    expect(coreEn).toContain('"settings.daylight": "Daylight"');
    expect(coreEn).toContain('"settings.daylightA11y": "Daylight (bright areas)"');
    expect(src).toContain("isDaylight ? '#121412' : C.white");
    expect(src).not.toContain('backgroundColor: selected ? C.primary');
    expect(src).toContain('minHeight: 40');
  });

  it('disabled Change password orb muted, no glowing lime lock', () => {
    expect(src).toContain('backgroundColor: disabled ? C.border : C.obsidian');
    expect(src).toContain('color={disabled ? C.muted : C.lime}');
  });

  it('sleek shortcuts + sticky logout red tint', () => {
    expect(src).toContain('minHeight: 50');
    expect(src).toContain('minHeight: 46');
    expect(src).toContain("isDaylight ? 'rgba(217,45,32,0.06)' : 'transparent'");
  });

  it('security gates preserved', () => {
    expect(src).toContain('validateServerUrl');
    expect(src).toContain('pendingSync.hasPending');
    expect(src).toContain("t('settings.changeServerQ')");
    expect(coreEn).toContain('"settings.changeServerQ": "Change server?"');
    expect(src).toContain('confirmLogout');
  });

  it('server change revokes/logout on OLD base before setBase; failure is visible', () => {
    // logoutSession POSTs {refresh_token} to the current base — switching
    // base first would leak the old token to the new host, skip revoking
    // the old session, and (on PendingSyncError) leave the old access
    // token being sent to the new server.
    const apply = src.slice(src.indexOf('const apply = async () => {'));
    expect(apply.indexOf('await logout()')).toBeGreaterThan(-1);
    expect(apply.indexOf('await logout()')).toBeLessThan(apply.indexOf('await setBase(v.value)'));
    // apply() rejection must surface, not be swallowed by `void apply()`.
    expect(apply).toContain('catch (e)');
    expect(apply).toContain("showAlert(t('settings.serverNotChanged')");
    expect(coreEn).toContain('"settings.serverNotChanged": "Server not changed"');
    expect(apply).toContain('e instanceof PendingSyncError');
  });

  it('unsynced-work guard blocks server change even when logged out', () => {
    expect(src).toContain('if (previous !== v.value && pendingSync.hasPending)');
    expect(src).not.toContain('if (user && previous !== v.value && pendingSync.hasPending)');
  });
});
