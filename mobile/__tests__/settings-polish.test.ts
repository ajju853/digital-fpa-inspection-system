import * as fs from 'fs';
import * as path from 'path';

const src = fs.readFileSync(path.join(__dirname, '..', 'app/settings.tsx'), 'utf8');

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
    expect(idx('>Appearance</GroupLabel>')).toBeLessThan(idx("t('language.title')"));
    expect(idx("t('language.title')")).toBeLessThan(idx('>Server API base</GroupLabel>'));
    expect(idx('>Server API base</GroupLabel>')).toBeLessThan(idx('Grouped navigation rows'));
    expect(idx('Grouped navigation rows')).toBeLessThan(idx('>Change password</GroupLabel>'));
    expect(idx('>Change password</GroupLabel>')).toBeLessThan(idx('>Security</Text>'));
  });

  it('setup help collapsed by default with HTTPS row', () => {
    expect(src).toContain('useState(false)');
    expect(src).toContain('HTTPS required in production');
    expect(src).toContain('Setup help');
    expect(src).toContain('devHelpOpen ? (');
    expect(src).toContain('adb reverse');
  });

  it('1-line obsidian toggles, lime reserved for CTAs, full a11y labels kept', () => {
    expect(src).toContain("'Obsidian', 'Obsidian (dark)'");
    expect(src).toContain("'Daylight', 'Daylight (bright areas)'");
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
    expect(src).toContain('Change server?');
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
    expect(apply).toContain("showAlert('Server not changed'");
    expect(apply).toContain('e instanceof PendingSyncError');
  });

  it('unsynced-work guard blocks server change even when logged out', () => {
    expect(src).toContain('if (previous !== v.value && pendingSync.hasPending)');
    expect(src).not.toContain('if (user && previous !== v.value && pendingSync.hasPending)');
  });
});
