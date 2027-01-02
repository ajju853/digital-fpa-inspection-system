/**
 * Startup / tab-switch performance regressions: no artificial splash
 * hold, boot reads in parallel, stable context values, and the tab
 * navigator's lazy + freezeOnBlur + no-animation contract. Source-level
 * guards in the repo's existing style.
 */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

describe('splash / startup', () => {
  it('splash routes immediately when ready, with no fixed delay', () => {
    const src = read('app/index.tsx');
    expect(src).not.toContain('setTimeout');
    expect(src).toContain("router.replace(user ? '/(tabs)' : '/login')");
  });

  it('boot reads the access token in parallel with stored records', () => {
    const src = read('src/lib/store.tsx');
    const bootStart = src.indexOf('accessToken] = await Promise.all([');
    expect(bootStart).toBeGreaterThan(-1);
    const boot = src.slice(bootStart);
    expect(boot.indexOf('tokens.getAccess()')).toBeGreaterThan(-1);
    expect(boot.indexOf('tokens.getAccess()'))
      .toBeLessThan(boot.indexOf(']);'));
    expect(src).not.toContain('const t = await tokens.getAccess()');
  });

  it('app and theme context values are memoised', () => {
    expect(read('src/lib/store.tsx')).toContain('const value = useMemo<Ctx>');
    expect(read('src/lib/themeContext.tsx'))
      .toContain('const value = useMemo<ThemeCtx>');
  });
});

describe('tab switching', () => {
  it('tabs stay lazy, frozen on blur, and unanimated', () => {
    const src = read('app/(tabs)/_layout.tsx');
    expect(src).toContain('lazy: true');
    expect(src).toContain('freezeOnBlur: true');
    expect(src).toContain("animation: 'none'");
    expect(src).not.toContain('unmountOnBlur: true');
  });
});
