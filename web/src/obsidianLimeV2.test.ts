import { describe, expect, it } from 'vitest';
import { chartPalette, effectiveTheme, parseTheme, storedTheme, THEME_KEY } from './theme';
import cssSrc from './styles.css?raw';
import dashCss from './pages/dashboard.css?raw';
import tvCss from './pages/shopFloorTv.css?raw';
import loginCss from './pages/login.css?raw';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import qiSrc from './pages/QualityIntelligence.tsx?raw';
import gradesSrc from './pages/Grades.tsx?raw';
import reviewSrc from './pages/ReviewQueue.tsx?raw';
import settingsSrc from './pages/Settings.tsx?raw';
import appSrc from './App.tsx?raw';
import fontsCss from './fonts.css?raw';

// Obsidian Lime v2 factory-grade guards: lime budget (hero + primary
// CTA + active nav), semantic status colours, flat canvas, local font
// stacks, daylight token layer with TV always dark.

const v2 = cssSrc.slice(cssSrc.indexOf('Obsidian Lime v2'));

describe('v2 tokens', () => {
  it('flat neutral canvas/cards, AA muted, neutral secondary + outline', () => {
    expect(v2).toContain('--canvas:#121412');
    expect(v2).toContain('--card:#1C1C1C');
    expect(v2).toContain('--muted:#B0B5B0');
    expect(v2).toContain('--secondary:#A6ABA6');
    expect(v2).toContain('--outline:rgba(255,255,255,.12)');
    expect(v2).toContain('.white-card .muted');
    expect(v2).toContain('color:#4A4F4A');
  });
  it('local font stacks only — no external fetch anywhere', () => {
    expect(v2).toContain("'Inter'");
    expect(v2).toContain("'JetBrains Mono'");
    // Bundled woff2 @font-face, local /fonts only.
    expect(fontsCss).toContain("@font-face{font-family:'Inter'");
    expect(fontsCss).toContain("url('/fonts/inter-latin-400-normal.woff2')");
    expect(fontsCss).not.toMatch(/https?:/);
    expect(v2).toContain("'Noto Sans Devanagari'");
    for (const src of [cssSrc, dashCss, tvCss, loginCss]) {
      // (strip comments: the header mentions the removed Google Fonts import)
      const code = src.replace(/\/\*[\s\S]*?\*\//g, '');
      expect(code).not.toMatch(/@import|fonts\.googleapis|fonts\.gstatic|url\(\s*['"]?https?:/);
    }
  });
  it('no fuzzy glows in v2 layer or page sheets', () => {
    // Scroll-shadow edge fades (table-wrap, <=1024) are functional, not glows.
    expect(v2.replace(/radial-gradient\(farthest-side[^)]*\),?/g, '')).not.toContain('radial-gradient');
    expect(v2).toContain('--shadow-sm:0 1px 2px');
    expect(dashCss).not.toMatch(/rgba\(220,255,0/);
    // Approved login design: one soft ambient lime radial + focus rings only.
    expect(loginCss.match(/radial-gradient/g)).toHaveLength(2);
    expect(loginCss).not.toMatch(/box-shadow:[^;]*rgba\(220,255,0,\.(?!35|3\))/);
  });
});

describe('lime restraint', () => {
  it('OK/Approved is green, never lime (charts, grades, pills)', () => {
    // Chart palette lives in theme.ts (daylight-aware); dark OK stays green.
    expect(chartPalette('obsidian').ok).toBe('#22C55E');
    expect(chartPalette('daylight').ok).toBe('#15803D');
    expect(dashboardSrc).toContain('chartPalette(useThemeName())');
    expect(dashboardSrc).not.toContain('#DCFF00');
    expect(qiSrc).not.toContain('#DCFF00');
    expect(gradesSrc).not.toContain('#DCFF00');
    expect(gradesSrc).toContain("A: { grad: '#14532D'");
    expect(gradesSrc).toContain("C: { grad: '#7F1D1D'");
    expect(dashCss).toContain('.dash-card .pill-ok .pill-dot{background:#4ADE80}');
  });
  it('secondary/info/Draft are neutral grey in the v2 layer', () => {
    expect(v2).toContain('.pill-info,.pill-muted,.pill-grad{background:rgba(255,255,255,.07)');
    expect(v2).toContain('.feed-dot.info,.feed-dot.muted{background:rgba(255,255,255,.07);color:var(--secondary)}');
    expect(v2).toContain('.empty-icon{background:rgba(255,255,255,.07);color:var(--secondary)');
    expect(v2).toContain('.tag{background:transparent;color:var(--muted);border:1px solid var(--outline)}');
    expect(v2).toContain('.banner-info{background:var(--card)');
    expect(v2).toContain('.tab.active{background:#fff;color:#121412');
  });
  it('repeated row actions are neutral, not a lime CTA per row', () => {
    expect(reviewSrc).toContain('btn btn-sm btn-white');
    expect(reviewSrc).not.toContain('btn-primary');
  });
  it('TV approved wallboard: lime brand/chip/inspecting, live green outline', () => {
    // Approved shop_floor_tv_improved design supersedes lime restraint
    // on the TV only: lime logo/first-pass/active chip/inspecting,
    // LIVE stays semantic green, total stays white.
    expect(tvCss).toContain('#DCFF00');
    expect(tvCss).toContain('.tv-conn-live{color:#4ADE80');
    expect(tvCss).toContain('.tv-count.total b{color:#fff}');
    expect(tvCss).toContain('.tv-chip.active{background:#DCFF00');
    expect(tvCss).toContain('border-color:rgba(220,255,0,.68)');
  });
  it('hero is the one lime surface on the dashboard', () => {
    expect(dashCss).toContain('.dash-hero{background:#DCFF00');
    expect(dashCss.match(/#DCFF00/g)).toHaveLength(1);
    expect(dashCss).toContain('color:#4A4F4A'); // white subcard subtitle
    expect(dashCss).toContain('padding:18px 20px 16px'); // tightened hero
  });
});

describe('daylight theme', () => {
  it('parses/persists per device, defaults to obsidian', () => {
    expect(parseTheme('daylight')).toBe('daylight');
    expect(parseTheme('obsidian')).toBe('obsidian');
    expect(parseTheme(null)).toBe('obsidian');
    expect(parseTheme('garbage')).toBe('obsidian');
    expect(THEME_KEY).toBe('fpa-theme');
    expect(storedTheme({ getItem: () => 'daylight' })).toBe('daylight');
    expect(storedTheme({ getItem: () => { throw new Error('blocked'); } })).toBe('obsidian');
  });
  it('TV wallboard always stays obsidian', () => {
    expect(effectiveTheme('/tv', 'daylight')).toBe('obsidian');
    expect(effectiveTheme('/dashboard', 'daylight')).toBe('daylight');
    expect(effectiveTheme('/settings', 'obsidian')).toBe('obsidian');
  });
  it('daylight tokens + shell-scoped overrides exist; toggle in Settings', () => {
    expect(v2).toContain(':root[data-theme="daylight"]');
    expect(v2).toContain('--canvas:#F2F3F1');
    expect(v2).toContain(':root[data-theme="daylight"] .shell .dash-card');
    // daylight rules never target the TV board
    expect(v2).not.toMatch(/data-theme="daylight"\] \.tv/);
    expect(settingsSrc).toContain('AppearanceCard');
    expect(settingsSrc).toContain('Daylight (bright areas)');
    expect(settingsSrc).toContain('saveTheme');
  });
  it('shell topbar toggle reaches roles without settings:read', () => {
    // Inspector/QE have no Settings route; daylight must not be
    // gated behind it. The shell toggle is permission-free.
    expect(appSrc).toContain("saveTheme(theme === 'daylight' ? 'obsidian' : 'daylight')");
    expect(appSrc).toContain('Switch to Daylight (bright areas)');
    expect(appSrc).toContain("name={theme === 'daylight' ? 'moon' : 'sun'}");
  });
});
