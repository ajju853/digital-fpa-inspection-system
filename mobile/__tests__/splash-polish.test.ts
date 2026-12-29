/** Splash/boot polish guards: routing unchanged, a11y labels kept,
 * machined bezel (no drop shadow), honest boot indicator. */
import * as fs from 'fs';
import * as path from 'path';

const src = fs.readFileSync(path.join(__dirname, '..', 'app/index.tsx'), 'utf8');
// English wording lives in the core i18n fragment; splash uses t('key').
const coreEn = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/core.ts'), 'utf8');

describe('splash polish', () => {
  it('routing unchanged: immediate replace, no artificial hold', () => {
    expect(src).toContain("router.replace(user ? '/(tabs)' : '/login')");
    expect(src).not.toContain('setTimeout');
  });

  it('keeps accessibility labels', () => {
    expect(src).toContain("accessibilityLabel={t('shared.logoA11y')}");
    expect(coreEn).toContain('"shared.logoA11y": "Digital FPA Inspection logo"');
    expect(src).toContain('accessibilityRole="header"');
    expect(src).toContain("accessibilityLabel={t('splash.loading')}");
    expect(coreEn).toContain('"splash.loading": "Loading"');
  });

  it('machined bezel, zero drop shadow / elevation', () => {
    expect(src).toContain('width: 102, height: 102, borderRadius: 28');
    expect(src).toContain('width: 74, height: 74, borderRadius: 20');
    expect(src).not.toContain('shadowOpacity');
    expect(src).not.toContain('elevation');
  });

  it('honest boot indicator replaces carousel dots', () => {
    expect(src).toContain("t('splash.checkingSession')");
    expect(coreEn).toContain('"splash.checkingSession": "Checking secure session…"');
    expect(src).toContain('width: 150, height: 3');
  });

  it('anchored layout + both themes', () => {
    expect(src).toContain("justifyContent: 'space-between'");
    expect(src).toContain('insets.top + 12');
    expect(src).toContain('insets.bottom + 20');
    expect(src).toContain("'#0C0E0C'");
    expect(src).toContain("'#F4F5F0'");
    expect(src).toContain("t('splash.plantOps')");
    expect(coreEn).toContain('"splash.plantOps": "PLANT OPS"');
    expect(src).toContain("t('splash.vault')");
    expect(coreEn).toContain('"splash.vault": "Encrypted vault · Role-based access"');
  });
});
