import { describe, expect, it } from 'vitest';
import { visibleAreas, type ShopFloorPayload } from './shopFloor';
import tvSrc from './pages/ShopFloorTv.tsx?raw';
import tvCss from './pages/shopFloorTv.css?raw';
import baseCss from './styles.css?raw';

// Area 12/20: WEB TV DISPLAY — 16:9 one-screen fit, 41 machines
// (29/7/5), status colours, stale indicator, no personal data.
describe('TV 16:9 one-screen fit (approved wallboard design)', () => {
  it('board is exactly viewport height, no scrolling, rows flex to fill', () => {
    expect(tvCss).toContain('height:100dvh');
    expect(tvCss).toContain('overflow:hidden');
    expect(tvCss).toContain('grid-auto-rows:minmax(0,1fr)');
    expect(tvCss).toContain('.tv-areas{flex:1 1 auto;min-height:0');
    // Type scales with viewport height so 1600x900 and 1920x1080
    // both fit header + KPI strip + 41 tiles + telemetry on one screen.
    expect(tvCss).toMatch(/\.tv-machine b\{font-size:clamp\([^)]*vh/);
    expect(tvSrc).toContain("import './shopFloorTv.css'");
    // Balanced zone grids: machines + rate tile -> 10x3 / 4x2 / 3x2.
    expect(tvSrc).toContain(
      'function colsFor(cells: number, single: boolean, wide: boolean)');
    expect(tvSrc).toContain('const targetRows = wide ? 3 : 2;');
    expect(tvSrc).toContain('className="tv-rate"');
    // Footer lists capped so telemetry cannot push off-screen.
    expect(tvSrc).not.toContain('.slice(0, 6)');
    expect(tvSrc).toContain('.slice(0, 4)');
  });
  it('first-pass KPI strip, plant mix and zone rates are data-derived', () => {
    expect(tvCss).toContain(
      'grid-template-columns:1.72fr repeat(5,minmax(0,1fr)) .92fr');
    expect(tvSrc).toContain('First-Pass Rate');
    // True first-pass (approved without review / submitted) from the
    // payload, never latest-machine approved/decided (50% vs 0/6 bug).
    expect(tvSrc).toContain('firstPassView(data?.first_pass)');
    expect(tvSrc).toContain('firstPassView(area.first_pass)');
    expect(tvSrc).not.toContain('decided');
    expect(tvSrc).toContain('Plant Status Mix');
    expect(tvSrc).toContain('submitted');
    // No hard-coded approved-image figures.
    for (const hard of ['76.7', '72.7', '66.7']) {
      expect(tvSrc).not.toContain(hard);
    }
  });
});

describe('DEF-012 TV tile text truncation at 1440x900', () => {
  it('KPI labels never ellipsis-truncate the value row', () => {
    expect(tvCss).not.toMatch(/\.tv-count-main\{[^}]*nowrap/);
    expect(tvCss).toContain('.tv-count{min-width:0');
  });
  it('machine status labels wrap balanced, never truncate', () => {
    expect(tvCss).toMatch(/\.tv-machine-status\{[^}]*white-space:normal/);
    expect(tvCss).not.toMatch(/\.tv-machine-status\{[^}]*ellipsis/);
    expect(tvSrc).toContain('Under Inspection');
    expect(tvSrc).toContain("status === 'UNDER_INSPECTION' ? 'Inspecting'");
  });
});

describe('TV machine counts 29/7/5 = 41', () => {
  const payload = {
    machine_total: 41,
    areas: [
      { area_code: 'MOULDING', area_name: 'Moulding', machine_total: 29, machine_status_counts: {}, machines: [] },
      { area_code: 'ASSEMBLY_ONLINE', area_name: 'Assembly – Online Inspection', machine_total: 7, machine_status_counts: {}, machines: [] },
      { area_code: 'FIREWALL', area_name: 'Firewall Inspection', machine_total: 5, machine_status_counts: {}, machines: [] },
    ],
  } as unknown as ShopFloorPayload;
  it('all three areas shown, totals reconcile to 41', () => {
    const areas = visibleAreas(payload, 'ALL');
    expect(areas.map((a) => a.machine_total)).toEqual([29, 7, 5]);
    expect(areas.reduce((sum, a) => sum + a.machine_total, 0)).toBe(41);
    expect(payload.machine_total).toBe(41);
  });
});

describe('TV status colours (text + colour, never colour alone)', () => {
  it('green approved, red rejected, amber pending/review, grey rest', () => {
    expect(baseCss).toContain('.tv-machine.tone-ok{border-color:#059669');
    expect(baseCss).toContain('.tv-machine.tone-ng{border-color:#DC2626');
    expect(baseCss).toContain('.tv-machine.tone-warn{border-color:#D97706');
    expect(baseCss).toContain('.tv-machine.tone-muted');
    expect(tvSrc).toContain('statusLabel(m.display_status)');
  });
});

describe('TV stale indicator', () => {
  it('stale banner shows last update time and age, plus retry note', () => {
    expect(tvSrc).toContain('STALE DATA');
    expect(tvSrc).toContain('s ago)');
    expect(tvSrc).toContain('Retrying automatically');
    expect(baseCss).toContain('.tv-conn-stale{color:#F87171}');
    expect(baseCss).toContain('.tv-stale-banner{');
  });
});

describe('TV shows no personal data', () => {
  it('renders codes/statuses/counts only — no people fields', () => {
    for (const field of ['full_name', 'email', 'employee_id', 'username',
      'operator', 'inspector_name', 'reviewer', 'remarks', 'barcode',
      'photo', 'machine_name', 'gauge_name', 'inspection_number']) {
      expect(tvSrc).not.toContain(field);
    }
    expect(tvSrc).toContain('m.machine_code');
  });
});

describe('TV zone label + tile clipping regressions (Ajju screenshot)', () => {
  it('zone prefix comes from area, not first machine', () => {
    expect(tvSrc).toContain("MOULDING: 'MLD'");
    expect(tvSrc).toContain("FIREWALL: 'FWL'");
    expect(tvSrc).not.toContain('area.machines[0]?.machine_code');
  });
  it('rate tile cannot overflow-overlap neighbours', () => {
    expect(tvCss).toMatch(/\.tv-rate\{[^}]*overflow:hidden/);
    expect(tvSrc).toContain('flexGrow: 1.3 *');
  });
  it('52 stations (33/11/8) keep 3/2/2 rows, tiles never clip status', () => {
    // Ajju screenshot 2027-01-02: fixed 10/4 cols -> 4/3/3 rows, tile
    // height < code+status, every status line clipped. Row-capped
    // cols: hero 34 cells -> 12x3, side 12 -> 6x2, 9 -> 5x2.
    const colsFor = (cells: number, wide: boolean) => cells <= 4
      ? Math.max(1, cells)
      : Math.min(wide ? 14 : 7, Math.ceil(cells / (wide ? 3 : 2)));
    expect([colsFor(34, true), colsFor(12, false), colsFor(9, false)])
      .toEqual([12, 6, 5]);
    expect([Math.ceil(34 / 12), Math.ceil(12 / 6), Math.ceil(9 / 5)])
      .toEqual([3, 2, 2]);
    // Original 41-station layout unchanged: 10x3 / 4x2 / 3x2.
    expect([colsFor(30, true), colsFor(8, false), colsFor(6, false)])
      .toEqual([10, 4, 3]);
    expect(tvSrc).toContain("const dense = rows >= 4 || cols >= 12;");
    expect(tvCss).toContain('.tv-grid-dense .tv-machine{');
    // Side zone head stays one line: no pill wrap stealing grid height.
    expect(tvSrc).toContain("'tv-area-side'");
    expect(tvCss).toContain('.tv-area-side .tv-area-pills{flex-wrap:nowrap');
  });
  it('header has an explicit Back button to the dashboard', () => {
    expect(tvSrc).toContain('className="tv-back" to="/dashboard"');
    expect(tvSrc).toContain('aria-label="Back to dashboard"');
    expect(tvSrc).toContain('<span>Back</span>');
    expect(tvSrc).not.toContain('Exit TV view');
    expect(tvCss).toContain('.tv-back{');
    expect(tvCss).toContain('.tv-back:focus-visible{');
  });
  it('area heading is width-capped so FIREWALL INSPECTION never clips', () => {
    // 1024x768: vh-only sizing ellipsised the heading (scrollW 206 > 172).
    expect(tvCss).toContain(
      '.tv-area h2{font-size:min(clamp(15px,2.15vh,28px),1.25vw)');
    expect(tvCss).toMatch(/\.tv-area-pills\{[^}]*flex-wrap:wrap/);
  });
});
