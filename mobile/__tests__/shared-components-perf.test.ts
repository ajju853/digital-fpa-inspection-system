/** Shared-components performance guards (ui.tsx + icons.tsx):
 * leaf components that repeat down lists are memoized, but the memo
 * must never freeze the live palette/font — theme (Obsidian/Daylight)
 * and font locale (en/hi/mr) live in mutated globals, so every memo
 * wrapper passes a generation key that changes on flip. Gradient
 * arrays/geometry keep stable identity, and hoisted styles keep the
 * exact values the inline styles had. */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
const ui = read('src/components/ui.tsx');
const icons = read('src/components/icons.tsx');

describe('memoized leaf components carry a theme/locale generation key', () => {
  it('ui generation key covers both theme mode and font locale', () => {
    expect(ui).toContain('const themeGen = () => `${getActiveThemeMode()}:${getActiveFontLocale()}`;');
  });

  it.each(['IconTile', 'ManualBadge', 'StatusPill', 'ProgressRing', 'ProgressBar', 'ShieldLogo'])(
    '%s is memoized behind a gen-passing wrapper',
    (name) => {
      expect(ui).toContain(`export function ${name}(`);
      expect(ui).toContain(`const ${name}Memo = React.memo(`);
      expect(ui).toContain(`<${name}Memo`);
      expect(ui).toContain('gen={themeGen()}');
    },
  );

  it('Icon is memoized and its gen covers the theme (default colour reads live C)', () => {
    expect(icons).toContain('export function Icon(props: IconProps)');
    expect(icons).toContain('const IconMemo = React.memo(');
    expect(icons).toContain('gen={getActiveThemeMode()}');
    // Default colour still resolved inside the memoized inner, so a
    // gen change re-evaluates it against the flipped palette.
    expect(icons).toContain('color = C.text');
  });

  it('StatusPill keeps its useTheme mode source and labels once', () => {
    expect(ui).toContain('const { mode } = useTheme();');
    // Label resolved once into `label`: localized for known status
    // codes, verbatim statusLabel() fallback for unknown enums.
    expect(ui).toContain('const label = !code ?');
    expect(ui).toContain('statusLabelI18n(lang, code)');
    expect(ui).toContain(': statusLabel(status);');
    expect(ui).not.toContain('statusLabel(status)}</Text>');
    expect(ui).not.toContain('statusLabelI18n(lang, code)}</Text>');
  });
});

describe('stable identities instead of per-render allocations', () => {
  it('gradients pass the readonly tuples directly (no [...GRAD] copies)', () => {
    expect(ui).not.toContain('[...GRAD]');
    expect(ui).not.toContain('[...GRAD_DANGER]');
    expect(ui).not.toContain('[...GRAD_HERO]');
    expect(ui).toContain('colors={off ? offColors : danger ? GRAD_DANGER : GRAD}');
    expect(ui).toContain('colors={GRAD_HERO}');
    expect(ui).toContain('const GRAD_START = { x: 0, y: 0 };');
    expect(ui).toContain('const GRAD_END = { x: 1, y: 1 };');
    expect(ui).not.toContain('start={{ x: 0, y: 0 }}');
  });

  it('disabled-button gradient is memoized on the theme colour value', () => {
    expect(ui).toContain('useMemo(() => [C.card2, C.card2] as const, [C.card2])');
  });

  it('icon a11y props and stroke presentation are module constants', () => {
    expect(icons).toContain('const DECORATIVE_A11Y = decorativeIconA11yProps(Platform.OS);');
    expect(icons).toContain('{...DECORATIVE_A11Y}');
    expect(icons).toContain("strokeLinecap: 'round'");
    expect(icons).toContain("strokeLinejoin: 'round'");
  });

  it('StyleSheet is cached per mode+locale, rebuilt only on flip', () => {
    expect(ui).toContain('styleCache.mode !== mode || styleCache.locale !== locale');
    expect(ui).toContain('sheet: makeStyles()');
  });
});

describe('hoisted styles keep exact pre-optimization values', () => {
  it('pressed/unpressed button states', () => {
    expect(ui).toMatch(/primaryPressablePressed: \{[^}]*opacity: 0\.92, transform: \[\{ scale: 0\.985 \}\]/);
    expect(ui).toMatch(/primaryPressableOff: \{[\s\S]*?shadowOpacity: 0,[\s\S]*?elevation: 0, borderRadius: R\.pill/);
    expect(ui).toContain("ghostPressed: { opacity: 0.75, backgroundColor: C.surfaceMuted }");
    expect(ui).toContain("ghostUnpressed: { opacity: 1, backgroundColor: C.card }");
    expect(ui).toContain("headerBackPressed: {");
    expect(ui).toMatch(/headerBackPressed: \{[^}]*opacity: 0\.8/);
  });

  it('manual badge, progress bar fill, ring text', () => {
    expect(ui).toMatch(/manualBadge: \{[^}]*backgroundColor: C\.amberBg/);
    expect(ui).toMatch(/manualBadgeText: \{[^}]*fontSize: 10\.5/);
    expect(ui).toContain('barFill: { height: 8, borderRadius: 4, backgroundColor: C.ok }');
    expect(ui).toMatch(/ringCount: \{[^}]*fontSize: 26/);
    expect(ui).toContain("ringMutedOnHero: { color: 'rgba(18,20,18,0.68)' }");
  });

  it('field/password styles (keystroke-frequency renders)', () => {
    expect(ui).toContain('inputMultiline: { minHeight: 84, paddingTop: 14');
    expect(ui).toContain('inputPassword: { paddingRight: 56 }');
    expect(ui).toMatch(/eyeBtn: \{[^}]*width: 48, height: 48/);
    expect(ui).toMatch(/ruleTextMet: \{[^}]*fontWeight: '700'/);
  });
});
