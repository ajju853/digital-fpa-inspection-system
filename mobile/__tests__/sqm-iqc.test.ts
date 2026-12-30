/** SQM Phase 2 mobile: IQC roles, lot QR parse, verdict preview,
 * offline queue dedupe, 5 tabs kept. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { iqcQueue: 'fpa_iqc_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import * as fs from 'fs';
import * as path from 'path';
import {
  canInspectIqc, canReleaseBatch, canViewIqc,
} from '../src/lib/roles';
import {
  DEFAULT_IQC_CHECKS, enqueueIqc, parseLotCode, previewVerdict,
  type IqcResultRow, type QueuedIqc,
} from '../src/lib/sqm';
import { BOTTOM_TABS } from '../src/lib/tabs';

const user = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);
const store = user(['STORE_RECEIVER'],
  ['sqm:read', 'iqc:receive', 'iqc:release', 'parts:read']);
const inspector = user(['INSPECTOR'], ['sqm:read', 'iqc:inspect']);
const qe = user(['QUALITY_ENGINEER'],
  ['sqm:read', 'iqc:inspect', 'iqc:release']);
const admin = user(['ADMINISTRATOR'], ['sqm:read']);

describe('SQM-2 IQC mobile roles mirror', () => {
  it('store cannot inspect, releases accepted only', () => {
    expect(canViewIqc(store)).toBe(true);
    expect(canInspectIqc(store)).toBe(false);
    expect(canReleaseBatch(store)).toBe(true);
  });
  it('inspector inspects, never releases; admin view-only', () => {
    expect(canInspectIqc(inspector)).toBe(true);
    expect(canReleaseBatch(inspector)).toBe(false);
    expect(canInspectIqc(qe)).toBe(true);
    expect(canReleaseBatch(qe)).toBe(true);
    expect(canViewIqc(admin)).toBe(true);
    expect(canInspectIqc(admin)).toBe(false);
    expect(canReleaseBatch(admin)).toBe(false);
    const stray = user(['ADMINISTRATOR'],
      ['sqm:read', 'iqc:inspect', 'iqc:release']);
    expect(canInspectIqc(stray)).toBe(false);
    expect(canReleaseBatch(stray)).toBe(false);
  });
  it('bottom tab bar stays at 5 tabs (iqc is a stack route)', () => {
    expect(BOTTOM_TABS).toHaveLength(5);
    const layout = fs.readFileSync(
      path.join(__dirname, '..', 'app', '_layout.tsx'), 'utf8');
    expect(layout).toContain('name="iqc"');
    expect(fs.existsSync(
      path.join(__dirname, '..', 'app', 'iqc.tsx'))).toBe(true);
  });
});

describe('lot QR parse', () => {
  it('accepts raw code and label payload, rejects others', () => {
    expect(parseLotCode('MAT-2026-0007')).toBe('MAT-2026-0007');
    expect(parseLotCode('lot: mat-2026-0007 bin A1'))
      .toBe('MAT-2026-0007');
    expect(parseLotCode('MACHINE-01')).toBeNull();
    expect(parseLotCode('')).toBeNull();
  });
});

const okRows = (): IqcResultRow[] => DEFAULT_IQC_CHECKS.map(
  (r) => ({ ...r, verdict: 'OK' as const }));

describe('verdict preview mirrors server rules', () => {
  it('all OK accepts in NORMAL', () => {
    expect(previewVerdict({ mode: 'NORMAL', results: okRows(),
      rejectedQty: 0, coaPresent: false, photoCount: 0 }))
      .toBe('ACCEPTED');
  });
  it('mandatory NG and rejected qty reject', () => {
    const rows = okRows(); rows[0].verdict = 'NG';
    expect(previewVerdict({ mode: 'NORMAL', results: rows,
      rejectedQty: 0, coaPresent: true, photoCount: 1 }))
      .toBe('REJECTED');
    expect(previewVerdict({ mode: 'NORMAL', results: okRows(),
      rejectedQty: 1, coaPresent: true, photoCount: 1 }))
      .toBe('REJECTED');
  });
  it('numeric out of spec forces NG', () => {
    const rows = okRows();
    rows[3] = { ...rows[3], spec_min: 9.5, spec_max: 10.5,
      measured_value: 11.2, verdict: 'OK' };
    expect(previewVerdict({ mode: 'NORMAL', results: rows,
      rejectedQty: 0, coaPresent: true, photoCount: 1 }))
      .toBe('REJECTED');
  });
  it('non-mandatory NG holds; TIGHTENED needs COA + photo', () => {
    const rows = okRows();
    rows.push({ check_label: 'Label print', is_mandatory: false,
      spec_min: null, spec_max: null, unit: null,
      measured_value: null, verdict: 'NG', remark: null });
    expect(previewVerdict({ mode: 'NORMAL', results: rows,
      rejectedQty: 0, coaPresent: true, photoCount: 1 }))
      .toBe('ON_HOLD');
    expect(previewVerdict({ mode: 'TIGHTENED', results: okRows(),
      rejectedQty: 0, coaPresent: false, photoCount: 0 }))
      .toBe('ON_HOLD');
    expect(previewVerdict({ mode: 'SKIP_LOT', results: [],
      rejectedQty: 0, coaPresent: false, photoCount: 0 }))
      .toBe('ON_HOLD');
    expect(previewVerdict({ mode: 'SKIP_LOT', results: [],
      rejectedQty: 0, coaPresent: true, photoCount: 0 }))
      .toBe('ACCEPTED');
  });
  it('expired rejects; blocked supplier / no-OK / unmeasured hold', () => {
    // Slice 5: preview must not promise ACCEPTED where the
    // server rejects/holds (expired, since-blocked supplier,
    // NA-only evidence, numeric mandatory without measurement).
    expect(previewVerdict({ mode: 'NORMAL', results: okRows(),
      rejectedQty: 0, coaPresent: true, photoCount: 1,
      expired: true })).toBe('REJECTED');
    expect(previewVerdict({ mode: 'NORMAL', results: okRows(),
      rejectedQty: 0, coaPresent: true, photoCount: 1,
      supplierBlocked: true })).toBe('ON_HOLD');
    const naRows = okRows().map((r) => ({
      ...r, is_mandatory: false, verdict: 'NA' as const }));
    expect(previewVerdict({ mode: 'NORMAL', results: naRows,
      rejectedQty: 0, coaPresent: true, photoCount: 1 }))
      .toBe('ON_HOLD');
    const unmeasured = okRows();
    unmeasured[3] = { ...unmeasured[3], spec_min: 9.5,
      spec_max: 10.5, measured_value: null };
    expect(previewVerdict({ mode: 'NORMAL', results: unmeasured,
      rejectedQty: 0, coaPresent: true, photoCount: 1 }))
      .toBe('ON_HOLD');
  });
  it('own-received lot is not pickable; COA photo is not evidence', () => {
    const fs = require('fs'); const path = require('path');
    const screen = fs.readFileSync(
      path.join(__dirname, '..', 'app', 'iqc.tsx'), 'utf8');
    expect(screen).toContain('iqc.ownReceivedLot');
    expect(screen).toContain(
      "photos.filter((p) => p.kind !== 'COA').length");
    expect(screen).toContain('supplierBlocked');
  });
});

describe('offline IQC queue', () => {
  const item = (id: string): QueuedIqc => ({
    client_event_id: id, internal_lot_code: 'MAT-2026-0001',
    results: okRows(), sample_qty: 10, inspected_qty: 10,
    rejected_qty: 0, photos: [], queued_at: 1,
  });
  it('dedupes by client_event_id (idempotent replay)', () => {
    const q1 = enqueueIqc([], item('a'));
    expect(enqueueIqc(q1, item('a'))).toHaveLength(1);
    expect(enqueueIqc(q1, item('b'))).toHaveLength(2);
  });
});
