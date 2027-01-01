import { describe, expect, it } from 'vitest';
import { inspectionRefLabel } from './ui';
import { inspectionsPath } from './listFilters';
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

describe('fixed menus/modals inside .content', () => {
  it('pageIn fill mode does not retain a transform on .content', () => {
    // animation-fill-mode:both keeps the interpolated identity matrix on
    // .content forever, making it the containing block for fixed
    // descendants: the machines/QI ⋯ menus and every modal then position
    // relative to the (scrolled) content box instead of the viewport and
    // render off-screen once the page is scrolled. `backwards` still
    // applies the from-state during any delay but retains nothing after.
    const contentRule = cssSrc.split('\n').find((l) => l.startsWith('.content{')) ?? '';
    expect(contentRule).toContain('animation:pageIn .24s var(--ease) backwards');
    expect(contentRule).not.toContain('both');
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

describe('dashboard KPI window deep-link', () => {
  it('carries the created_from window so the list matches the KPI', () => {
    const from = '2026-12-20T18:30:00.000Z';
    expect(inspectionsPath('APPROVED', from))
      .toBe(`/inspections?status=APPROVED&created_from=${encodeURIComponent(from)}&kind=FPA`);
    expect(inspectionsPath(undefined, from))
      .toBe(`/inspections?created_from=${encodeURIComponent(from)}&kind=FPA`);
    expect(inspectionsPath('APPROVED')).toBe('/inspections?status=APPROVED&kind=FPA');
    expect(inspectionsPath()).toBe('/inspections?kind=FPA');
  });
});
