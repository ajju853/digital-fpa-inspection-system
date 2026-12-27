/** Scope 6+7: responsive matrix tokens, Obsidian/Daylight contrast,
 * offline bundled fonts incl. Hindi/Marathi (Devanagari) rendering. */
jest.mock('react-native', () => ({ useWindowDimensions: () => ({ width: 390, height: 844, fontScale: 1 }) }));
jest.mock('react-native-safe-area-context', () => ({ useSafeAreaInsets: () => ({ top: 0, bottom: 0, left: 0, right: 0 }) }));
jest.mock('../src/lib/api', () => ({ api: jest.fn() }));

import * as fs from 'fs';
import * as path from 'path';
import {
  C, DAYLIGHT, FONT, FONT_DEVANAGARI, FONT_EN, OBSIDIAN,
  applyLocaleFonts, applyThemeMode, getActiveFontLocale,
} from '../src/theme';
import { computeLayout, tabBarContentInset } from '../src/lib/layout';
import { categoryMeta, severityMeta } from '../src/lib/intelligence';

function lum(hex: string): number {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
const contrast = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};

describe('responsive matrix (320/360/390/412/768/landscape)', () => {
  it.each([
    [320, 568], [360, 800], [390, 844], [412, 915], [768, 1024], [844, 390],
  ])('%sx%s: gutter + tab inset leave usable content width', (w, h) => {
    const l = computeLayout(w, h);
    expect(w - l.gutter * 2).toBeGreaterThanOrEqual(296);
    expect(l.tabLabelFontSize).toBeGreaterThanOrEqual(9);
    expect(tabBarContentInset(0, l)).toBe(l.isShortHeight ? 106 : 120);
    expect(l.contentMaxWidth).toBeLessThanOrEqual(760);
  });
  it('landscape phone is short-height, tablet is not narrow', () => {
    expect(computeLayout(844, 390).isLandscape).toBe(true);
    expect(computeLayout(768, 1024).isTablet).toBe(true);
    expect(computeLayout(320, 568).isNarrow).toBe(true);
  });
});

describe('theme contrast — lime is fill-only, never text on light', () => {
  afterEach(() => { applyThemeMode('obsidian'); applyLocaleFonts('en'); });
  it.each([['obsidian', OBSIDIAN], ['daylight', DAYLIGHT]] as const)(
    '%s: text/muted/status-text pairs meet WCAG AA 4.5:1', (_name, P) => {
      for (const bg of [P.bg, P.card]) {
        expect(contrast(P.text, bg)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(P.muted, bg)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(P.faint, bg)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(P.primaryDeep, bg)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(P.accentText, bg)).toBeGreaterThanOrEqual(4.5);
      }
      expect(contrast(P.onPrimary, P.primary)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.onNg, P.ng)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.okDark, P.okBg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.ngDark, P.ngBg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.amberDark, P.amberBg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.orangeDark, P.orangeBg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.onNested, P.nested)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(P.onNestedMuted, P.nested)).toBeGreaterThanOrEqual(4.5);
    });
  it('daylight accent/primaryDeep are not acid-lime', () => {
    expect(DAYLIGHT.accentText).not.toBe('#DCFF00');
    expect(DAYLIGHT.primaryDeep).not.toBe('#DCFF00');
    expect(contrast('#DCFF00', '#FFFFFF')).toBeLessThan(1.2); // why it is banned as text
  });
  it('intelligence meta follows the live theme (not import-time capture)', () => {
    applyThemeMode('obsidian');
    expect(severityMeta('HIGH')).toMatchObject({ bg: OBSIDIAN.orangeBg, textColor: OBSIDIAN.orangeDark });
    expect(categoryMeta('GOOD')).toMatchObject({ bg: OBSIDIAN.okBg, textColor: OBSIDIAN.teal });
    applyThemeMode('daylight');
    expect(severityMeta('HIGH')).toMatchObject({ bg: DAYLIGHT.orangeBg, textColor: DAYLIGHT.orangeDark });
    expect(severityMeta('LOW')).toMatchObject({ bg: DAYLIGHT.surfaceMuted, textColor: DAYLIGHT.sky });
    for (const m of [severityMeta('CRITICAL'), severityMeta('HIGH'), severityMeta('MEDIUM'),
      severityMeta('LOW'), categoryMeta('EXCELLENT'), categoryMeta('GOOD'),
      categoryMeta('NEEDS_ATTENTION'), categoryMeta('POOR'), categoryMeta('CRITICAL')]) {
      expect(contrast(m.textColor, m.bg)).toBeGreaterThanOrEqual(4.5);
    }
    expect(C.bg).toBe(DAYLIGHT.bg);
  });
});

describe('offline fonts — hi/mr render in bundled Devanagari', () => {
  afterEach(() => applyLocaleFonts('en'));
  it('en uses Inter, hi/mr swap every UI weight to Noto Sans Devanagari', () => {
    applyLocaleFonts('en');
    expect(FONT).toMatchObject(FONT_EN);
    for (const loc of ['hi', 'mr'] as const) {
      applyLocaleFonts(loc);
      expect(getActiveFontLocale()).toBe(loc);
      expect(FONT.body).toBe('NotoSansDevanagari_400Regular');
      expect(FONT.semibold).toBe('NotoSansDevanagari_600SemiBold');
      expect(FONT.heading).toBe('NotoSansDevanagari_700Bold');
      expect(FONT.extrabold).toBe('NotoSansDevanagari_700Bold');
      expect(FONT.mono).toBe('JetBrainsMono_400Regular'); // IDs stay mono
    }
    applyLocaleFonts('junk');
    expect(FONT.body).toBe('Inter_400Regular');
    expect(Object.keys(FONT_DEVANAGARI).sort()).toEqual(Object.keys(FONT_EN).sort());
  });
  it('every bundled family has its TTF on disk (zero CDN)', () => {
    const dir = path.join(__dirname, '..', 'assets', 'fonts');
    const families = new Set([...Object.values(FONT_EN), ...Object.values(FONT_DEVANAGARI)]);
    for (const fam of families) {
      expect(fs.existsSync(path.join(dir, `${fam}.ttf`))).toBe(true);
    }
    const fontsTs = fs.readFileSync(path.join(__dirname, '..', 'src', 'lib', 'fonts.ts'), 'utf8');
    expect(fontsTs).not.toMatch(/https?:|googleapis|gstatic/);
  });
  it('no screen hardcodes a font family (locale swap must reach all text)', () => {
    const offenders: string[] = [];
    const walk = (dir: string) => {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (/\.tsx$/.test(e.name) && /'(Inter|JetBrainsMono|NotoSansDevanagari)_\w+'/.test(fs.readFileSync(p, 'utf8'))) {
          offenders.push(p);
        }
      }
    };
    walk(path.join(__dirname, '..', 'app'));
    walk(path.join(__dirname, '..', 'src', 'components'));
    expect(offenders).toEqual([]);
  });
});
