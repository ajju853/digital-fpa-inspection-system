/**
 * FPA-QA-006 regression tests: offline clears/deletions must sync.
 * Direct offlineSync tests against a mock implementing the backend's
 * explicit-null clear semantics (routers_inspections.py):
 * - checkpoint PUT item with nulls clears result/numeric/remark/gauge
 * - barcode PUT item with value null deletes that barcode row
 * - PATCH with explicit null clears grade/batch; omitted = unchanged
 * - DELETE /photos/{id} only on DRAFT; submitted records immutable
 */
import {
  buildBarcodesPayload, buildCheckpointResultsPayload, buildGradeBatchPatch,
  ensureClientIds, removeDraftPhoto, syncDraftInspection,
} from '../src/lib/offlineSync';
import { draftNeedsSync } from '../src/lib/pendingSync';
import { Draft } from '../src/lib/types';

const CP1 = '11111111-1111-4111-8111-111111111111';
const CP2 = '22222222-2222-4222-8222-222222222222';
const MACHINE = '33333333-3333-4333-8333-333333333333';
const REV = '44444444-4444-4444-8444-444444444444';
const GRADE = '55555555-5555-4555-8555-555555555555';

function fullDraft(): Draft {
  return ensureClientIds({
    localId: 'draft_clear_1', batchLot: 'LOT-9',
    machine: { id: MACHINE, name: 'Moulding 1' },
    revision: { id: REV, revision_code: 'A', is_current: true },
    barcodes: [
      { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
      { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
      { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
    ],
    checkpoints: [
      { checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 },
      { checkpoint_id: CP2, code: 'CP02', label: 'Dimension', is_enabled: true, is_required: true, sort_order: 2 },
    ],
    results: {
      [CP1]: { checkpoint_id: CP1, result_value: 'OK', numeric_value: 1.5, remark: 'fine', gauge_id: 'g1' },
      [CP2]: { checkpoint_id: CP2, result_value: 'NG', remark: 'flash' },
    },
    gradeId: GRADE,
    photoUris: [{ uri: 'file:///vault/a.enc', photo_type: 'GENERAL' }],
    idempotencyKey: 'idem_clear1', updatedAt: 1000, queuedSubmit: false,
  });
}

class MockServer {
  calls: { method: string; path: string; body?: any }[] = [];
  inspection: any = null;
  photos = new Map<string, any>();
  private err(status: number, message: string) {
    return Object.assign(new Error(message), { status });
  }
  private out() {
    return { ...this.inspection, photos: [...this.photos.values()] };
  }
  private editable(expectedVersion?: number) {
    if (this.inspection.status !== 'DRAFT') {
      throw this.err(409, `Inspection is ${this.inspection.status}; submitted records are immutable`);
    }
    if (expectedVersion != null && expectedVersion !== this.inspection.version) {
      throw this.err(409, 'Version conflict; reload latest');
    }
  }
  api = async (path: string, opts: any = {}): Promise<any> => {
    const method = opts.method ?? 'GET';
    const body = opts.body ?? {};
    this.calls.push({ method, path, body: opts.body });
    if (method === 'POST' && path === '/inspections') {
      if (this.inspection?.id === body.id) return this.out();
      this.inspection = {
        id: body.id, status: 'DRAFT', version: 1,
        batch_lot: body.batch_lot, surface_grade_id: null, barcodes: [],
        checkpoints: [
          { checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 },
          { checkpoint_id: CP2, code: 'CP02', label: 'Dimension', is_enabled: true, is_required: true, sort_order: 2 },
        ],
        results: {},
      };
      return this.out();
    }
    const photoDelete = path.match(/^\/photos\/([^/]+)$/);
    if (method === 'DELETE' && photoDelete) {
      this.editable();
      if (!this.photos.delete(photoDelete[1])) throw this.err(404, 'Photo not found');
      return { message: 'Photo deleted' };
    }
    const m = path.match(/^\/inspections\/([^/]+)(\/.*)?$/);
    if (!m || !this.inspection || m[1] !== this.inspection.id) {
      throw this.err(404, 'not found');
    }
    const sub = m[2] ?? '';
    if (method === 'GET' && sub === '') return this.out();
    if (method === 'PUT' && sub === '/checkpoints') {
      this.editable(body.expected_version);
      for (const r of body.results) this.inspection.results[r.checkpoint_id] = r;
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'PUT' && sub === '/barcodes') {
      this.editable(body.expected_version);
      for (const b of body.barcodes) {
        if (b.value === null) {
          this.inspection.barcodes = this.inspection.barcodes
            .filter((x: any) => x.barcode_type !== b.barcode_type);
        } else {
          const row = { ...b, validation_status: 'VALID' };
          const i = this.inspection.barcodes
            .findIndex((x: any) => x.barcode_type === b.barcode_type);
          if (i >= 0) this.inspection.barcodes[i] = row;
          else this.inspection.barcodes.push(row);
        }
      }
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'PATCH' && sub === '') {
      this.editable(body.expected_version);
      if ('surface_grade_id' in body) this.inspection.surface_grade_id = body.surface_grade_id;
      if ('batch_lot' in body) this.inspection.batch_lot = body.batch_lot;
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'POST' && sub === '/photos') {
      this.editable();
      if (!this.photos.has(body.id)) {
        this.photos.set(body.id, {
          id: body.id, photo_type: body.photo_type,
          checkpoint_id: body.checkpoint_id ?? null, upload_status: 'PENDING_UPLOAD',
        });
      }
      return this.photos.get(body.id);
    }
    if (method === 'POST' && sub === '/submit') {
      this.editable(body.expected_version);
      this.inspection.status = 'UNDER_REVIEW';
      this.inspection.version += 1;
      return {
        id: this.inspection.id, status: 'UNDER_REVIEW',
        inspection_number: 'FPA-2026-000002', version: this.inspection.version,
      };
    }
    throw this.err(404, `no route ${method} ${path}`);
  };
  uploadPhoto = async (photoId: string): Promise<any> => {
    const photo = this.photos.get(photoId);
    if (!photo) throw this.err(404, 'photo not found');
    photo.upload_status = 'READY';
    return photo;
  };
}

describe('FPA-QA-006: explicit clear payloads', () => {
  it('builders emit nulls for cleared checkpoint/barcode/grade/batch', () => {
    const empty: Draft = {
      ...fullDraft(), results: {}, barcodes: [], gradeId: undefined, batchLot: '',
    };
    expect(buildCheckpointResultsPayload(empty, [CP1, CP2])).toEqual([
      { checkpoint_id: CP1, result_value: null, numeric_value: null, remark: null, gauge_id: null, gauge_code: null, measurement_unit: null },
      { checkpoint_id: CP2, result_value: null, numeric_value: null, remark: null, gauge_id: null, gauge_code: null, measurement_unit: null },
    ]);
    expect(buildBarcodesPayload(empty).map((b) => [b.barcode_type, b.value]))
      .toEqual([['INTERNAL', null], ['EXTERNAL', null], ['BIN_CARD', null]]);
    expect(buildGradeBatchPatch(empty))
      .toEqual({ batch_lot: null, surface_grade_id: null, material_batch_id: null });
  });

  it('removeDraftPhoto tombstones server photos; draft needs sync', () => {
    const draft = fullDraft();
    draft.photoUris[0].serverPhotoId = 'photo-1';
    const next = removeDraftPhoto(draft, { serverPhotoId: 'photo-1' });
    expect(next.photoUris).toEqual([]);
    expect(next.deletedServerPhotoIds).toEqual(['photo-1']);
    expect(draftNeedsSync({ ...next, serverId: 'srv', lastSyncedFingerprint: 'x' }))
      .toBe(true);
    // Local-only photo removal needs no tombstone.
    const localOnly = removeDraftPhoto(fullDraft(), { uri: 'file:///vault/a.enc' });
    expect(localOnly.deletedServerPhotoIds).toEqual([]);
  });
});

describe('FPA-QA-006: clears propagate through syncDraftInspection', () => {
  it('cleared checkpoint/barcode/grade/batch/photo clear on the server', async () => {
    const server = new MockServer();
    const first = await syncDraftInspection(fullDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false });
    expect(server.inspection.results[CP1].result_value).toBe('OK');
    expect(server.inspection.barcodes).toHaveLength(3);
    expect(server.inspection.surface_grade_id).toBe(GRADE);
    expect(server.photos.size).toBe(1);

    // Inspector clears everything offline: CP1 result removed, CP2
    // result nulled, EXTERNAL barcode removed, grade+batch cleared,
    // photo deleted.
    let edited: Draft = {
      ...first.draft,
      results: { [CP2]: { checkpoint_id: CP2, result_value: null } },
      barcodes: first.draft.barcodes.filter((b) => b.barcode_type !== 'EXTERNAL'),
      gradeId: undefined, batchLot: '',
    };
    edited = removeDraftPhoto(edited, {
      serverPhotoId: first.draft.photoUris[0].serverPhotoId,
    });
    expect(draftNeedsSync(edited)).toBe(true);

    const second = await syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false });

    expect(server.inspection.results[CP1]).toEqual({
      checkpoint_id: CP1, result_value: null, numeric_value: null,
      remark: null, gauge_id: null, gauge_code: null, measurement_unit: null,
    });
    expect(server.inspection.results[CP2].result_value).toBeNull();
    expect(server.inspection.barcodes.map((b: any) => b.barcode_type).sort())
      .toEqual(['BIN_CARD', 'INTERNAL']);
    expect(server.inspection.surface_grade_id).toBeNull();
    expect(server.inspection.batch_lot).toBeNull();
    expect(server.photos.size).toBe(0);
    expect(second.draft.deletedServerPhotoIds).toEqual([]);
    expect(draftNeedsSync(second.draft)).toBe(false);
  });

  it('fully empty local draft still PUTs/PATCHes (no skip-on-empty)', async () => {
    const server = new MockServer();
    const first = await syncDraftInspection(fullDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false });
    const callsBefore = server.calls.length;
    const emptied: Draft = {
      ...first.draft, results: {}, barcodes: [],
      gradeId: undefined, batchLot: '', photoUris: [],
      deletedServerPhotoIds: [first.draft.photoUris[0].serverPhotoId as string],
    };
    await syncDraftInspection(emptied, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false });
    const methods = server.calls.slice(callsBefore)
      .map((c) => `${c.method} ${c.path.split('/').pop()}`);
    expect(methods).toEqual([
      `GET ${first.draft.serverId}`, 'PUT checkpoints', 'PUT barcodes',
      `PATCH ${first.draft.serverId}`,
      `DELETE ${first.draft.photoUris[0].serverPhotoId}`,
    ]);
    expect(server.inspection.barcodes).toEqual([]);
    expect(server.inspection.surface_grade_id).toBeNull();
    expect(server.photos.size).toBe(0);
  });

  it('submitted records are never mutated by a clear sync (409, no writes)', async () => {
    const server = new MockServer();
    const done = await syncDraftInspection(fullDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    expect(server.inspection.status).toBe('UNDER_REVIEW');
    const callsBefore = server.calls.length;
    const cleared: Draft = {
      ...done.draft, results: {}, barcodes: [], gradeId: undefined,
      batchLot: '', photoUris: [],
      deletedServerPhotoIds: [done.draft.photoUris[0].serverPhotoId as string],
    };
    await expect(syncDraftInspection(cleared, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false })).rejects.toMatchObject({ status: 409 });
    // Only the state re-read happened; no mutation was attempted.
    expect(server.calls.slice(callsBefore).map((c) => c.method)).toEqual(['GET']);
    expect(server.inspection.results[CP1].result_value).toBe('OK');
    expect(server.inspection.barcodes).toHaveLength(3);
    expect(server.inspection.surface_grade_id).toBe(GRADE);
    expect(server.photos.size).toBe(1);
  });
});
