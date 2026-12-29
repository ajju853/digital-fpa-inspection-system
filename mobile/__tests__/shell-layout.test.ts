/** Scope A shell/layout regressions (2026-12-27):
 * - Expo web must not stretch the phone UI across tablet/desktop:
 *   root layout caps the app shell at 560pt, centred, web only.
 * - Floating tab bar stays phone-width inside that shell.
 * - DEF-014: no root app/profile.tsx shadow route.
 * - Tab screens pad scroll content clear of the pill incl. the
 *   home-indicator inset (language/logout never clipped under it).
 * - Machines / Scan / Offline always show a back button, including
 *   deep-link / web reload with no navigation history (ScreenHeader
 *   falls back to Home), instead of a stack header with no back.
 * - Profile lime restraint: lime = hero card (+ active tab) only;
 *   language-active and the CTA arrow orb are white, menu icons neutral. */
import { existsSync, readFileSync } from 'fs';
import { join } from 'path';

const root = join(__dirname, '..');
const read = (p: string) => readFileSync(join(root, p), 'utf8');

describe('web shell max-width', () => {
  it('root layout caps and centres the shell on web only', () => {
    const s = read('app/_layout.tsx');
    expect(s).toContain('WEB_SHELL_MAX_WIDTH');
    expect(read('src/lib/layout.ts')).toContain('WEB_SHELL_MAX_WIDTH = 560');
    expect(s).toContain("maxWidth: webShell ? WEB_SHELL_MAX_WIDTH : undefined");
    expect(s).toContain("alignItems: 'center'");
  });
  it('tab bar is capped phone-width', () => {
    expect(read('app/(tabs)/_layout.tsx')).toContain('maxWidth: 532');
  });
});

describe('DEF-014 profile route', () => {
  it('no root profile shadow; root file only redirects to the tab', () => {
    expect(read('app/profile.tsx')).toContain('<Redirect href="/(tabs)/profile" />');
    expect(existsSync(join(root, 'app/(tabs)/profile.tsx'))).toBe(true);
    expect(read('app/_layout.tsx')).not.toMatch(/<Stack\.Screen name="profile"/);
  });
});

describe('tab-bar scroll clearance incl. safe-area inset', () => {
  it.each([
    'app/(tabs)/profile.tsx',
    'app/(tabs)/index.tsx',
    'app/(tabs)/history.tsx',
  ])('%s pads with derived tab-bar inset (=120 + insets.bottom on phones)', (f) => {
    expect(read(f)).toContain('paddingBottom: tabBarInset');
    expect(read(f)).toContain('useTabBarInset');
  });
  it('scan pads with derived tab-bar inset', () => {
    expect(read('app/(tabs)/scan.tsx')).toContain('paddingBottom: tabBarInset');
  });
});

describe('always-visible back buttons', () => {
  it.each([
    ['app/machines.tsx', 'title="Machines"'],
  ])('%s renders ScreenHeader %s', (f, title) => {
    const s = read(f);
    expect(s).toContain('ScreenHeader');
    expect(s).toContain(`<ScreenHeader ${title}`);
  });
  it('app/offline-drafts.tsx renders compact custom header with back', () => {
    const s = read('app/offline-drafts.tsx');
    expect(s).toContain('accessibilityLabel="Go back"');
    expect(s).toContain('goBackOrHome(router)');
    expect(s).toContain('Offline drafts');
  });
  it('stack headers hidden so the in-page header is the only one', () => {
    const s = read('app/_layout.tsx');
    for (const name of ['machines', 'offline-drafts']) {
      expect(s).toMatch(new RegExp(`name="${name}" options=\\{\\{[^}]*headerShown: false`));
    }
  });
});

describe('profile lime restraint', () => {
  const s = read('app/(tabs)/profile.tsx');
  it('language-active pill is inverted obsidian/white, not lime (Daylight-visible)', () => {
    expect(s).toContain("backgroundColor: selected ? (isDaylight ? '#121412' : '#FFFFFF')");
    expect(s).toContain("color: selected ? (isDaylight ? '#FFFFFF' : '#121412')");
    expect(s).not.toContain('backgroundColor: selected ? C.primary');
  });
  it('menu icons stay neutral, never lime', () => {
    expect(s).toContain('color={C.neutralIcon}');
  });
});
