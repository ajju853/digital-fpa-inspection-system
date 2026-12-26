import { describe, expect, it } from 'vitest';
import { inspectionRefLabel } from './ui';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import qiSrc from './pages/QualityIntelligence.tsx?raw';
import usersSrc from './pages/Users.tsx?raw';
import cssSrc from './styles.css?raw';

// Regression guards for the 2026-12-26 web fix batch (static-source
// assertions, same approach as ui-audit.test.ts — no DOM available).

describe('dashboard outcome donut centre label', () => {
  it("reads '% APPROVED of decided', not a bare % APPROVED", () => {
    expect(dashboardSrc).toContain('>APPROVED</div>');
    expect(dashboardSrc).toContain('>of decided</div>');
  });
  it('trend is zero-filled through today over an IST calendar window', () => {
    expect(dashboardSrc).toContain('fillTrendDays(d.trend');
    expect(dashboardSrc).toContain('istWindowStartISO');
  });
});

describe('Quality Intelligence overflow guard (1316px viewport)', () => {
  it('grid/flex children may shrink below min-content width', () => {
    expect(cssSrc).toContain('.grid-main>*,.grid-2>*,.grid-3>*,.stack,.card,.content{min-width:0}');
    expect(cssSrc).toContain('.table-wrap{max-width:100%}');
  });
  it('two-column main grid collapses before it can overflow', () => {
    expect(cssSrc).toContain('@media(max-width:1400px){.grid-main{grid-template-columns:1fr}}');
  });
  it('shows the health disclaimer exactly once', () => {
    expect(qiSrc.match(/HEALTH_DISCLAIMER/g)).toHaveLength(2); // import + one render
    expect(qiSrc).not.toContain('health.data!.disclaimer');
  });
});

describe('users page raw permissions', () => {
  it('does not render raw permission strings or counts', () => {
    expect(usersSrc).not.toContain('permissions.map');
    expect(usersSrc).not.toContain('permissions.length');
  });
});

describe('draft reference label (machine + part, never UUID)', () => {
  it('prefers the inspection number once assigned', () => {
    expect(inspectionRefLabel({ inspection_number: 'FPA-0001', machine_code: 'M-01', part_number: 'P-9' }))
      .toBe('FPA-0001');
  });
  it('shows machine + part for drafts without a number', () => {
    expect(inspectionRefLabel({ inspection_number: null, machine_code: 'M-01', part_number: 'P-9', status: 'DRAFT' }))
      .toBe('M-01 · P-9');
    expect(inspectionRefLabel({ inspection_number: null, machine_code: 'M-01', status: 'DRAFT' }))
      .toBe('M-01');
    expect(inspectionRefLabel({ inspection_number: null, status: 'DRAFT' })).toBe('Draft inspection');
  });
});
