/**
 * Finding 1+2 regression tests: complete offline inspection sync and
 * logout data-loss guard.
 *
 * The mock server below implements the real backend semantics that matter
 * here (verified against backend/app/routers_inspections.py):
 * - POST /inspections honours client UUID body.id + Idempotency-Key, and
 *   rejects reusing a key on a different endpoint (422).
 * - PUT checkpoints/barcodes, PATCH grade, POST photos (client UUID id),
 *   POST submit enforce DRAFT state (409) and expected_version (409).
 */
import {
  createIdempotencyKey, draftFingerprint, ensureClientIds,
  submitIdempotencyKey, syncDraftInspection,
} from '../src/lib/offlineSync';
import {
  PendingSyncError, draftNeedsSync, guardedLogout, pendingSyncSummary,
} from '../src/lib/pendingSync';
import { drain, enqueue, offlineDisplayStatus } from '../src/lib/outbox';
import { Draft } from '../src/lib/types';

const CP1 = '11111111-1111-4111-8111-111111111111';
const CP2 = '22222222-2222-4222-8222-222222222222';
const MACHINE = '33333333-3333-4333-8333-333333333333';
const REV = '44444444-4444-4444-8444-444444444444';
const GRADE = '55555555-5555-4555-8555-555555555555';

function offlineDraft(): Draft {
  return ensureClientIds({
    localId: 'draft_local_1', batchLot: 'LOT-1',
    machine: { id: MACHINE, name: 'Moulding 1' },
    part: { id: 'part1', part_number: 'P-1', name: 'Bracket', revisions: [{ id: REV, revision_code: 'A', is_current: true }] },
    revision: { id: REV, revision_code: 'A', is_current: true },
    barcodes: [
      { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
      { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'MANUAL', manual_reason: 'label torn' },
      { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
    ],
    checkpoints: [
      { checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 },
      { checkpoint_id: CP2, code: 'CP02', label: 'Dimension', is_enabled: true, is_required: true, sort_order: 2 },
    ],
    results: {
      [CP1]: { checkpoint_id: CP1, result_value: 'OK' },
      [CP2]: { checkpoint_id: CP2, result_value: 'NG', remark: 'flash on edge' },
    },
    gradeId: GRADE,
    photoUris: [
      { uri: 'file:///int.jpg', photo_type: 'BARCODE_INTERNAL' },
      { uri: 'file:///ext.jpg', photo_type: 'BARCODE_EXTERNAL' },
      { uri: 'file:///bin.jpg', photo_type: 'BARCODE_BIN_CARD' },
      { uri: 'file:///cp2.jpg', photo_type: 'CHECKPOINT', checkpoint_id: CP2 },
    ],
    idempotencyKey: 'idem_draft1', updatedAt: 1000, queuedSubmit: true,
  });
}

interface Call { method: string; path: string; body?: any; idempotencyKey?: string }

class MockServer {
  calls: Call[] = [];
  inspection: any = null;
  photos = new Map<string, any>();
  idem = new Map<string, { endpoint: string; body: string; response: any }>();
  appliedSubmits = 0;
  failOnce: { match: string; error: any; afterApply?: boolean } | null = null;
  versionBumpOnCheckpointPut = false;

  private err(status: number, message: string) {
    return Object.assign(new Error(message), { status });
  }
  private checkIdem(key: string | undefined, endpoint: string, body: any): any | null {
    if (!key) return null;
    const seen = this.idem.get(key);
    if (!seen) return null;
    if (seen.endpoint !== endpoint) throw this.err(422, 'Idempotency-Key already used for a different operation');
    if (seen.body !== JSON.stringify(body)) throw this.err(422, 'Idempotency-Key already used with a different payload');
    return seen.response;
  }
  private storeIdem(key: string | undefined, endpoint: string, body: any, response: any) {
    if (key) this.idem.set(key, { endpoint, body: JSON.stringify(body), response });
  }
  private out() {
    return {
      ...this.inspection,
      checkpoints: this.inspection.checkpoints,
      barcodes: this.inspection.barcodes,
      photos: [...this.photos.values()],
    };
  }
  private editable(expectedVersion?: number) {
    if (!this.inspection) throw this.err(404, 'not found');
    if (this.inspection.status !== 'DRAFT') {
      throw this.err(409, `Inspection is ${this.inspection.status}; submitted records are immutable`);
    }
    if (expectedVersion != null && expectedVersion !== this.inspection.version) {
      throw this.err(409, 'Version conflict; reload latest');
    }
  }

  api = async (path: string, opts: any = {}): Promise<any> => {
    const method = opts.method ?? 'GET';
    this.calls.push({ method, path, body: opts.body, idempotencyKey: opts.idempotencyKey });
    const fail = this.failOnce && path.includes(this.failOnce.match) ? this.failOnce : null;
    if (fail && !fail.afterApply) { this.failOnce = null; throw fail.error; }
    const result = this.route(method, path, opts);
    if (fail?.afterApply) { this.failOnce = null; throw fail.error; }
    return result;
  };

  private route(method: string, path: string, opts: any): any {
    const body = opts.body ?? {};
    if (method === 'POST' && path === '/inspections') {
      const replay = this.checkIdem(opts.idempotencyKey, 'POST /inspections', body);
      if (replay) return replay;
      if (this.inspection && this.inspection.id === body.id) {
        if (this.inspection.machine_id !== body.machine_id
          || this.inspection.part_revision_id !== body.part_revision_id) {
          throw this.err(409, 'Inspection id already exists with different machine/part');
        }
        return this.out();
      }
      this.inspection = {
        id: body.id, status: 'DRAFT', version: 1,
        machine_id: body.machine_id, part_revision_id: body.part_revision_id,
        batch_lot: body.batch_lot, surface_grade_id: null, barcodes: [],
        checkpoints: [
          { checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 },
          { checkpoint_id: CP2, code: 'CP02', label: 'Dimension', is_enabled: true, is_required: true, sort_order: 2 },
        ],
        results: [],
      };
      const res = this.out();
      this.storeIdem(opts.idempotencyKey, 'POST /inspections', body, res);
      return res;
    }
    const m = path.match(/^\/inspections\/([^/]+)(\/.*)?$/);
    if (!m || !this.inspection || m[1] !== this.inspection.id) throw this.err(404, 'not found');
    const sub = m[2] ?? '';
    if (method === 'GET' && sub === '') return this.out();
    if (method === 'PUT' && sub === '/checkpoints') {
      if (this.versionBumpOnCheckpointPut) {
        this.versionBumpOnCheckpointPut = false;
        this.inspection.version += 1; // another save landed first
      }
      this.editable(body.expected_version);
      this.inspection.results = body.results;
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'PUT' && sub === '/barcodes') {
      this.editable(body.expected_version);
      this.inspection.barcodes = body.barcodes.map((b: any) => ({ ...b, validation_status: 'VALID' }));
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'PATCH' && sub === '') {
      this.editable(body.expected_version);
      if (body.surface_grade_id) this.inspection.surface_grade_id = body.surface_grade_id;
      if (body.batch_lot) this.inspection.batch_lot = body.batch_lot;
      this.inspection.version += 1;
      return this.out();
    }
    if (method === 'POST' && sub === '/photos') {
      this.editable();
      const existing = this.photos.get(body.id);
      if (existing) return existing;
      const photo = {
        id: body.id, inspection_id: this.inspection.id,
        photo_type: body.photo_type, checkpoint_id: body.checkpoint_id ?? null,
        upload_status: 'PENDING_UPLOAD',
      };
      this.photos.set(body.id, photo);
      return photo;
    }
    if (method === 'POST' && sub === '/submit') {
      const endpoint = `POST /inspections/${this.inspection.id}/submit`;
      const replay = this.checkIdem(opts.idempotencyKey, endpoint, body);
      if (replay) return replay;
      this.editable(body.expected_version);
      this.appliedSubmits += 1;
      this.inspection.status = 'UNDER_REVIEW';
      this.inspection.inspection_number = 'FPA-2026-000001';
      this.inspection.version += 1;
      const res = {
        id: this.inspection.id, inspection_number: 'FPA-2026-000001',
        status: 'UNDER_REVIEW', status_reasons: [{ code: 'NG', message: 'NG checkpoint' }],
        version: this.inspection.version,
      };
      this.storeIdem(opts.idempotencyKey, endpoint, body, res);
      return res;
    }
    throw this.err(404, `no route ${method} ${path}`);
  }

  uploadPhoto = async (photoId: string, uri: string): Promise<any> => {
    this.calls.push({ method: 'UPLOAD', path: `/photos/${photoId}/upload`, body: { uri } });
    const photo = this.photos.get(photoId);
    if (!photo) throw this.err(404, 'photo not found');
    photo.upload_status = 'READY';
    return photo;
  };
}

describe('Finding 1: complete offline inspection sync', () => {
  it('offline-created draft syncs create→checkpoints→barcodes→grade→photos→submit', async () => {
    const server = new MockServer();
    const draft = offlineDraft();
    const progress: Draft[] = [];
    const res = await syncDraftInspection(draft, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { progress.push(JSON.parse(JSON.stringify(d))); },
    }, { submit: true });

    const sequence = server.calls.map((c) => `${c.method} ${c.path.replace(/\/[0-9a-f-]{36}/g, '/:id')}`);
    expect(sequence).toEqual([
      'POST /inspections',
      'PUT /inspections/:id/checkpoints',
      'PUT /inspections/:id/barcodes',
      'PATCH /inspections/:id',
      'POST /inspections/:id/photos', 'UPLOAD /photos/:id/upload',
      'POST /inspections/:id/photos', 'UPLOAD /photos/:id/upload',
      'POST /inspections/:id/photos', 'UPLOAD /photos/:id/upload',
      'POST /inspections/:id/photos', 'UPLOAD /photos/:id/upload',
      'POST /inspections/:id/submit',
    ]);
    // Idempotent identity: client UUIDs + distinct create/submit keys.
    expect(server.calls[0].body.id).toBe(draft.clientInspectionId);
    expect(server.calls[0].idempotencyKey).toBe(createIdempotencyKey(draft));
    const submitCall = server.calls[server.calls.length - 1];
    expect(submitCall.idempotencyKey).toBe(submitIdempotencyKey(draft));
    expect(submitCall.idempotencyKey).not.toBe(server.calls[0].idempotencyKey);
    // Every local change reached the server.
    expect(server.inspection.results).toHaveLength(2);
    expect(server.inspection.results[1].remark).toBe('flash on edge');
    expect(server.inspection.barcodes.map((b: any) => b.barcode_type))
      .toEqual(['INTERNAL', 'EXTERNAL', 'BIN_CARD']);
    expect(server.inspection.surface_grade_id).toBe(GRADE);
    expect([...server.photos.values()].every((p) => p.upload_status === 'READY')).toBe(true);
    expect(server.photos.size).toBe(4);
    // Status comes from the server only; queued draft was never "approved".
    expect(res.submitted).toBe(true);
    expect(res.serverStatus).toBe('UNDER_REVIEW');
    expect(res.inspectionNumber).toBe('FPA-2026-000001');
    expect(offlineDisplayStatus(true)).toContain('NOT APPROVED');
    expect(res.draft.serverId).toBe(draft.clientInspectionId);
    expect(res.draft.queuedSubmit).toBe(false);
    expect(res.draft.photoUris.every((p) => p.serverPhotoId)).toBe(true);
    expect(res.draft.barcodes.every((b) => b.validation_status === 'VALID')).toBe(true);
    // Progress was persisted step by step (server id known before pushes).
    expect(progress.some((d) => d.serverId && !d.lastSyncedFingerprint)).toBe(true);
    expect(progress[progress.length - 1].lastSyncedFingerprint).toBeTruthy();
  });

  it('idempotent retry after success: no second create or submit', async () => {
    const server = new MockServer();
    const first = await syncDraftInspection(offlineDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    const callsAfterFirst = server.calls.length;
    const second = await syncDraftInspection(first.draft, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    expect(second.submitted).toBe(true);
    expect(second.serverStatus).toBe('UNDER_REVIEW');
    expect(server.appliedSubmits).toBe(1);
    // Retry only re-reads server state.
    expect(server.calls.slice(callsAfterFirst).map((c) => c.method)).toEqual(['GET']);
  });

  it('lost submit response: retry recognises success, submits exactly once', async () => {
    const server = new MockServer();
    server.failOnce = {
      match: '/submit', afterApply: true,
      error: Object.assign(new Error('Cannot reach server'), { status: 0 }),
    };
    let latest: Draft = offlineDraft();
    await expect(syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { latest = d; },
    }, { submit: true })).rejects.toMatchObject({ status: 0 });
    expect(server.appliedSubmits).toBe(1);
    // Fingerprint was persisted before submit, so retry is a clean success.
    expect(latest.lastSyncedFingerprint).toBe(draftFingerprint(latest));
    const retry = await syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    expect(retry.submitted).toBe(true);
    expect(retry.serverStatus).toBe('UNDER_REVIEW');
    expect(server.appliedSubmits).toBe(1);
  });

  it('network drop mid-sync resumes without duplicating the inspection or photos', async () => {
    const server = new MockServer();
    server.failOnce = {
      match: '/barcodes',
      error: Object.assign(new Error('Cannot reach server'), { status: 0 }),
    };
    let latest: Draft = offlineDraft();
    await expect(syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { latest = d; },
    }, { submit: true })).rejects.toMatchObject({ status: 0 });
    expect(latest.serverId).toBeTruthy(); // create was confirmed + persisted
    const retry = await syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { latest = d; },
    }, { submit: true });
    expect(retry.submitted).toBe(true);
    expect(server.calls.filter((c) => c.method === 'POST' && c.path === '/inspections')).toHaveLength(1);
    expect(server.photos.size).toBe(4);
    expect(server.appliedSubmits).toBe(1);
  });

  it('409 conflict is surfaced and the local draft is retained, not lost', async () => {
    const server = new MockServer();
    const done = await syncDraftInspection(offlineDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    // Inspector edits the local copy after the server record was submitted.
    const edited: Draft = {
      ...done.draft, queuedSubmit: true,
      results: { ...done.draft.results, [CP1]: { checkpoint_id: CP1, result_value: 'NG', remark: 'late change' } },
    };
    await expect(syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toMatchObject({ status: 409 });
    // Local work intact for review; server record untouched.
    expect(edited.results[CP1].remark).toBe('late change');
    expect(server.inspection.results[0].result_value).toBe('OK');
    expect(server.appliedSubmits).toBe(1);
  });

  it('version-conflict 409 retries once with the fresh version', async () => {
    const server = new MockServer();
    server.versionBumpOnCheckpointPut = true;
    const res = await syncDraftInspection(offlineDraft(), {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(server.calls.filter((c) => c.path.endsWith('/checkpoints'))).toHaveLength(2);
  });

  it('local result for an unknown checkpoint conflicts instead of being dropped', async () => {
    const server = new MockServer();
    const draft = offlineDraft();
    draft.results['99999999-9999-4999-8999-999999999999'] = {
      checkpoint_id: '99999999-9999-4999-8999-999999999999', result_value: 'OK',
    };
    await expect(syncDraftInspection(draft, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toMatchObject({ status: 409 });
    expect(server.appliedSubmits).toBe(0);
  });

  it('machine/part-revision changed after server create conflicts, never submits the old record', async () => {
    const server = new MockServer();
    const synced = await syncDraftInspection(
      { ...offlineDraft(), queuedSubmit: false },
      { api: server.api, uploadPhoto: server.uploadPhoto }, { submit: false });
    expect(server.inspection.status).toBe('DRAFT');
    // Inspector goes back to part-info and picks a different revision;
    // no sync step can change part_revision_id on the server draft.
    const edited: Draft = {
      ...synced.draft, queuedSubmit: true,
      revision: { id: '66666666-6666-4666-8666-666666666666', revision_code: 'B', is_current: true },
    };
    expect(draftNeedsSync(edited)).toBe(true);
    await expect(syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toMatchObject({ status: 409 });
    await expect(syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toThrow(/different machine\/part revision/);
    // Nothing pushed or submitted; server still holds the original DRAFT
    // and the local draft stays unsynced (logout guard keeps protecting it).
    expect(server.inspection.status).toBe('DRAFT');
    expect(server.inspection.part_revision_id).toBe(REV);
    expect(server.appliedSubmits).toBe(0);
    expect(draftNeedsSync(edited)).toBe(true);
    // Same for a machine change.
    const machineEdited: Draft = {
      ...synced.draft, queuedSubmit: true,
      machine: { id: '77777777-7777-4777-8777-777777777777', name: 'Other' },
    };
    await expect(syncDraftInspection(machineEdited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toMatchObject({ status: 409 });
    expect(server.appliedSubmits).toBe(0);
  });

  it('store wires sync onProgress through awaited persistence (kill-safe resume)', () => {
    // The store itself needs RN to render; pin the wiring that makes
    // offlineSync's "persist before next network step" contract real:
    // fire-and-forget persist here previously let an app kill after
    // create/submit lose the client UUID / fingerprint.
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const fs = require('fs'); const path = require('path');
    const store = fs.readFileSync(
      path.join(__dirname, '../src/lib/store.tsx'), 'utf8');
    expect(store.match(/onProgress: syncProgress/g)).toHaveLength(3);
    expect(store).not.toContain('onProgress: updateDraft');
    expect(store).toContain('if (!await updateDraft(d))');
  });

  it('sync without submit pushes everything and leaves a server DRAFT', async () => {
    const server = new MockServer();
    const draft = { ...offlineDraft(), queuedSubmit: false };
    expect(draftNeedsSync(draft)).toBe(true);
    const res = await syncDraftInspection(draft, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: false });
    expect(res.submitted).toBe(false);
    expect(server.inspection.status).toBe('DRAFT');
    expect(server.calls.some((c) => c.path.endsWith('/submit'))).toBe(false);
    expect(draftNeedsSync(res.draft)).toBe(false);
    // Editing after sync makes it unsynced again (logout guard sees it).
    const edited = { ...res.draft, batchLot: 'LOT-2' };
    expect(draftNeedsSync(edited)).toBe(true);
  });

  it('outbox drain: queued offline submit syncs fully; conflict op is kept', async () => {
    const server = new MockServer();
    const draft = offlineDraft();
    let queue = enqueue([], {
      id: 'op1', kind: 'submit_inspection', inspectionLocalId: draft.localId,
      idempotencyKey: submitIdempotencyKey(draft), payload: { serverId: null },
    }, 1000);
    const drained = await drain(queue, async () => {
      await syncDraftInspection(draft, {
        api: server.api, uploadPhoto: server.uploadPhoto,
      }, { submit: true });
    }, 2000);
    expect(drained.sent).toBe(1);
    expect(drained.queue).toHaveLength(0);
    expect(server.appliedSubmits).toBe(1);

    // Same op against an already-submitted server with divergent local
    // content → op becomes conflict (surfaced), never silently dropped.
    const edited: Draft = {
      ...draft, serverId: draft.clientInspectionId,
      results: { ...draft.results, [CP1]: { checkpoint_id: CP1, result_value: 'NG', remark: 'x' } },
    };
    queue = enqueue([], {
      id: 'op2', kind: 'submit_inspection', inspectionLocalId: draft.localId,
      idempotencyKey: 'idem_other:submit', payload: {},
    }, 3000);
    const conflicted = await drain(queue, async () => {
      await syncDraftInspection(edited, {
        api: server.api, uploadPhoto: server.uploadPhoto,
      }, { submit: true });
    }, 4000);
    expect(conflicted.sent).toBe(0);
    expect(conflicted.queue[0].state).toBe('conflict');
    expect(conflicted.queue[0].lastError).toContain('already UNDER_REVIEW');
  });
});

describe('Finding 2: logout cannot silently destroy unsynced work', () => {
  const voiceItem: any = {
    clientMutationId: 'v1', inspectionLocalId: 'draft_local_1',
    inspectionServerId: null, checkpointId: CP1, checkpointCode: 'CP01',
    transcript: 'remark', language: 'en', source: 'manual', attempts: 0, createdAt: 1,
  };

  it('counts unsynced drafts, outbox ops and voice remarks', () => {
    const draft = offlineDraft();
    const queue = enqueue([], {
      id: 'op1', kind: 'submit_inspection', inspectionLocalId: draft.localId,
      idempotencyKey: submitIdempotencyKey(draft), payload: {},
    }, 1000);
    const summary = pendingSyncSummary({
      drafts: [draft], outbox: queue, voiceQueue: [voiceItem],
    });
    expect(summary).toEqual({ drafts: 1, outbox: 1, voice: 1, ncr: 0, iqc: 0, total: 3, hasPending: true });
  });

  it('logout is blocked with counts and the wipe never runs', async () => {
    const summary = pendingSyncSummary({
      drafts: [offlineDraft()], outbox: [], voiceQueue: [voiceItem],
    });
    const doLogout = jest.fn(async () => {});
    await expect(guardedLogout(summary, false, doLogout))
      .rejects.toBeInstanceOf(PendingSyncError);
    await expect(guardedLogout(summary, false, doLogout))
      .rejects.toThrow(/1 unsynced draft\(s\).*1 queued voice remark\(s\)/);
    expect(doLogout).not.toHaveBeenCalled();
  });

  it('logout is allowed after everything syncs', async () => {
    const server = new MockServer();
    const synced = await syncDraftInspection(
      { ...offlineDraft(), queuedSubmit: false },
      { api: server.api, uploadPhoto: server.uploadPhoto }, { submit: false });
    const summary = pendingSyncSummary({
      drafts: [synced.draft], outbox: [], voiceQueue: [],
    });
    expect(summary.hasPending).toBe(false);
    const doLogout = jest.fn(async () => {});
    await guardedLogout(summary, false, doLogout);
    expect(doLogout).toHaveBeenCalledTimes(1);
  });

  it('logout with pending work requires explicit discard confirmation', async () => {
    const summary = pendingSyncSummary({
      drafts: [offlineDraft()], outbox: [], voiceQueue: [],
    });
    const doLogout = jest.fn(async () => {});
    await guardedLogout(summary, true, doLogout); // user confirmed discard
    expect(doLogout).toHaveBeenCalledTimes(1);
  });

});
