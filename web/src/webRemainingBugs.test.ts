import { describe, expect, it } from 'vitest';
import cssSrc from './styles.css?raw';
import dashCss from './pages/dashboard.css?raw';
import templatesSrc from './pages/Templates.tsx?raw';
import reportsSrc from './pages/Reports.tsx?raw';
import goldenSrc from './pages/GoldenSamples.tsx?raw';
import gaugesSrc from './pages/Gauges.tsx?raw';
import { auditActionTone } from './auditUi';

// Scope H remaining-bug guards (verified live at 1440/768/390).
const h = cssSrc.slice(cssSrc.indexOf('Scope H — remaining-bug sweep'));

describe('remaining web bugs (scope H)', () => {
  it('sign out is red at rest and in the confirm modal', () => {
    expect(h).toContain('.signout-btn{color:#FF8A80');
    expect(h).toContain('.signout-actions .btn-signout-confirm{background:#D92D20;color:#fff');
  });

  it('template toggles show ON/OFF text and a green ON track; criteria wraps and grows', () => {
    expect(templatesSrc).toContain("c.is_enabled ? 'ON' : 'OFF'");
    expect(templatesSrc).toContain("c.is_required ? 'ON' : 'OFF'");
    expect(templatesSrc).toContain("c.photo_required ? 'ON' : 'OFF'");
    expect(h).toContain('.switch input:checked + i{background:#16A34A}');
    expect(templatesSrc).toContain('<textarea id={`cp-criteria-${i}`}');
    expect(h).toContain('textarea[id^="cp-criteria-"]');
    expect(h).toContain('field-sizing:content');
  });

  it('sidebar footer stays pinned (dvh) and Ctrl-K hides on any touch device', () => {
    expect(h).toContain('.sidebar{height:100dvh}');
    expect(h).toContain('@media(hover:none) and (pointer:coarse)');
    expect(h).toContain('.cmdk-kbd{display:none!important}');
  });

  it('reports grid tiles 10 cards evenly with equal-height rows', () => {
    expect(h).toContain('.reports-grid{grid-auto-rows:1fr}');
    expect(h).toContain('@media(min-width:1240px){.reports-grid{grid-template-columns:repeat(5,minmax(0,1fr))}}');
    expect(h).toContain('@media(min-width:641px) and (max-width:1239px){.reports-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}');
    expect(reportsSrc).not.toContain('auto-fill,minmax(min(230px');
  });

  it('KPI label/value/sub never wrap', () => {
    expect(h).toContain('.kpi-label,.kpi-value,.kpi-sub{white-space:nowrap');
    expect(dashCss).toContain('.dash-subcard-sub{white-space:nowrap');
    expect(dashCss).toContain('.dash-subcard-label{white-space:nowrap');
  });

  it('every date input carries a DD/MM/YYYY hint', () => {
    expect(goldenSrc.match(/DD\/MM\/YYYY/g)).toHaveLength(2);
    expect(gaugesSrc.match(/DD\/MM\/YYYY/g)).toHaveLength(4);
  });

  it('failed audit actions are red-toned', () => {
    for (const a of ['AUTH_LOGIN_FAILED', 'REPORT_EXPORT_FAILED', 'LOGIN_DENIED',
      'AUTH_LOCKED_OUT', 'TOKEN_INVALID', 'PHOTO_UPLOAD_ERROR']) {
      expect(auditActionTone(a)).toBe('ng');
    }
    expect(auditActionTone('INSPECTION_APPROVED')).toBe('tag');
    expect(h).toContain('.pill-ng{background:rgba(255,59,48,.24)');
  });
});
