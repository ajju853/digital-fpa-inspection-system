/** Regression tests for the 2026-12-29 mobile bugfix batch:
 * 1 patrol Start/Open dead-end, 2 photo_required never-captured vs
 * captured-not-uploaded, 3 Submit-anyway hard-gate bypass,
 * 4 NCR/IQC global auto-sync + quarantine, 5 readiness pass rate. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(),
  clearApiCache: jest.fn(),
  getBase: jest.fn(async () => 'http://localhost/api/v1'),
  ApiError: class ApiError extends Error {
    status: number; code: string;
    constructor(status: number, code: string, message: string) {
      super(message); this.status = status; this.code = code;
    }
  },
}));
jest.mock('../src/lib/storage', () => {
  const store = new Map<string, unknown>();
  return {
    __store: store,
    KEYS: {
      ncrQueue: 'fpa_ncr_queue_v1', iqcQueue: 'fpa_iqc_queue_v1',
      userCache: 'fpa_user_v1',
    },
    getJSON: jest.fn(async (key: string, fallback: unknown) =>
      (store.has(key) ? store.get(key) : fallback)),
    setJSON: jest.fn(async (key: string, value: unknown) => {
      store.set(key, value);
    }),
    currentWipeEpoch: jest.fn(() => 0),
    tokens: { getAccess: jest.fn(async () => 'token') },
  };
});
jest.mock('../src/lib/photoVault', () => ({
  deleteVaultPhoto: jest.fn(async () => {}),
  persistCapturedPhoto: jest.fn(async () => 'vault://proof.enc'),
  resolvePhotoForUse: jest.fn(async (uri: string) => ({
    uri, cleanup: async () => {},
  })),
}));

import * as fs from 'fs';
import * as path from 'path';
import { api } from '../src/lib/api';
import {
  hardMissingItems, isSyncResolvableMissing, missingItems,
} from '../src/lib/completeness';
import { fetchPatrolDraft, inspectionToDraft } from '../src/lib/patrol';
import {
  completeActionOfflineSafe, flushQueue,
} from '../src/lib/ncr';
import { flushIqcQueue, queueIqcOffline } from '../src/lib/sqm';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const store: Map<string, unknown> =
  require('../src/lib/storage').__store;
const apiMock = api as jest.Mock;
const read = (rel: string) => fs.readFileSync(
  path.join(__dirname, '..', rel), 'utf8');

beforeEach(() => {
  store.clear();
  apiMock.mockReset();
});

/* ---------------- 2 + 3: completeness / hard gates ---------------- */

const baseDraft = (over: Record<string, unknown> = {}): any => ({
  machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' },
  batchLot: 'L1', serverId: 's1', gradeId: 'g1',
  barcodes: ['INTERNAL', 'EXTERNAL', 'BIN_CARD'].map((t) => ({
    barcode_type: t, value: 'ABC12345', scan_source: 'SCAN',
  })),
  checkpoints: [{
    checkpoint_id: 'c1', code: 'CP-01', is_required: true,
    is_enabled: true, photo_required: true,
  }],
  results: { c1: { checkpoint_id: 'c1', result_value: 'OK' } },
  photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']
    .map((t, i) => ({
      uri: `file://${i}.jpg`, photo_type: t, serverPhotoId: `p${i}`,
    })),
  ...over,
});

describe('photo_required: never-captured vs captured-not-uploaded', () => {
  it('never captured is a HARD blocker (not sync-resolvable)', () => {
    const d = baseDraft();
    const m = missingItems(d);
    expect(m.some((x) => x.includes('Photo required')
      && x.includes('capture in checkpoint detail'))).toBe(true);
    expect(hardMissingItems(d).some(
      (x) => x.includes('Photo required'))).toBe(true);
    expect(m.filter(isSyncResolvableMissing)
      .some((x) => x.includes('Photo required'))).toBe(false);
  });

  it('captured but not uploaded is sync-resolvable only', () => {
    const d = baseDraft({
      photoUris: [...baseDraft().photoUris, {
        uri: 'file://cp.jpg', photo_type: 'CHECKPOINT',
        checkpoint_id: 'c1',
      }],
    });
    const m = missingItems(d);
    expect(m.some((x) => x.includes('Photo required')
      && x.includes('not uploaded yet'))).toBe(true);
    expect(hardMissingItems(d)).toEqual([]);
  });

  it('uploaded photo satisfies the gate completely', () => {
    const d = baseDraft({
      photoUris: [...baseDraft().photoUris, {
        uri: 'file://cp.jpg', photo_type: 'CHECKPOINT',
        checkpoint_id: 'c1', serverPhotoId: 'srv1',
      }],
    });
    expect(missingItems(d)).toEqual([]);
  });

  it('mixed: one never-captured + one not-uploaded keeps hard item', () => {
    const d = baseDraft({
      checkpoints: [
        { checkpoint_id: 'c1', code: 'CP-01', is_required: true,
          is_enabled: true, photo_required: true },
        { checkpoint_id: 'c2', code: 'CP-02', is_required: true,
          is_enabled: true, photo_required: true },
      ],
      results: {
        c1: { checkpoint_id: 'c1', result_value: 'OK' },
        c2: { checkpoint_id: 'c2', result_value: 'OK' },
      },
      photoUris: [...baseDraft().photoUris, {
        uri: 'file://cp2.jpg', photo_type: 'CHECKPOINT',
        checkpoint_id: 'c2',
      }],
    });
    const hard = hardMissingItems(d);
    expect(hard).toHaveLength(1);
    expect(hard[0]).toContain('CP-01');
    expect(hard[0]).not.toContain('CP-02');
  });

  it('NG defect photo never captured is hard; captured is not', () => {
    const ng = baseDraft({
      checkpoints: [{ checkpoint_id: 'c1', code: 'CP-01',
        is_required: true, is_enabled: true, photo_required: false }],
      results: { c1: { checkpoint_id: 'c1', result_value: 'NG',
        remark: 'scratch' } },
    });
    expect(hardMissingItems(ng).some(
      (x) => x.includes('NG defect photo'))).toBe(true);
    const captured = baseDraft({
      ...ng,
      photoUris: [...ng.photoUris, {
        uri: 'file://ng.jpg', photo_type: 'CHECKPOINT',
        checkpoint_id: 'c1',
      }],
    });
    expect(hardMissingItems(captured)).toEqual([]);
  });
});

describe('submit/summary hard gates (no Submit anyway)', () => {
  it('submit.tsx has no bypass and uses hardMissingItems', () => {
    const s = read('app/submit.tsx');
    expect(s).not.toContain('Submit anyway');
    expect(s).toContain('hardMissingItems(draft)');
    expect(s).toContain('disabled={!!blockedReason}');
  });
  it('summary.tsx uses the same hard-gate classification', () => {
    const s = read('app/summary.tsx');
    expect(s).toContain('hardMissingItems(draft)');
    expect(s).not.toContain("(capture + upload)");
  });
});

/* ---------------- 1: patrol hydration ---------------- */

const patrolInspection = (over: Record<string, unknown> = {}): any => ({
  id: 'insp-1', status: 'DRAFT', version: 3,
  inspection_kind: 'PATROL', batch_lot: null,
  machine_id: 'm1', part_revision_id: 'rev1',
  surface_grade_id: null,
  machine: { id: 'm1', code: 'MC-01', name: 'Moulding 1' },
  part: { id: 'p1', part_number: 'PN-1', name: 'Cover',
    revision_code: 'B', part_revision_id: 'rev1' },
  area_name: 'Moulding',
  checkpoints: [
    { checkpoint_id: 'c2', code: 'CP-02', label: 'Two',
      is_enabled: true, is_required: true, sort_order: 2,
      result_value: 'NG', remark: 'flash', numeric_value: null },
    { checkpoint_id: 'c1', code: 'CP-01', label: 'One',
      is_enabled: true, is_required: true, sort_order: 1,
      result_value: 'OK', remark: null, numeric_value: null },
    { checkpoint_id: 'cX', code: 'CP-X', label: 'Off',
      is_enabled: false, is_required: false, sort_order: 3,
      result_value: null },
  ],
  barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1',
    scan_source: 'SCAN' }],
  photos: [
    { id: 'ph-ready', photo_type: 'CHECKPOINT', checkpoint_id: 'c2',
      upload_status: 'READY' },
    { id: 'ph-pending', photo_type: 'GENERAL', checkpoint_id: null,
      upload_status: 'PENDING' },
  ],
  ...over,
});

describe('patrol inspection -> checklist draft hydration', () => {
  it('maps identity, sorted enabled checkpoints, results, photos', () => {
    const d = inspectionToDraft(patrolInspection(), null, 123);
    expect(d.serverId).toBe('insp-1');
    expect(d.version).toBe(3);
    expect(d.inspectionKind).toBe('PATROL');
    expect(d.machine?.code).toBe('MC-01');
    expect(d.part?.part_number).toBe('PN-1');
    expect(d.revision?.id).toBe('rev1');
    expect(d.batchLot).toBe('');
    expect(d.checkpoints.map((c) => c.checkpoint_id))
      .toEqual(['c1', 'c2']);
    expect(d.results.c1.result_value).toBe('OK');
    expect(d.results.c2).toMatchObject(
      { result_value: 'NG', remark: 'flash' });
    expect(d.barcodes).toHaveLength(1);
    // Only READY server photos become evidence entries.
    expect(d.photoUris).toEqual([expect.objectContaining({
      serverPhotoId: 'ph-ready', checkpoint_id: 'c2',
    })]);
    expect(d.localId).toBeTruthy();
    expect(d.idempotencyKey).toBeTruthy();
    expect(d.updatedAt).toBe(123);
  });

  it('existing local draft edits are preserved, not clobbered', () => {
    const existing: any = {
      localId: 'draft-local', ownerId: 'u1', serverId: 'insp-1',
      version: 3, batchLot: 'LOT-9', gradeId: 'g-local',
      machine: { id: 'm1', name: 'Moulding 1' },
      part: { id: 'p1', part_number: 'PN-1', name: 'Cover',
        revisions: [] },
      revision: { id: 'rev1', revision_code: 'B' },
      barcodes: [{ barcode_type: 'EXTERNAL', value: 'EXT-9',
        scan_source: 'SCAN' }],
      checkpoints: [],
      results: { c1: { checkpoint_id: 'c1', result_value: 'NG',
        remark: 'local unsynced' } },
      photoUris: [{ uri: 'vault://local.enc',
        photo_type: 'CHECKPOINT', checkpoint_id: 'c1' }],
      idempotencyKey: 'idem-local', clientInspectionId: 'insp-1',
      updatedAt: 1,
    };
    const d = inspectionToDraft(patrolInspection(), existing, 456);
    expect(d.localId).toBe('draft-local');
    expect(d.ownerId).toBe('u1');
    expect(d.idempotencyKey).toBe('idem-local');
    expect(d.batchLot).toBe('LOT-9');
    expect(d.gradeId).toBe('g-local');
    expect(d.results.c1.remark).toBe('local unsynced');
    expect(d.barcodes[0].value).toBe('EXT-9');
    // Local photo kept + server READY photo merged in.
    expect(d.photoUris.map((p) => p.uri || p.serverPhotoId))
      .toEqual(['vault://local.enc', 'ph-ready']);
    // Server template still refreshes the checkpoint list.
    expect(d.checkpoints.map((c) => c.checkpoint_id))
      .toEqual(['c1', 'c2']);
  });

  it('fetchPatrolDraft refuses a non-DRAFT patrol inspection', async () => {
    apiMock.mockResolvedValue(patrolInspection(
      { status: 'APPROVED' }));
    await expect(fetchPatrolDraft('insp-1'))
      .rejects.toThrow('can no longer be edited');
  });

  it('patrol screen routes Start/Open to checklist, not detail', () => {
    const s = read('app/patrol.tsx');
    expect(s).toContain('fetchPatrolDraft');
    expect(s).toContain("router.push('/checklist'");
    expect(s).not.toContain("pathname: '/detail/[id]'");
    expect(s).toContain('setDraft(draft)');
  });

  it('part-info never re-POSTs a server-created draft', () => {
    const s = read('app/part-info.tsx');
    expect(s).toContain('if (prepared.serverId)');
    expect(s).toContain("method: 'PATCH'");
    expect(s).toContain("t('partInfo.partLockedBody')");
  });
});

/* ---------------- 4: NCR/IQC global auto-sync ---------------- */

const ncrOp = (id: string, owner?: string | null,
  extra: Record<string, unknown> = {}): any => ({
  client_event_id: id, action_id: `a-${id}`, ncr_number: 'NCR-1',
  completion_note: 'done', photo_uri: null, queued_at: 1,
  ...(owner === undefined ? {} : { owner_id: owner }), ...extra,
});

describe('NCR queue owner-scoped flush (quarantine)', () => {
  it('auto flush sends only own stamped items', async () => {
    store.set('fpa_ncr_queue_v1',
      [ncrOp('own', 'u1'), ncrOp('foreign', 'u2'), ncrOp('legacy')]);
    apiMock.mockResolvedValue({ id: 'a-own', status: 'DONE' });
    const r = await flushQueue(
      { ownerId: 'u1', skipFailed: true });
    expect(r.sent).toBe(1);
    expect(r.remaining).toBe(2);
    expect(apiMock).toHaveBeenCalledTimes(1);
    expect(apiMock.mock.calls[0][0]).toContain('/a-own/');
    const left = store.get('fpa_ncr_queue_v1') as any[];
    expect(left.map((q) => q.client_event_id))
      .toEqual(['foreign', 'legacy']);
  });

  it('explicit screen flush also sends legacy, never foreign',
    async () => {
      store.set('fpa_ncr_queue_v1',
        [ncrOp('foreign', 'u2'), ncrOp('legacy')]);
      apiMock.mockResolvedValue({ id: 'x', status: 'DONE' });
      const r = await flushQueue(
        { ownerId: 'u1', includeLegacy: true });
      expect(r.sent).toBe(1);
      expect(r.remaining).toBe(1);
      expect(apiMock.mock.calls[0][0]).toContain('/a-legacy/');
    });

  it('skipFailed leaves 4xx-failed items for explicit retry',
    async () => {
      store.set('fpa_ncr_queue_v1',
        [ncrOp('own', 'u1', { last_error: '422 refused' })]);
      apiMock.mockResolvedValue({ id: 'x', status: 'DONE' });
      expect((await flushQueue(
        { ownerId: 'u1', skipFailed: true })).sent).toBe(0);
      expect(apiMock).not.toHaveBeenCalled();
      expect((await flushQueue({ ownerId: 'u1' })).sent).toBe(1);
    });

  it('isCurrent false stops the flush (logout/switch)', async () => {
    store.set('fpa_ncr_queue_v1', [ncrOp('own', 'u1')]);
    apiMock.mockResolvedValue({ id: 'x', status: 'DONE' });
    const r = await flushQueue(
      { ownerId: 'u1', isCurrent: () => false });
    expect(r.sent).toBe(0);
    expect(apiMock).not.toHaveBeenCalled();
  });

  it('queueing stamps the owner', async () => {
    const { ApiError } = require('../src/lib/api');
    apiMock.mockRejectedValue(new ApiError(0, 'NETWORK', 'offline'));
    const action: any = {
      id: 'a1', ncr_number: 'NCR-1', action_type: 'CORRECTION',
      completion_note: null, evidence_photo_key: null,
    };
    const r = await completeActionOfflineSafe(
      action, 'done', null, 'u7');
    expect(r.queued).toBe(true);
    const q = store.get('fpa_ncr_queue_v1') as any[];
    expect(q[0].owner_id).toBe('u7');
  });
});

const iqcItem = (id: string, owner?: string | null): any => ({
  client_event_id: id, internal_lot_code: `MAT-2026-${id}`,
  results: [], sample_qty: 1, inspected_qty: 1, rejected_qty: 0,
  photos: [], queued_at: 1,
  ...(owner === undefined ? {} : { owner_id: owner }),
});

describe('IQC queue owner-scoped flush (quarantine)', () => {
  it('auto flush submits only own stamped items', async () => {
    store.set('fpa_iqc_queue_v1',
      [iqcItem('own', 'u1'), iqcItem('foreign', 'u2'),
        iqcItem('legacy')]);
    apiMock.mockImplementation(async (path: string) => {
      if (path === '/sqm/iqc') {
        return { id: 'iqc-1', verdict: 'DRAFT',
          iqc_number: 'IQC-1', internal_lot_code: 'MAT-2026-own' };
      }
      if (path.endsWith('/submit')) {
        return { id: 'iqc-1', verdict: 'ACCEPTED',
          iqc_number: 'IQC-1', internal_lot_code: 'MAT-2026-own' };
      }
      return { id: 'iqc-1', verdict: 'DRAFT' };
    });
    const r = await flushIqcQueue({ ownerId: 'u1' });
    expect(r.done).toHaveLength(1);
    expect(r.remaining).toBe(2);
    const creates = apiMock.mock.calls
      .filter((c) => c[0] === '/sqm/iqc');
    expect(creates).toHaveLength(1);
    expect(creates[0][1].body.internal_lot_code)
      .toBe('MAT-2026-own');
    const left = store.get('fpa_iqc_queue_v1') as any[];
    expect(left.map((q) => q.client_event_id))
      .toEqual(['foreign', 'legacy']);
  });

  it('queueIqcOffline stamps owner from cached user', async () => {
    store.set('fpa_user_v1', { id: 'u9' });
    await queueIqcOffline(iqcItem('new'));
    const q = store.get('fpa_iqc_queue_v1') as any[];
    expect(q[0].owner_id).toBe('u9');
  });

  it('store auto-sync flushes both queues globally', () => {
    const s = read('src/lib/store.tsx');
    expect(s).toContain('flushNcrQueue({ ownerId');
    expect(s).toContain('flushIqcQueue({ ownerId');
    expect(s).toContain('skipFailed: true');
    // Logout wipe covers the IQC queue too.
    expect(read('src/lib/storage.ts'))
      .toContain('KEYS.ncrQueue, KEYS.iqcQueue');
  });
});

/* ---------------- 5: readiness pass rate + a11y ---------------- */

describe('detail readiness pass rate / Grade-ID a11y', () => {
  it('denominator is all enabled checkpoints, pending named', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).toContain('okCount / enabled.length');
    expect(s).not.toContain('okCount / checkedCount');
    expect(s).toContain("t('detail.passedOf', { total: enabled.length, pending: pendingCount");
  });
  it('Grade / ID tile a11y matches its visible label/value', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).toContain("a11y: t('detail.gradeIdA11y'");
    expect(s).toContain("label: t('detail.gradeId')");
    expect(s).not.toContain('Reviews, ${(insp.reviews');
  });
});
