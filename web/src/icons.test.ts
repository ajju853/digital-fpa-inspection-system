import { describe, expect, it } from 'vitest';
import { areaIcon, ICON_NAMES, iconStrokeWidth } from './ui';
import { NAV } from './permissions';
import uiSrc from './ui.tsx?raw';
import cssSrc from './styles.css?raw';
import tvSrc from './pages/ShopFloorTv.tsx?raw';
import loginSrc from './pages/Login.tsx?raw';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import qiSrc from './pages/QualityIntelligence.tsx?raw';

// Professional Icon System v1.0 guards (web): one 24x24 monoline family,
// distinct area glyphs, no overloaded factory/award/zap, no raw Unicode
// glyphs, tonal tiles instead of neon circles.

describe('unified icon registry', () => {
  it('has the full semantic key set incl. custom moulding press', () => {
    for (const key of ['dashboard', 'tv', 'review', 'inspections', 'machine',
      'part', 'goldenSample', 'template', 'grade', 'report', 'gauge',
      'intelligence', 'alerts', 'settings', 'audit', 'moulding', 'assembly',
      'firewall', 'area', 'barcode', 'handover', 'change4m', 'analytics',
      'send', 'arrowUpRight', 'alertTriangle', 'checkCircle', 'xCircle']) {
      expect(ICON_NAMES).toContain(key);
    }
    expect(ICON_NAMES.length).toBeGreaterThanOrEqual(56);
  });
  it('retires overloaded cartoon keys', () => {
    for (const dead of ['factory', 'award', 'zap', 'grid', 'clipboard',
      'box', 'list', 'layers', 'chart', 'scroll', 'gear', 'bell', 'alert',
      'refresh', 'chevR', 'chevL', 'dots']) {
      expect(ICON_NAMES).not.toContain(dead);
    }
  });
  it('optical stroke hierarchy 1.6 / 1.75 / 1.6 on a 24x24 grid', () => {
    expect(iconStrokeWidth(14)).toBe(1.6);
    expect(iconStrokeWidth(16)).toBe(1.6);
    expect(iconStrokeWidth(18)).toBe(1.75);
    expect(iconStrokeWidth(24)).toBe(1.75);
    expect(iconStrokeWidth(30)).toBe(1.6);
    expect(uiSrc).toContain('viewBox="0 0 24 24"');
    expect(uiSrc).toContain('strokeLinecap="round"');
  });
});

describe('areaIcon', () => {
  it('matches backend code first, then name, with building fallback', () => {
    expect(areaIcon({ code: 'MLD' })).toBe('moulding');
    expect(areaIcon({ name: 'Moulding' })).toBe('moulding');
    expect(areaIcon({ code: 'ASM' })).toBe('assembly');
    expect(areaIcon({ name: 'Assembly – Online Inspection' })).toBe('assembly');
    expect(areaIcon({ code: 'FWL' })).toBe('firewall');
    expect(areaIcon({ name: 'Firewall Inspection' })).toBe('firewall');
    expect(areaIcon({ code: 'XYZ', name: 'Stores' })).toBe('area');
    expect(areaIcon({})).toBe('area');
  });
  it('three zones never share a glyph', () => {
    const glyphs = [areaIcon({ code: 'MLD' }), areaIcon({ code: 'ASM' }),
      areaIcon({ code: 'FWL' })];
    expect(new Set(glyphs).size).toBe(3);
  });
});

describe('sidebar semantics (all 26 items)', () => {
  it('every nav icon is a distinct registered key', () => {
    expect(NAV).toHaveLength(26); // + SOP Vault (slice C: guard-admitted roles could not reach it)
    const icons = NAV.map((n) => n.icon);
    expect(new Set(icons).size).toBe(26);
    for (const icon of icons) expect(ICON_NAMES).toContain(icon);
  });
  it('fixed metaphors: tv/machine/goldenSample/gauge/intelligence', () => {
    const byLabel = Object.fromEntries(NAV.map((n) => [n.label, n.icon]));
    expect(byLabel['Shop Floor TV']).toBe('tv');
    expect(byLabel.Machines).toBe('machine');
    expect(byLabel['Golden Samples']).toBe('goldenSample');
    expect(byLabel['Gauge Calibration']).toBe('gauge');
    expect(byLabel['Quality Intelligence']).toBe('intelligence');
    expect(byLabel.Reports).toBe('report');
    expect(byLabel['Audit Logs']).toBe('audit');
    expect(byLabel.Containment).toBe('shield');
    expect(byLabel['NCR / 8D CAPA']).toBe('clipboardList');
    expect(byLabel.Patrol).toBe('clock');
    expect(byLabel.Changeover).toBe('change4m');
    expect(byLabel['Supplier Reports']).toBe('analytics');
  });
});

describe('raw glyph + ad-hoc SVG cleanup', () => {
  const raw = /[⚠✓✕●→←↑↓⚡]/;
  it('TV, Login, Dashboard, Intelligence render icons, not glyphs', () => {
    for (const src of [tvSrc, loginSrc, dashboardSrc, qiSrc]) {
      expect(src).not.toMatch(raw);
    }
    expect(tvSrc).toContain('name="alertTriangle"');
    expect(loginSrc).toContain('name="check" size={15}');
    expect(dashboardSrc).toContain('name="arrowUpRight"');
    expect(dashboardSrc).not.toContain('strokeWidth="2.4"');
    expect(qiSrc).toContain("'handover'");
    expect(qiSrc).toContain("'change4m'");
    expect(qiSrc).toContain("'machine'");
  });
  it('submitted status uses send, never a lightning bolt', () => {
    expect(uiSrc).toContain("icon: 'send'");
    expect(uiSrc).not.toContain("'zap'");
  });
});

describe('tonal tiles, no neon circles', () => {
  it('icon tile tokens for dark + daylight', () => {
    expect(cssSrc).toContain('.icon-tile{');
    expect(cssSrc).toContain('background:#1C201D');
    expect(cssSrc).toContain('inset 0 0 0 1px #2C332E');
    expect(cssSrc).toContain('background:#F0F2EE;color:#141715');
    expect(cssSrc).toContain('inset 0 0 0 1px #DCE1DA');
    expect(cssSrc).toContain('.btn-arrow-circle{border-radius:10px}');
  });
  it('pill check/x are SVG masks, not Unicode content', () => {
    expect(cssSrc).not.toContain("content:'✓'");
    expect(cssSrc).not.toContain("content:'✕'");
    expect(cssSrc).toContain('.pill-ok::before');
    expect(cssSrc).toContain('mask-image:url("data:image/svg+xml');
  });
});
