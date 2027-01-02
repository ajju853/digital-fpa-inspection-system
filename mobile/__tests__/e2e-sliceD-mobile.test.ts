/** Slice D E2E audit regressions: numeric decimal entry, batch/lot
 * submit gate, GRN/IQC/containment quantity+date validation,
 * dynamic-enum i18n fallback, QMS deep-link role gates. */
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
  KEYS: {
    iqcQueue: 'fpa_iqc_queue_v1', ncrQueue: 'fpa_ncr_queue_v1',
    userCache: 'fpa_user_cache_v1',
  },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import * as fs from 'fs';
import * as path from 'path';
import { parseNumericText, numericTextOf } from '../src/lib/numericInput';
import { missingItems, hardMissingItems } from '../src/lib/completeness';
import { grnFormValid, iqcQtysValid } from '../src/lib/sqm';
import { validateCreateHold } from '../src/lib/containment';
import { isValidDateOnlyString } from '../src/lib/dates';
import { enumLabel, makeTranslator, LOCALES } from '../src/i18n';
import {
  canViewChangeover, canViewContainment, canViewNcr, canViewPatrol,
} from '../src/lib/roles';

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const user = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);

describe('numeric decimal entry (decimal point must not be eaten)', () => {
  it('partial text parses safely, finite only', () => {
    expect(parseNumericText('')).toBeNull();
    expect(parseNumericText('.')).toBeNull();
    expect(parseNumericText('-')).toBeNull();
    expect(parseNumericText('12.')).toBe(12);
    expect(parseNumericText('12.3')).toBe(12.3);
    expect(parseNumericText('.5')).toBe(0.5);
    expect(parseNumericText('-0.25')).toBe(-0.25);
    expect(parseNumericText('Infinity')).toBeNull();
    expect(parseNumericText('1e999')).toBeNull();
    expect(parseNumericText('abc')).toBeNull();
    expect(numericTextOf(12.3)).toBe('12.3');
    expect(numericTextOf(null)).toBe('');
    expect(numericTextOf(Infinity)).toBe('');
  });
  it('checkpoint + IQC fields keep raw text state', () => {
    const cp = read('app/checkpoint/[id].tsx');
    expect(cp).toContain('value={numericText}');
    expect(cp).toContain('parseNumericText(text)');
    expect(cp).not.toContain('String(result.numeric_value)');
    const iqc = read('app/iqc.tsx');
    expect(iqc).toContain('numericTexts');
    expect(iqc).toContain('value={numericTexts[');
    expect(iqc).toContain('const num = parseNumericText;');
  });
});

describe('batch/lot submit gate', () => {
  const full: any = {
    machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' },
    batchLot: 'LOT-1', serverId: 's1', gradeId: 'g1',
    barcodes: ['INTERNAL', 'EXTERNAL', 'BIN_CARD'].map((t, i) => ({
      barcode_type: t, value: `BC-${i}1`, scan_source: 'SCAN' })),
    checkpoints: [{ checkpoint_id: 'c1', is_required: true }],
    results: { c1: { result_value: 'OK' } },
    photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL',
      'BARCODE_BIN_CARD'].map((t, i) => ({
      uri: `file://${i}.jpg`, photo_type: t, serverPhotoId: `p${i}` })),
  };
  it('valid lot passes, invalid/over-length lot is a hard blocker', () => {
    expect(missingItems(full)).toEqual([]);
    for (const bad of ['LOT@#$', ' LOT@', 'x'.repeat(65), '-LOT']) {
      const m = hardMissingItems({ ...full, batchLot: bad });
      expect(m).toContain('Batch / lot has invalid characters');
    }
    expect(hardMissingItems({ ...full, batchLot: '  ' }))
      .toContain('Batch / lot missing');
    expect(missingItems({ ...full, batchLot: 'MAT-2026-0001' }))
      .toEqual([]);
  });
  it('summary row + localized message wired', () => {
    expect(read('app/summary.tsx'))
      .toContain('validateBatchLot(draft.batchLot');
    for (const f of ['app/summary.tsx', 'app/submit.tsx']) {
      expect(read(f)).toContain(
        "'Batch / lot has invalid characters'");
    }
  });
});

describe('GRN / IQC / containment form validation', () => {
  const grn = {
    supplier_id: 's', part_id: 'p', supplier_batch_no: 'B1',
    qty_received: '10', expiry_date: '',
  };
  it('GRN finite qty + real expiry date', () => {
    expect(grnFormValid(grn)).toBe(true);
    expect(grnFormValid({ ...grn, qty_received: 'Infinity' }))
      .toBe(false);
    expect(grnFormValid({ ...grn, qty_received: '1e999' })).toBe(false);
    expect(grnFormValid({ ...grn, expiry_date: '2027-02-28' }))
      .toBe(true);
    expect(grnFormValid({ ...grn, expiry_date: '2026-02-31' }))
      .toBe(false);
    expect(grnFormValid({ ...grn, expiry_date: '31-12-2026' }))
      .toBe(false);
    expect(grnFormValid({ ...grn, expiry_date: 'abc' })).toBe(false);
    expect(isValidDateOnlyString('2024-02-29')).toBe(true);
    expect(isValidDateOnlyString('2026-02-29')).toBe(false);
  });
  it('IQC quantities mirror server rules', () => {
    expect(iqcQtysValid(
      { sample: '10', inspected: '10', rejected: '0' }, 100)).toBe(true);
    expect(iqcQtysValid(
      { sample: '', inspected: '10', rejected: '0' }, 100)).toBe(false);
    expect(iqcQtysValid(
      { sample: '10', inspected: '10', rejected: '-1' }, 100)).toBe(false);
    expect(iqcQtysValid(
      { sample: '10', inspected: '5', rejected: '6' }, 100)).toBe(false);
    expect(iqcQtysValid(
      { sample: '101', inspected: '10', rejected: '0' }, 100)).toBe(false);
    expect(iqcQtysValid(
      { sample: 'Infinity', inspected: '10', rejected: '0' }, 100))
      .toBe(false);
    expect(read('app/iqc.tsx')).toContain(
      'disabled={!iqcQtysValid(qtys, batch.qty_received,');
    expect(read('app/iqc.tsx')).toContain('batch.inspection_mode)}');
  });
  it('containment hold qty must be finite', () => {
    const valid: any = {
      inspection_id: 'i1', qty_initial: 5,
      current_location: 'CAGE-1', reason: 'NG',
    };
    expect(validateCreateHold(valid)).toEqual({});
    expect(validateCreateHold({ ...valid, qty_initial: Infinity })
      .qty_initial).toBeTruthy();
    expect(validateCreateHold({ ...valid, qty_initial: NaN })
      .qty_initial).toBeTruthy();
  });
  it('changeover same from/to part cannot start', () => {
    expect(read('app/changeover.tsx')).toContain(
      'form.from_part_id === form.to_part_id');
  });
});

describe('dynamic enum i18n fallback', () => {
  it('known enum localizes, unknown shows raw value not raw key', () => {
    const t = makeTranslator('hi');
    expect(enumLabel(t, 'grn.supplierStatus', 'APPROVED'))
      .toBe(LOCALES.hi['grn.supplierStatus.APPROVED']);
    expect(enumLabel(t, 'grn.supplierStatus', 'NEW_STATE'))
      .toBe('NEW_STATE');
    expect(enumLabel(t, 'iqc.mode', 'FUTURE_MODE')).toBe('FUTURE_MODE');
  });
  it('grn/iqc screens use enumLabel, no unguarded dynamic t()', () => {
    for (const f of ['app/grn-receive.tsx', 'app/iqc.tsx']) {
      expect(read(f)).not.toMatch(/t\(`(grn|iqc)\./);
    }
  });
  it('notEnabled keys exist in EN/HI/MR (parity)', () => {
    for (const loc of ['en', 'hi', 'mr'] as const) {
      expect(LOCALES[loc]['shared.notEnabledTitle']).toBeTruthy();
      expect(LOCALES[loc]['shared.notEnabledHint']).toBeTruthy();
    }
    expect(Object.keys(LOCALES.hi).sort())
      .toEqual(Object.keys(LOCALES.en).sort());
    expect(Object.keys(LOCALES.mr).sort())
      .toEqual(Object.keys(LOCALES.en).sort());
  });
});

describe('QMS deep-link role gates', () => {
  const store = user(['STORE_RECEIVER'],
    ['sqm:read', 'iqc:receive', 'iqc:release', 'parts:read']);
  const inspector = user(['INSPECTOR'],
    ['containment:read', 'ncr:read', 'patrol:read', 'changeover:read']);
  it('store receiver has no QMS register reads; inspector does', () => {
    for (const pred of [canViewContainment, canViewNcr,
      canViewPatrol, canViewChangeover]) {
      expect(pred(store)).toBe(false);
      expect(pred(inspector)).toBe(true);
      expect(pred(null)).toBe(false);
    }
  });
  it('each screen gates render + load', () => {
    const cases: [string, string][] = [
      ['app/containment.tsx', 'canViewContainment'],
      ['app/ncr.tsx', 'canViewNcr'],
      ['app/patrol.tsx', 'canViewPatrol'],
      ['app/changeover.tsx', 'canViewChangeover'],
    ];
    for (const [file, pred] of cases) {
      const src = read(file);
      expect(src).toContain(`if (!${pred}(user)) return;`);
      expect(src).toContain(`if (!${pred}(user)) return <Screen>`);
      expect(src).toContain("t('shared.notEnabledTitle')");
    }
  });
});
