/**
 * Targeted unit tests for previously untested offline pure logic:
 * isUuid/newUuid, serverContentSnapshot/Equals (SEC-FPA-003 divergence
 * check -- a false "equal" would silently overwrite another user's
 * draft edits) and pendingSyncMessage (logout data-loss warning).
 */
import {
  isUuid, newUuid, serverContentSnapshot, serverContentEquals,
} from '../src/lib/offlineSync';
import { pendingSyncMessage } from '../src/lib/pendingSync';
import { Inspection } from '../src/lib/types';

const insp = (over: Partial<Inspection> = {}): Inspection => ({
  id: 'insp-1', status: 'DRAFT', version: 3,
  machine_id: 'm1', part_revision_id: 'r1', batch_lot: ' LOT-9 ',
  surface_grade_id: 'g1',
  results: [
    { checkpoint_id: 'cp2', result_value: 'NG', numeric_value: 12.5, remark: ' burr ', gauge_id: 'gauge-1' },
    { checkpoint_id: 'cp1', result_value: 'OK', numeric_value: null, remark: '', gauge_id: null },
    // All-null row: cleared checkpoint must not count as content.
    { checkpoint_id: 'cp3', result_value: null, numeric_value: null, remark: '  ', gauge_id: null },
  ],
  barcodes: [
    { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
    { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'MANUAL', manual_reason: 'damaged' },
    { barcode_type: 'BIN_CARD', value: '   ', scan_source: 'SCAN' },
  ],
  photos: [
    { id: 'p2', photo_type: 'DEFECT', upload_status: 'READY' },
    { id: 'p1', photo_type: 'SAMPLE', upload_status: 'PENDING' },
  ],
  ...over,
} as Inspection);

describe('isUuid / newUuid', () => {
  it('accepts canonical uuids case-insensitively', () => {
    expect(isUuid('123e4567-e89b-42d3-a456-426614174000')).toBe(true);
    expect(isUuid('123E4567-E89B-42D3-A456-426614174000')).toBe(true);
  });

  it.each([
    '', 'not-a-uuid', '123e4567e89b42d3a456426614174000',
    '123e4567-e89b-42d3-a456-42661417400', // short
    '123e4567-e89b-42d3-a456-4266141740000', // long
    'g23e4567-e89b-42d3-a456-426614174000', // non-hex
    ' 123e4567-e89b-42d3-a456-426614174000 ', // padded
    null, undefined, 42, {}, [],
  ])('rejects %p', (v) => {
    expect(isUuid(v)).toBe(false);
  });

  it('newUuid is a v4 uuid and unique across calls', () => {
    const ids = new Set(Array.from({ length: 200 }, () => newUuid()));
    expect(ids.size).toBe(200);
    for (const id of ids) {
      expect(isUuid(id)).toBe(true);
      expect(id[14]).toBe('4'); // version nibble
      expect('89ab').toContain(id[19]); // variant nibble
    }
  });
});

describe('serverContentSnapshot', () => {
  it('normalises, sorts and drops empty content', () => {
    const snap = serverContentSnapshot(insp());
    expect(snap).toEqual({
      status: 'DRAFT', machineId: 'm1', revisionId: 'r1',
      batchLot: 'LOT-9', gradeId: 'g1', materialBatchId: null,
      results: [
        ['cp1', 'OK', null, null, null, null, null],
        ['cp2', 'NG', 12.5, 'burr', 'gauge-1', null, null],
      ],
      barcodes: [['EXTERNAL', 'EXT-1', 'SCAN', null],
        ['INTERNAL', 'INT-1', 'MANUAL', 'damaged']],
      photos: [['p1', 'PENDING', 'SAMPLE', null],
        ['p2', 'READY', 'DEFECT', null]],
    });
  });

  it('pure version/timestamp drift compares equal', () => {
    const a = serverContentSnapshot(insp({ version: 3 }));
    const b = serverContentSnapshot(insp({
      version: 9, updated_at: '2026-12-29T00:00:00Z',
      // Same content, different row order + whitespace.
      results: [...(insp().results ?? [])].reverse(),
      barcodes: [...(insp().barcodes ?? [])].reverse(),
      batch_lot: 'LOT-9',
    }));
    expect(serverContentEquals(a, b)).toBe(true);
  });

  it.each([
    ['result flipped', { results: [{ checkpoint_id: 'cp1', result_value: 'NG' as const }] }],
    ['numeric changed', {
      results: [{ checkpoint_id: 'cp2', result_value: 'NG' as const, numeric_value: 99 }],
    }],
    ['remark added', {
      results: [{ checkpoint_id: 'cp1', result_value: 'OK' as const, remark: 'recheck' }],
    }],
    ['batch changed', { batch_lot: 'LOT-10' }],
    ['grade cleared', { surface_grade_id: undefined }],
    ['status submitted', { status: 'UNDER_REVIEW' }],
    ['photo uploaded', {
      photos: [{ id: 'p1', photo_type: 'SAMPLE', upload_status: 'READY' }],
    }],
    ['barcode changed', {
      barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-2', scan_source: 'SCAN' as const }],
    }],
  ])('divergence detected: %s', (_label, over) => {
    const a = serverContentSnapshot(insp());
    const b = serverContentSnapshot(insp(over as Partial<Inspection>));
    expect(serverContentEquals(a, b)).toBe(false);
  });

  it('falls back to checkpoint-embedded results when results[] absent', () => {
    const snap = serverContentSnapshot(insp({
      results: undefined,
      checkpoints: [
        {
          checkpoint_id: 'cp1', code: 'C1', label: 'Dim', is_enabled: true,
          is_required: true, sort_order: 1, result_value: 'OK',
          numeric_value: '7.25' as unknown as number, remark: ' ok ',
          gauge: { gauge_id: 'gauge-9' },
        },
        {
          checkpoint_id: 'cp2', code: 'C2', label: 'Paint', is_enabled: true,
          is_required: false, sort_order: 2, result_value: null,
          numeric_value: null, remark: null, gauge: null,
        },
      ],
    }));
    expect(snap.results).toEqual([['cp1', 'OK', 7.25, 'ok', 'gauge-9', null, null]]);
  });

  it('results[] wins over checkpoint-embedded rows; malformed rows skipped', () => {
    const snap = serverContentSnapshot(insp({
      results: [
        { checkpoint_id: 'cp1', result_value: 'OK' },
        null as unknown as never,
        { result_value: 'NG' } as never, // no checkpoint_id
      ],
      checkpoints: [{
        checkpoint_id: 'cp9', code: 'C9', label: 'X', is_enabled: true,
        is_required: true, sort_order: 1, result_value: 'NG',
      }],
    }));
    expect(snap.results).toEqual([['cp1', 'OK', null, null, null, null, null]]);
  });

  it('non-finite numeric strings normalise to null, machine fallback works', () => {
    const snap = serverContentSnapshot(insp({
      machine_id: undefined, machine: { id: 'm-fallback' },
      results: [{
        checkpoint_id: 'cp1', result_value: 'OK',
        numeric_value: 'abc' as unknown as number,
      }],
    }));
    expect(snap.machineId).toBe('m-fallback');
    expect(snap.results).toEqual([['cp1', 'OK', null, null, null, null, null]]);
  });

  it('empty inspection snapshot is stable', () => {
    const snap = serverContentSnapshot({ id: 'x', status: 'DRAFT', version: 1 });
    expect(snap).toEqual({
      status: 'DRAFT', machineId: null, revisionId: null, batchLot: null,
      gradeId: null, materialBatchId: null, results: [], barcodes: [], photos: [],
    });
  });
});

describe('pendingSyncMessage', () => {
  it('names every pending bucket with counts', () => {
    const msg = pendingSyncMessage({
      drafts: 2, outbox: 3, voice: 1, ncr: 0, iqc: 0, total: 6, hasPending: true,
    });
    expect(msg).toContain('2 unsynced draft(s)');
    expect(msg).toContain('3 queued sync item(s)');
    expect(msg).toContain('1 queued voice remark(s)');
    expect(msg).toContain('permanently deletes them');
  });

  it('omits zero buckets', () => {
    const msg = pendingSyncMessage({
      drafts: 0, outbox: 1, voice: 0, ncr: 0, iqc: 0, total: 1, hasPending: true,
    });
    expect(msg).toContain('1 queued sync item(s)');
    expect(msg).not.toContain('draft');
    expect(msg).not.toContain('voice');
  });
});
