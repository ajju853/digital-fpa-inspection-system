/**
 * Full-testing part 3 (mobile) regressions:
 * 1. Invalid calendar dates (31 Feb, month 13, day 00) must render as
 *    missing ('—' / 'Unknown date'), never roll over to a different real
 *    day or echo back as a plausible-looking DD/MM/YYYY.
 * 2. The submit gate (missingItems) must agree with the checklist gate:
 *    a finite numeric-only measurement is a verdict, while garbage
 *    result_value / NaN numeric stays pending.
 * 3. missingItems must not crash on a legacy/corrupt resumed draft that
 *    is missing barcodes/results arrays (offline-drafts list renders it).
 */
import { formatDateIST, formatDateTimeIST } from '../src/lib/dates';
import { dateGroupLabel } from '../src/lib/format';
import { missingItems } from '../src/lib/completeness';

describe('invalid calendar dates are missing, not rolled over', () => {
  it.each(['2026-02-31', '2026-13-01', '2026-00-10', '2026-12-00', '2023-02-29'])(
    'date-only %s -> —',
    (s) => {
      expect(formatDateIST(s)).toBe('—');
      expect(formatDateTimeIST(s)).toBe('—');
      expect(dateGroupLabel(s, '2026-12-27T04:00:00Z')).toBe('Unknown date');
    },
  );
  it('datetime with impossible day -> — (JS Date would roll to 3 Mar)', () => {
    expect(formatDateIST('2026-02-31T10:00:00Z')).toBe('—');
    expect(formatDateTimeIST('2026-02-31 10:00:00')).toBe('—');
    expect(dateGroupLabel('2026-02-31T10:00:00Z', '2026-12-27T04:00:00Z')).toBe('Unknown date');
  });
  it('real leap day still works', () => {
    expect(formatDateIST('2024-02-29')).toBe('29/02/2024');
  });
});

describe('missingItems agrees with checklist gate on verdicts', () => {
  const full: any = {
    machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' },
    batchLot: 'L1', serverId: 's1', gradeId: 'g1',
    barcodes: [
      { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
      { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
      { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
    ],
    checkpoints: [{ checkpoint_id: 'c1', code: 'CP1', is_required: true }],
    results: { c1: { result_value: null, numeric_value: 12.5 } },
    photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']
      .map((t, i) => ({ uri: `file://${i}.jpg`, photo_type: t, serverPhotoId: `p${i}` })),
  };

  it('numeric-only required checkpoint is not pending at submit', () => {
    expect(missingItems(full)).toEqual([]);
  });
  it('garbage result_value stays pending', () => {
    const d = { ...full, results: { c1: { result_value: 'UNSET' } } };
    expect(missingItems(d).join(' ')).toMatch(/not marked/);
  });
  it('NaN numeric stays pending', () => {
    const d = { ...full, results: { c1: { result_value: null, numeric_value: NaN } } };
    expect(missingItems(d).join(' ')).toMatch(/not marked/);
  });
  it('legacy draft missing barcodes/results does not crash', () => {
    const d: any = { machine: { id: 'm1' }, checkpoints: full.checkpoints };
    expect(() => missingItems(d)).not.toThrow();
    expect(missingItems(d).length).toBeGreaterThan(0);
  });
});
