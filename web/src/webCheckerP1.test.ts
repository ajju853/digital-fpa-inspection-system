import { describe, expect, it } from 'vitest';
import cssSrc from './styles.css?raw';
import loginCss from './pages/login.css?raw';
import appSrc from './App.tsx?raw';
import templatesSrc from './pages/Templates.tsx?raw';
import gaugesSrc from './pages/Gauges.tsx?raw';
import triggersSrc from './pages/FpaTriggersTab.tsx?raw';
import qiSrc from './pages/QualityIntelligence.tsx?raw';
import dashSrc from './pages/Dashboard.tsx?raw';
import { chartPalette } from './theme';
import { scoreColor } from './intelligence';

// Checker P1 guards: daylight visibility, scroll reset, QI clip,
// templates sticky/default, gauges false-zero, trigger dropdown
// states, error boundary.
const i = cssSrc.slice(cssSrc.indexOf('Scope I — checker P1 sweep'));

describe('checker P1 web fixes', () => {
  it('daylight toasts are ink-on-white outside .shell, with semantic icons', () => {
    expect(i).toContain(':root[data-theme="daylight"] .toast{background:#fff;color:#121412');
    expect(i).toContain(':root[data-theme="daylight"] .toast-error svg{color:#B4232A}');
    expect(i).toContain(':root[data-theme="daylight"] .toast-success svg{color:#15803D}');
    expect(i).not.toContain('[data-theme="daylight"] .shell .toast');
  });

  it('login notice/error on the white card are AA dark-on-tint', () => {
    expect(loginCss).toContain('.login-card-white .login-notice{background:#DFF3E7;color:#045C36');
    expect(loginCss).toContain('.login-card-white .login-error{background:#FDE7E8;color:#8F1D22');
  });

  it('semantic tokens, field errors, live pill and spinners get daylight values', () => {
    expect(i).toContain('--ok:#166534');
    expect(i).toContain('--ng:#B4232A');
    expect(i).toContain('--warn:#92400E');
    expect(i).toContain('.shell .field .err');
    expect(i).toContain('.shell .live-pill-down{background:#FBF0DA');
    expect(i).toContain(':root[data-theme="daylight"] .center-load .spinner');
    expect(i).toContain('.shell .btn-ng .spinner');
  });

  it('chart/KPI daylight palette darkens pale series, semantics unchanged', () => {
    const day = chartPalette('daylight');
    const dark = chartPalette('obsidian');
    expect(day.warn).toBe('#B45309');
    expect(day.primary).toBe('#121412');
    expect(day.axis).toBe('#4A4F4A');
    expect(day.ok).toBe('#15803D');
    expect(day.ng).toBe('#D92D20');
    expect(dark.warn).toBe('#FBBF24');
    expect(dark.primary).toBe('#EDEDED');
    expect(dashSrc).toContain('chartPalette(useThemeName())');
    expect(qiSrc).toContain('chartPalette(theme)');
    expect(qiSrc).toContain("color={daylight ? '#92400E' : '#FBBF24'}");
    expect(scoreColor(65, true)).toBe('#B45309');
    expect(scoreColor(65)).toBe('#FBBF24');
    expect(scoreColor(30, true)).toBe('#D92D20');
  });

  it('route change scrolls to top and render errors hit a boundary', () => {
    expect(appSrc).toContain('window.scrollTo(0, 0)');
    expect(appSrc).toContain('<ScrollToTop />');
    expect(appSrc).toContain('class ErrorBoundary extends Component');
    expect(appSrc).toContain('<ErrorBoundary key={location.pathname}>');
    expect(appSrc).toContain('This page hit a problem');
  });

  it('QI alerts table is full-width and grid tracks can shrink', () => {
    expect(qiSrc).toContain('Alerts table is full-width');
    expect(i).toContain('.grid-main{grid-template-columns:minmax(0,2fr) minmax(0,1fr)}');
  });

  it('templates default to GLOBAL-FPA, right rail + save bar stick', () => {
    expect(templatesSrc).toContain("list.find((t) => t.code === 'GLOBAL-FPA')");
    expect(templatesSrc).toContain('className="stack templates-side"');
    expect(templatesSrc).toContain('className="templates-savebar"');
    expect(i).toContain('.templates-side{position:sticky');
    expect(i).toContain('.templates-savebar{position:sticky;bottom:12px');
  });

  it('gauges expired count is unknown-not-zero and role-independent', () => {
    expect(gaugesSrc).toContain("status: 'EXPIRED', page_size: 1");
    expect(gaugesSrc).toContain('const expiredCount = expiredTotal.data?.total ?? null');
    expect(gaugesSrc).toContain('Do not assume zero expired gauges');
    expect(gaugesSrc).toContain('Checking for expired gauges');
    expect(gaugesSrc).not.toContain('expiredTotal.data?.total ?? 0');
  });

  it('trigger dropdowns expose loading/error/empty states with retry', () => {
    expect(triggersSrc).toContain("'Loading machines…'");
    expect(triggersSrc).toContain("'Machines could not be loaded'");
    expect(triggersSrc).toContain("'No active machines available'");
    expect(triggersSrc).toContain("'Loading parts…'");
    expect(triggersSrc).toContain('machinesQ.refetch()');
    expect(triggersSrc).toContain('partsQ.refetch()');
    expect(triggersSrc).toContain("warning?.has_warning ? 'alertTriangle' : 'check'");
  });
});
