import { describe, expect, it } from 'vitest';
import { visibleAreas, type ShopFloorPayload } from './shopFloor';
import tvSrc from './pages/ShopFloorTv.tsx?raw';
import tvCss from './pages/shopFloorTv.css?raw';
import baseCss from './styles.css?raw';

// Area 12/20: WEB TV DISPLAY — 16:9 one-screen fit, 41 machines
// (29/7/5), status colours, stale indicator, no personal data.
describe('TV 16:9 one-screen fit', () => {
  it('board is exactly viewport height, no scrolling, rows flex to fill', () => {
    expect(tvCss).toContain('height:100dvh');
    expect(tvCss).toContain('overflow:hidden');
    expect(tvCss).toContain('grid-auto-rows:minmax(0,1fr)');
    expect(tvCss).toContain('.tv-areas{flex:1 1 auto;min-height:0');
    // Type scales with viewport height so 1280x720 and 1920x1080
    // both fit header + counts + 41 cards + footer on one screen.
    expect(tvCss).toMatch(/\.tv-machine b\{font-size:clamp\([^)]*vh/);
    expect(tvSrc).toContain("import './shopFloorTv.css'");
    // Area height shared by grid rows: Moulding 29 -> 3, others -> 1.
    expect(tvSrc).toContain('Math.ceil(area.machine_total / 10)');
    // Footer lists capped so the footer cannot push off-screen.
    expect(tvSrc).not.toContain('.slice(0, 6)');
  });
});

describe('DEF-012 TV tile text truncation at 1440x900', () => {
  it('count-tile labels wrap, never nowrap/ellipsis ("Under Inspectio")', () => {
    expect(tvCss).toContain('.tv-count span{font-size:clamp(11px,1.55vh,18px)');
    expect(tvCss).not.toMatch(/\.tv-count span\{[^}]*nowrap/);
    expect(tvCss).not.toMatch(/\.tv-count span\{[^}]*ellipsis/);
    expect(baseCss).not.toMatch(/\.tv-count span\{white-space:nowrap/);
    // Tiles can shrink below content width instead of clipping text.
    expect(tvCss).toContain('grid-template-columns:repeat(6,minmax(0,1fr))');
    expect(baseCss).toContain('grid-template-columns:repeat(6,minmax(0,1fr))');
  });
  it('machine cards are wide enough and status labels wrap balanced', () => {
    expect(tvCss).toContain('minmax(clamp(118px,9vw,168px),1fr)');
    expect(tvCss).toMatch(/\.tv-machine span\{[^}]*white-space:normal/);
    expect(tvCss).toContain('text-wrap:balance');
    expect(tvSrc).toContain('<span>Under Inspection</span>');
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
