import { validateBarcode, validateQrPayload, validateServerUrl, validateBatchLot, safeErrorMessage } from '../src/lib/validate';
import { missingItems } from '../src/lib/completeness';

describe('input validation (security)', () => {
  it('barcode rules', () => {
    expect(validateBarcode('ABC-12345').ok).toBe(true);
    expect(validateBarcode('ab').ok).toBe(false);
    expect(validateBarcode('has space').ok).toBe(false);
    expect(validateBarcode('x'.repeat(65)).ok).toBe(false);
  });
  it('qr payload bounds', () => {
    expect(validateQrPayload('MACHINE:MC-01').ok).toBe(true);
    expect(validateQrPayload('').ok).toBe(false);
    expect(validateQrPayload('a'.repeat(513)).ok).toBe(false);
    expect(validateQrPayload('bad\x01code').ok).toBe(false);
  });
  it('server url: https required except local, no credentials', () => {
    expect(validateServerUrl('https://fpa.example.com/api/v1').ok).toBe(true);
    expect(validateServerUrl('http://evil.example.com/api/v1').ok).toBe(false);
    expect(validateServerUrl('http://localhost:8000/api/v1').ok).toBe(true);
    expect(validateServerUrl('http://10.0.2.2:8000/api/v1').ok).toBe(true);
    expect(validateServerUrl('https://user:pass@fpa.example.com').ok).toBe(false);
  });
  it('batch lot + safe errors hide internals', () => {
    expect(validateBatchLot('LOT-2026-001').ok).toBe(true);
    expect(validateBatchLot('').ok).toBe(false);
    expect(safeErrorMessage(new Error('Traceback SQL exception'))).not.toContain('Traceback');
  });
});

describe('completeness (submit gate)', () => {
  const full: any = {
    machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' }, batchLot: 'L1', serverId: 's1', gradeId: 'g1',
    barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' }, { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' }, { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' }],
    checkpoints: [{ checkpoint_id: 'c1', is_required: true }, { checkpoint_id: 'c2', is_required: true }],
    results: { c1: { result_value: 'OK' }, c2: { result_value: 'NG', remark: 'scratch' } },
    // DEF-002: the NG checkpoint (c2) carries its linked defect photo.
    photoUris: [...['BARCODE_INTERNAL','BARCODE_EXTERNAL','BARCODE_BIN_CARD'].map((t,i)=>({ uri:`file://${i}.jpg`, photo_type:t, serverPhotoId:`p${i}` })),
      { uri: 'file://ng.jpg', photo_type: 'CHECKPOINT', checkpoint_id: 'c2' }],
  };
  it('complete draft has no missing items', () => { expect(missingItems(full)).toEqual([]); });
  it('NG without remark + missing barcode flagged', () => {
    const d = { ...full, barcodes: full.barcodes.slice(0, 2), results: { c1: { result_value: 'OK' }, c2: { result_value: 'NG' } } };
    const m = missingItems(d);
    expect(m.some((x) => x.includes('NG'))).toBe(true);
    expect(m.some((x) => x.includes('Bin card'))).toBe(true);
  });
});
