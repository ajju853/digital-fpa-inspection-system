/**
 * DEF-013: Expo Web React DOM prop warnings for the native-only
 * accessibilityElementsHidden / importantForAccessibility props on SVG.
 * DEF-014: navigating directly to /profile hid the bottom tab bar.
 */
import * as fs from 'fs';
import * as path from 'path';
import { decorativeIconA11yProps } from '../src/lib/iconA11y';
import { BOTTOM_TABS } from '../src/lib/tabs';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
const exists = (rel: string) => fs.existsSync(path.join(MOBILE, rel));

describe('DEF-013 decorative icon accessibility props', () => {
  it('web gets aria-hidden only — no native-only props reach the DOM <svg>', () => {
    const props = decorativeIconA11yProps('web');
    expect(props).toEqual({ 'aria-hidden': true });
    expect(props).not.toHaveProperty('accessibilityElementsHidden');
    expect(props).not.toHaveProperty('importantForAccessibility');
  });

  it.each(['ios', 'android'])('%s keeps the native hiding props', (platform) => {
    const props = decorativeIconA11yProps(platform);
    expect(props).toEqual({
      accessibilityElementsHidden: true,
      importantForAccessibility: 'no',
    });
    expect(props).not.toHaveProperty('aria-hidden');
  });

  it('Icon spreads the platform-aware props instead of hardcoding native props on <Svg>', () => {
    const icons = read('src/components/icons.tsx');
    // Props are resolved once into a module constant (Platform.OS never
    // changes) and spread on the <Svg> — same platform-aware values.
    expect(icons).toContain('const DECORATIVE_A11Y = decorativeIconA11yProps(Platform.OS);');
    expect(icons).toMatch(/<Svg[^>]*\{\.\.\.DECORATIVE_A11Y\}/);
    expect(icons).not.toMatch(/<Svg[^>]*accessibilityElementsHidden/);
    expect(icons).not.toMatch(/<Svg[^>]*importantForAccessibility/);
  });

  it('no other component passes native-only a11y props to an <Svg>', () => {
    const walk = (dir: string): string[] =>
      fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
        e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]);
    for (const dir of ['app', 'src']) {
      for (const f of walk(path.join(MOBILE, dir)).filter((x) => x.endsWith('.tsx'))) {
        const src = fs.readFileSync(f, 'utf8');
        expect(src).not.toMatch(/<Svg[^>]*(accessibilityElementsHidden|importantForAccessibility)/);
      }
    }
  });
});

describe('DEF-014 /profile keeps the bottom tab bar', () => {
  it('profile screen is the tab route; root file is redirect-only', () => {
    expect(exists('app/(tabs)/profile.tsx')).toBe(true);
    // Snapshot pushes cannot delete the old root profile from the
    // remote, so app/profile.tsx is a redirect that overwrites it —
    // never a shadow copy of the old design.
    const rootProfile = read('app/profile.tsx');
    expect(rootProfile).toContain('<Redirect href="/(tabs)/profile" />');
    expect(rootProfile).not.toContain('Machine Pass');
    expect(rootProfile).not.toContain('Log out');
  });

  it('the tab profile is the real screen, not a re-export of a root copy', () => {
    const profile = read('app/(tabs)/profile.tsx');
    expect(profile).toMatch(/export default function Profile\(\)/);
    expect(profile).not.toMatch(/export \{ default \} from '\.\.\/profile'/);
  });

  it('root stack does not register a competing profile screen', () => {
    expect(read('app/_layout.tsx')).not.toMatch(/<Stack\.Screen name="profile"/);
  });

  it('profile is a bottom tab rendered by the Tabs layout (tab bar visible)', () => {
    expect(BOTTOM_TABS.map((t) => t.name)).toContain('profile');
    const tabsLayout = read('app/(tabs)/_layout.tsx');
    expect(tabsLayout).toMatch(/<Tabs[\s>]/);
    expect(tabsLayout).toMatch(/tabBarStyle/);
  });

  it('no non-index tab route is shadowed by a root-stack file of the same name', () => {
    // app/index.tsx (splash) vs app/(tabs)/index.tsx (home) is intentional:
    // they are distinct URLs (/ vs the tab group). Every other tab name
    // must resolve to exactly one route, inside (tabs).
    for (const t of BOTTOM_TABS) {
      if (t.name === 'index') continue;
      expect(exists(`app/(tabs)/${t.name}.tsx`)).toBe(true);
      if (t.name === 'profile') {
        // Redirect-only overwrite of the stale remote root file.
        expect(read('app/profile.tsx')).toContain('<Redirect href="/(tabs)/profile" />');
      } else {
        expect(exists(`app/${t.name}.tsx`)).toBe(false);
      }
    }
  });
});
