/** Obsidian Lime v2 factory-grade guards: lime restraint, no neon glow,
 * AA muted text, font/daylight token layers (honest, not wired fakes). */
import * as fs from 'fs';
import * as path from 'path';
import { C, DAYLIGHT, FONT, SHADOW, resolveTheme, statusColor } from '../src/theme';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
function walk(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]);
}
const uiFiles = [...walk(path.join(MOBILE, 'app')), ...walk(path.join(MOBILE, 'src'))]
  .filter((f) => f.endsWith('.tsx') || f.endsWith('.ts'));
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

describe('v2 tokens', () => {
  it('muted/neutral/white-card subtitle values + AA', () => {
    expect(C.bg).toBe('#121412');
    expect(C.muted).toBe('#B0B5B0');
    expect(C.neutralIcon).toBe('#A6ABA6');
    expect(C.hairline).toBe('rgba(255,255,255,0.12)');
    expect(C.onNestedMuted).toBe('#4A4F4A');
    expect(contrast(C.muted, C.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.muted, C.card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.neutralIcon, C.card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.onNestedMuted, '#FFFFFF')).toBeGreaterThanOrEqual(4.5);
  });
  it('bundled Inter/JetBrains/Noto fonts, zero CDN', () => {
    expect(FONT.heading).toBe('Inter_700Bold');
    expect(FONT.body).toBe('Inter_400Regular');
    expect(FONT.mono).toBe('JetBrainsMono_400Regular');
    expect(FONT.devanagari).toBe('NotoSansDevanagari_400Regular');
    // TTFs bundled locally + expo-font loader, non-blocking.
    const fs2 = require('fs'); const path2 = require('path');
    for (const f of ['Inter_400Regular.ttf','Inter_800ExtraBold.ttf','JetBrainsMono_700Bold.ttf','NotoSansDevanagari_700Bold.ttf'])
      expect(fs2.existsSync(path2.join(__dirname,'..','assets','fonts',f))).toBe(true);
    expect(read('src/lib/fonts.ts')).toContain('loadBundledFonts');
    expect(read('app/_layout.tsx')).toContain('loadBundledFonts()');
    const pkg = read('package.json');
    expect(pkg).toContain('"expo-font"');
    expect(pkg).not.toContain('@expo-google-fonts');
    for (const f of uiFiles) {
      expect(fs.readFileSync(f, 'utf8')).not.toMatch(/fonts\.googleapis|fonts\.gstatic/);
    }
  });
  it('daylight wired via ThemeProvider, obsidian stays default', () => {
    expect(resolveTheme('obsidian').bg).toBe(C.bg);
    expect(resolveTheme('daylight')).toBe(DAYLIGHT);
    expect(contrast(DAYLIGHT.text, DAYLIGHT.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(DAYLIGHT.muted, DAYLIGHT.card)).toBeGreaterThanOrEqual(4.5);
  });
});

describe('v2 lime restraint + glow removal', () => {
  it('no fuzzy neon glow: every shadowRadius <= 6, SHADOW tight', () => {
    expect(SHADOW.shadowRadius).toBeLessThanOrEqual(6);
    expect(SHADOW.elevation).toBeLessThanOrEqual(2);
    for (const f of uiFiles) {
      const src = fs.readFileSync(f, 'utf8');
      for (const m of src.matchAll(/shadowRadius:\s*(\d+)/g)) {
        expect(Number(m[1])).toBeLessThanOrEqual(6);
      }
      // No lime-coloured shadow (the neon glow) anywhere.
      expect(src).not.toMatch(/shadowColor:\s*C\.primary/);
    }
  });
  it('generic IconTile + ghost icons are neutral, refresh tint neutral', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui).toContain('bg = C.surfaceMuted, color = C.neutralIcon');
    for (const f of uiFiles) {
      expect(fs.readFileSync(f, 'utf8')).not.toContain('tintColor={C.primary}');
    }
  });
  it('Draft/OK never lime; zero counts calm, >0 amber', () => {
    expect(statusColor('DRAFT')).not.toBe(C.primary);
    expect(read('app/summary.tsx')).toContain('item.done ? C.okBg : C.amberBg');
    expect(read('app/(tabs)/index.tsx')).toContain('reviewCount ? C.amberBg : C.surfaceMuted');
    expect(read('app/(tabs)/pending.tsx')).toContain("openCount !== '0' ? C.amberBg : C.surfaceMuted");
  });
  it('hero vertical padding tightened to ~14', () => {
    for (const f of ['app/(tabs)/index.tsx', 'app/areas.tsx', 'app/grades.tsx',
      'app/summary.tsx', 'app/intelligence.tsx', 'app/shift-handover.tsx']) {
      expect(read(f)).toContain('paddingVertical: 14');
    }
  });
});
