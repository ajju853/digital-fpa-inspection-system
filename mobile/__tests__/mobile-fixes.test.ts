/** Items 1/2/5/6/7: barcode photos, IST dates, checklist gate, manual reason, draft label. */
import { formatDateIST, formatDateTimeIST } from '../src/lib/dates';
import { allBarcodePhotosPresent, allBarcodePhotosUploaded, barcodePhotoStatus, missingBarcodePhotos } from '../src/lib/barcodePhotos';
import { canSaveAndContinue, remainingRequiredCount } from '../src/lib/checklistGate';
import { shouldShowManualReason } from '../src/lib/barcodes';
import { draftLabel } from '../src/lib/draftLabel';
import { missingItems } from '../src/lib/completeness';

describe('IST date formatter (DD/MM/YYYY)', () => {
  it('converts UTC to Asia/Kolkata date', () => {
    // 19:00 UTC = 00:30 IST next day
    expect(formatDateIST('2026-12-26T19:00:00Z')).toBe('27/12/2026');
    expect(formatDateIST('2026-01-05T10:00:00Z')).toBe('05/01/2026');
  });
  it('includes HH:mm 24h IST time', () => {
    expect(formatDateTimeIST('2026-12-26T19:00:00Z')).toBe('27/12/2026 00:30');
    expect(formatDateTimeIST('2026-12-26T04:05:00Z')).toBe('26/12/2026 09:35');
  });
  it('date-only never shifts and naive datetimes are UTC', () => {
    expect(formatDateIST('2026-12-05')).toBe('05/12/2026');
    expect(formatDateTimeIST('2026-12-05')).toBe('05/12/2026');
    // naive = UTC (backend storage), so +05:30 in IST regardless of device tz
    expect(formatDateTimeIST('2026-12-26T10:00:00')).toBe('26/12/2026 15:30');
    expect(formatDateTimeIST('2026-12-26T20:00:00')).toBe('27/12/2026 01:30');
  });
  it('handles epoch ms, missing and invalid', () => {
    expect(formatDateTimeIST(Date.UTC(2026, 11, 26, 19, 0))).toBe('27/12/2026 00:30');
    expect(formatDateIST(null)).toBe('—');
    expect(formatDateTimeIST('not-a-date')).toBe('—');
    expect(formatDateIST(undefined)).toBe('—');
  });
});

describe('barcode photo step completeness', () => {
  const photo = (t: string, uploaded = false) => ({ uri: `file://${t}.jpg`, photo_type: t, ...(uploaded ? { serverPhotoId: 'p1' } : {}) });
  it('reports all 3 missing when none captured', () => {
    expect(missingBarcodePhotos([]).map((s) => s.photoType))
      .toEqual(['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']);
    expect(allBarcodePhotosPresent([])).toBe(false);
  });
  it('present but not uploaded is not submit-ready', () => {
    const photos = [photo('BARCODE_INTERNAL'), photo('BARCODE_EXTERNAL'), photo('BARCODE_BIN_CARD')];
    expect(allBarcodePhotosPresent(photos)).toBe(true);
    expect(allBarcodePhotosUploaded(photos)).toBe(false);
    expect(barcodePhotoStatus(photos).every((s) => s.present && !s.uploaded)).toBe(true);
  });
  it('all uploaded completes the step; unrelated photos do not count', () => {
    const photos = [photo('GENERAL', true), photo('BARCODE_INTERNAL', true), photo('BARCODE_EXTERNAL', true)];
    expect(missingBarcodePhotos(photos).map((s) => s.barcodeType)).toEqual(['BIN_CARD']);
    expect(allBarcodePhotosUploaded([...photos, photo('BARCODE_BIN_CARD', true)])).toBe(true);
  });
  it('missingItems flags missing and un-uploaded barcode photos', () => {
    const base: any = {
      machine: {}, part: {}, revision: {}, batchLot: 'L1', serverId: 's1', gradeId: 'g1',
      barcodes: ['INTERNAL', 'EXTERNAL', 'BIN_CARD'].map((t) => ({ barcode_type: t, value: 'ABC12345', scan_source: 'SCAN' })),
      checkpoints: [], results: {}, photoUris: [photo('BARCODE_INTERNAL')],
    };
    const m = missingItems(base);
    expect(m.some((x) => x.includes('External barcode photo missing'))).toBe(true);
    expect(m.some((x) => x.includes('Internal barcode photo not uploaded'))).toBe(true);
    const done = { ...base, photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD'].map((t) => photo(t, true)) };
    expect(missingItems(done).filter((x) => x.includes('photo'))).toEqual([]);
  });
});

describe('Save & continue gate', () => {
  const cps = [
    { checkpoint_id: 'a', is_required: true, is_enabled: true },
    { checkpoint_id: 'b', is_required: true, is_enabled: true },
    { checkpoint_id: 'c', is_required: false, is_enabled: true },
    { checkpoint_id: 'd', is_required: true, is_enabled: false }, // disabled placeholder
  ];
  it('disabled until all required marked, with remaining count', () => {
    expect(canSaveAndContinue(cps, {})).toBe(false);
    expect(remainingRequiredCount(cps, {})).toBe(2);
    expect(canSaveAndContinue(cps, { a: { result_value: 'OK' } })).toBe(false);
    expect(remainingRequiredCount(cps, { a: { result_value: 'OK' } })).toBe(1);
  });
  it('enabled when required OK/NG/numeric; optional + disabled ignored; UNSET not a verdict', () => {
    expect(canSaveAndContinue(cps, { a: { result_value: 'NG' }, b: { numeric_value: 1.2 } })).toBe(true);
    expect(canSaveAndContinue(cps, { a: { result_value: 'UNSET' }, b: { result_value: 'OK' } })).toBe(false);
    expect(canSaveAndContinue([], {})).toBe(false);
  });
});

describe('manual-entry reason visibility + draft label', () => {
  it('reason field only in manual mode', () => {
    expect(shouldShowManualReason(true)).toBe(true);
    expect(shouldShowManualReason(false)).toBe(false);
  });
  it('draft label is machine + part, never UUID', () => {
    expect(draftLabel({ machine: { name: 'Moulding 1' }, part: { part_number: 'P-100' } })).toBe('Moulding 1 · P-100');
    expect(draftLabel({})).toBe('Machine TBD · Part TBD');
  });
});
