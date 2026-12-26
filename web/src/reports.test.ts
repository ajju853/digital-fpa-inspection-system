import { describe, expect, it } from 'vitest';
import {
  PARAM_LABELS, blankOptionLabel, formatExportSize, isParamRequired,
  paramInputType, reportParamSummary, requiredParamsMissing,
} from './reportsUi';
import reportsSrc from './pages/Reports.tsx?raw';

// Backend catalog params (backend/app/reports.py REPORT_CATALOG).
const CATALOG_PARAMS = [
  'inspection_id', 'machine_id', 'area_id', 'part_number', 'barcode',
  'inspector_id', 'date_from', 'date_to', 'month',
];

describe('reports filters', () => {
  it('every catalog param has a human label (R10 month included)', () => {
    for (const p of CATALOG_PARAMS) expect(PARAM_LABELS[p], p).toBeTruthy();
    expect(PARAM_LABELS.month).toBe('Month');
  });
  it('month uses a month picker (backend expects YYYY-MM), dates use date', () => {
    expect(paramInputType('month')).toBe('month');
    expect(paramInputType('date_from')).toBe('date');
    expect(paramInputType('date_to')).toBe('date');
    expect(paramInputType('barcode')).toBe('text');
  });
  it('R1 inspection_id and R5 barcode are required, others optional', () => {
    expect(isParamRequired('R1', 'inspection_id')).toBe(true);
    expect(isParamRequired('R5', 'barcode')).toBe(true);
    expect(isParamRequired('R2', 'machine_id')).toBe(false);
    expect(requiredParamsMissing('R1', {})).toBe(true);
    expect(requiredParamsMissing('R1', { inspection_id: '  ' })).toBe(true);
    expect(requiredParamsMissing('R1', { inspection_id: 'abc' })).toBe(false);
    expect(requiredParamsMissing('R7', {})).toBe(false);
  });
  it('blank inspector means "me only", never "all inspectors"', () => {
    expect(blankOptionLabel('inspector_id')).toContain('my inspections only');
    expect(blankOptionLabel('machine_id')).toBe('All machines — no filter');
    expect(blankOptionLabel('area_id')).toBe('All areas — no filter');
  });
  it('page wires required gating, blank labels and date bounds', () => {
    expect(reportsSrc).toContain('requiredParamsMissing(selected.code, params)');
    expect(reportsSrc).toContain('blankOptionLabel(p)');
    expect(reportsSrc).toContain("min={p === 'date_to'");
    expect(reportsSrc).toContain("max={p === 'date_from'");
    expect(reportsSrc).not.toContain('(optional)</span></label>');
  });
});

describe('recent exports', () => {
  it('sizes read KB below 1 MB and MB above', () => {
    expect(formatExportSize(null)).toBe('—');
    expect(formatExportSize(0)).toBe('—');
    expect(formatExportSize(512)).toBe('1 KB');
    expect(formatExportSize(2048)).toBe('2 KB');
    expect(formatExportSize(2 * 1024 * 1024)).toBe('2.0 MB');
  });
  it('param summary distinguishes exports and shortens UUIDs', () => {
    expect(reportParamSummary({})).toBe('No filters');
    expect(reportParamSummary({ month: '2026-12' })).toBe('Month: 2026-12');
    expect(reportParamSummary({
      machine_id: '12345678-1234-1234-1234-123456789abc',
      date_from: '2026-12-01', barcode: '',
    })).toBe('Machine: 12345678… · Date from: 2026-12-01');
  });
  it('page shows truncation count and download pending state', () => {
    expect(reportsSrc).toContain('showing latest 10 of');
    expect(reportsSrc).toContain('downloadingId === e.id');
    expect(reportsSrc).toContain('reportParamSummary(e.parameters)');
  });
});

describe('compact report cards', () => {
  it('generate button is pinned to the card bottom with a unique label', () => {
    expect(reportsSrc).toContain("marginTop: 'auto'");
    expect(reportsSrc).toContain('aria-label={`Generate ${r.code}');
  });
});
