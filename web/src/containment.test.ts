import { describe, expect, it } from 'vitest';
import {
  canDisposeRecord, dispositionLabel, statusLabel, statusPillClass,
  validateCreateHold, validateDispose,
} from './containment';
import containmentPageSrc from './pages/Containment.tsx?raw';
import cssSrc from './styles.css?raw';

describe('containment helpers', () => {
  it('status labels and safety pill classes', () => {
    expect(statusLabel('HOLD')).toBe('On hold');
    expect(statusLabel('PARTIAL_RELEASE')).toBe('Partially released');
    expect(statusPillClass('HOLD')).toBe('pill-ng');
    expect(statusPillClass('RELEASED')).toBe('pill-ok');
    expect(dispositionLabel('SCRAP')).toBe('Scrap');
  });

  it('create validation requires batch/lot traceability', () => {
    const valid = {
      client_event_id: 'e1', machine_id: 'm1', part_id: 'p1',
      batch_lot: 'LOT-1', qty_initial: 10, qty_unit: 'PCS',
      current_location: 'Red Cage B2', reason: 'NG',
    };
    expect(validateCreateHold(valid)).toEqual({});
    expect(validateCreateHold({ ...valid, batch_lot: ' ' }).batch_lot)
      .toContain('traceability');
    expect(validateCreateHold({ ...valid, qty_initial: 0 }).qty_initial)
      .toBeTruthy();
    // From a rejected inspection, machine/part/batch are prefilled
    // server-side, so they are not required client-side.
    expect(validateCreateHold({
      client_event_id: 'e2', inspection_id: 'i1', qty_initial: 5,
      qty_unit: 'PCS', current_location: 'Cage', reason: 'NG',
    })).toEqual({});
  });

  it('dispose validation: mandatory remarks + partial qty bounds', () => {
    const record = { qty_remaining: 25 };
    expect(validateDispose(record, 'RELEASE', '', 'sorted ok'))
      .toEqual({});
    expect(validateDispose(record, 'RELEASE', '', ' ').remarks)
      .toBeTruthy();
    expect(validateDispose(record, 'PARTIAL_RELEASE', '25', 'x').qty)
      .toBeTruthy();
    expect(validateDispose(record, 'PARTIAL_RELEASE', '10', 'x'))
      .toEqual({});
    expect(validateDispose(record, 'SCRAP', '30', 'x').qty).toBeTruthy();
  });

  it('four-eyes: holder cannot dispose own hold', () => {
    const record = { held_by: 'u1', is_open: true };
    expect(canDisposeRecord('u1', record, true)).toBe(false);
    expect(canDisposeRecord('u2', record, true)).toBe(true);
    expect(canDisposeRecord('u2', record, false)).toBe(false);
    expect(canDisposeRecord('u2', { ...record, is_open: false }, true))
      .toBe(false);
  });
});

describe('containment table action overlap (2026-12-31 screenshot)', () => {
  const page = containmentPageSrc.replace(/\r\n/g, '\n');
  const css = cssSrc.replace(/\r\n/g, '\n');

  it('table carries the containment scope class + age pill class', () => {
    expect(page).toContain('className="containment-table"');
    expect(page).toContain('pill pill-warn age-pill');
    expect(page).not.toContain("style={{ marginLeft: 6 }}");
  });

  it('5-button action row wraps inside its cell, never over Age', () => {
    expect(css).toContain(
      '.containment-table .row-actions{flex-wrap:wrap;justify-content:flex-end}');
    expect(css).toContain('.containment-table td:last-child{max-width:372px}');
    expect(css).toContain(
      '.containment-table .age-pill{display:inline-flex;margin-top:6px}');
    expect(css).toContain('.containment-table td:last-child{min-width:308px}');
  });
});
