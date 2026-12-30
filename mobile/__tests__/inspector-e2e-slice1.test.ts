/** Slice 1 (Inspector mobile E2E) regressions, 2026-12-29:
 * - submit.tsx must not offer a "submit anyway" bypass for hard
 *   completeness blockers, including via the i18n key (the literal
 *   English string lives in src/i18n/fragments, so a plain
 *   not.toContain('Submit anyway') check on the screen missed it).
 * - completeness hard gate: NG without defect photo / missing
 *   barcode photo / no grade are hard; captured-not-uploaded and
 *   not-created-on-server are the only sync-resolvable items. */
import * as fs from 'fs';
import * as path from 'path';
import { hardMissingItems, isSyncResolvableMissing } from '../src/lib/completeness';

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');

describe('submit hard gate has no bypass (slice 1)', () => {
  it('submit.tsx never wires submitAnyway to doSubmit', () => {
    const s = read('app/submit.tsx');
    expect(s).not.toContain('submitAnyway');
    expect(s).toContain('hardMissingItems(draft)');
    expect(s).toContain('disabled={!!blockedReason}');
  });
});

const completeDraft = (over: Record<string, unknown> = {}): any => ({
  machine: { id: 'm1' },
  part: { id: 'p1' },
  revision: { id: 'r1' },
  batchLot: 'LOT-1',
  barcodes: ['INTERNAL', 'EXTERNAL', 'BIN_CARD'].map((t) => ({
    barcode_type: t, value: `BC-${t}-1234`, scan_source: 'SCAN',
  })),
  checkpoints: [{
    checkpoint_id: 'c1', code: 'CP-01', is_required: true,
    is_enabled: true, photo_required: false,
  }],
  results: { c1: { checkpoint_id: 'c1', result_value: 'OK' } },
  photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']
    .map((t) => ({ uri: `vault://${t}.enc`, photo_type: t, serverPhotoId: t })),
  gradeId: 'gA',
  serverId: 'srv1',
  ...over,
});

describe('inspector completeness gate (slice 1)', () => {
  it('complete draft has no hard blockers', () => {
    expect(hardMissingItems(completeDraft())).toEqual([]);
  });
  it('NG without defect photo is hard; captured local photo resolves it', () => {
    const ng = completeDraft({
      results: { c1: { checkpoint_id: 'c1', result_value: 'NG', remark: 'flash' } },
    });
    expect(hardMissingItems(ng).some((x) => x.includes('NG defect photo'))).toBe(true);
    const captured = completeDraft({
      ...ng,
      photoUris: [...ng.photoUris,
        { uri: 'vault://ng.enc', photo_type: 'CHECKPOINT', checkpoint_id: 'c1' }],
    });
    expect(hardMissingItems(captured)).toEqual([]);
  });
  it('missing grade / barcode photo are hard, offline creation is not', () => {
    expect(hardMissingItems(completeDraft({ gradeId: undefined }))
      .some((x) => x.includes('grade'))).toBe(true);
    const noBarcodePhoto = completeDraft({
      photoUris: completeDraft().photoUris.slice(1),
    });
    expect(hardMissingItems(noBarcodePhoto)
      .some((x) => x.includes('photo missing'))).toBe(true);
    expect(hardMissingItems(completeDraft({ serverId: undefined }))).toEqual([]);
    expect(isSyncResolvableMissing('Not created on server yet (offline)')).toBe(true);
    expect(isSyncResolvableMissing('NG defect photo required')).toBe(false);
  });
});
