/**
 * Scope-3 offline audit regressions (2026-12-27):
 * - grade/batch PATCH folded into expected server content (no false
 *   concurrent-edit conflict on submit version-drift retry)
 * - READY photo returned by idempotent create is not re-uploaded
 * - newUuid / idempotency keys use the registered native CSPRNG
 * - outbox + voice drains continue past deterministic conflicts
 */
import { ensureClientIds, newUuid, syncDraftInspection } from '../src/lib/offlineSync';
import { drain, enqueue, newIdempotencyKey, OutboxOp } from '../src/lib/outbox';
import { registerRandomSource } from '../src/lib/crypto';
import { drainVoiceQueue, QueuedVoiceRemark } from '../src/voice/queue';
import { Draft } from '../src/lib/types';

const CP1 = '11111111-1111-4111-8111-111111111111';
const MACHINE = '33333333-3333-4333-8333-333333333333';
const REV = '44444444-4444-4444-8444-444444444444';
const GRADE = '55555555-5555-4555-8555-555555555555';
const SERVER_ID = '66666666-6666-4666-8666-666666666666';

function draft(over: Partial<Draft> = {}): Draft {
  return ensureClientIds({
    localId: 'd1', batchLot: 'LOT-NEW',
    machine: { id: MACHINE, name: 'M1' },
    revision: { id: REV, revision_code: 'A', is_current: true },
    barcodes: [], gradeId: GRADE,
    checkpoints: [{ checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 }],
    results: { [CP1]: { checkpoint_id: CP1, result_value: 'OK' } },
    photoUris: [], idempotencyKey: 'idem_scope3', updatedAt: 1,
    serverId: SERVER_ID, version: 3, queuedSubmit: true,
    ...over,
  } as Draft);
}

describe('grade/batch expected-content (false conflict on version drift)', () => {
  it('submit 409 from pure version drift retries after grade/batch PATCH', async () => {
    // Server DRAFT still holds OLD batch/grade; sync PATCHes the new
    // ones, then submit hits a version bump (photo claim) -> 409.
    // Re-read shows exactly the pushed content, so retry must succeed,
    // not report a concurrent edit.
    let version = 3;
    let batch: string | null = 'LOT-OLD';
    let grade: string | null = null;
    let submitAttempts = 0;
    const insp = () => ({
      id: SERVER_ID, status: 'DRAFT', version,
      machine_id: MACHINE, part_revision_id: REV,
      batch_lot: batch, surface_grade_id: grade,
      checkpoints: [{ checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 }],
      results: [{ checkpoint_id: CP1, result_value: 'OK', numeric_value: null, remark: null, gauge_id: null }],
      barcodes: [], photos: [],
    });
    const api = async (path: string, opts: any = {}): Promise<any> => {
      const method = opts.method ?? 'GET';
      if (method === 'GET') return insp();
      if (path.endsWith('/checkpoints') || path.endsWith('/barcodes')) {
        version += 1; return insp();
      }
      if (method === 'PATCH') {
        batch = opts.body.batch_lot; grade = opts.body.surface_grade_id;
        version += 1; return insp();
      }
      if (path.endsWith('/submit')) {
        submitAttempts += 1;
        if (submitAttempts === 1) {
          version += 1; // pure drift, content untouched
          throw Object.assign(new Error('Version conflict'), { status: 409 });
        }
        expect(opts.body.expected_version).toBe(version);
        return { id: SERVER_ID, status: 'UNDER_REVIEW', version: version + 1, inspection_number: 'FPA-1' };
      }
      throw new Error(`unexpected ${method} ${path}`);
    };
    const res = await syncDraftInspection(draft(), {
      api, uploadPhoto: async () => ({}),
    }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(submitAttempts).toBe(2);
  });
});

describe('READY photo idempotency', () => {
  it('does not re-upload when idempotent create returns READY', async () => {
    const uploadPhoto = jest.fn(async () => ({}));
    let version = 3;
    const insp = () => ({
      id: SERVER_ID, status: 'DRAFT', version,
      machine_id: MACHINE, part_revision_id: REV,
      batch_lot: 'LOT-NEW', surface_grade_id: GRADE,
      checkpoints: [{ checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 }],
      results: [], barcodes: [], photos: [],
    });
    const api = async (path: string, opts: any = {}): Promise<any> => {
      const method = opts.method ?? 'GET';
      if (method === 'GET') return insp();
      if (path.endsWith('/photos')) {
        return { id: opts.body.id, upload_status: 'READY' };
      }
      if (path.endsWith('/submit')) return { status: 'APPROVED', version: version + 1 };
      version += 1; return insp();
    };
    const d = draft({
      photoUris: [{ uri: 'file:///gone.jpg', photo_type: 'GENERAL' }],
    });
    const res = await syncDraftInspection(d, { api, uploadPhoto }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(uploadPhoto).not.toHaveBeenCalled();
    expect(res.draft.photoUris[0].serverPhotoId).toBeTruthy();
  });
});

describe('CSPRNG identifiers', () => {
  it('newUuid and idempotency keys use the registered native source', () => {
    const desc = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true });
    let counter = 0;
    registerRandomSource((n) => Uint8Array.from({ length: n }, () => (counter += 1) & 0xff));
    try {
      // Bytes 1..16 with version/variant bits forced.
      expect(newUuid()).toBe('01020304-0506-4708-890a-0b0c0d0e0f10');
      counter = 0;
      expect(newIdempotencyKey()).toMatch(/^idem_[0-9a-z]+_0102030405060708090a0b0c$/);
    } finally {
      registerRandomSource(null);
      if (desc) Object.defineProperty(globalThis, 'crypto', desc);
    }
  });
});

describe('outbox drain past deterministic conflicts', () => {
  const op = (id: string, local: string, at: number): Omit<OutboxOp, 'state' | 'attempts' | 'nextAttemptAt' | 'createdAt'> => ({
    id, kind: 'submit_inspection', inspectionLocalId: local,
    idempotencyKey: `k-${id}`, payload: {},
  });
  it('conflict on one draft does not block later drafts; same-draft ops skipped', async () => {
    let q: OutboxOp[] = [];
    q = enqueue(q, op('a', 'draft-a', 1), 1);
    q = enqueue(q, op('a2', 'draft-a', 2), 2);
    q = enqueue(q, op('b', 'draft-b', 3), 3);
    const seen: string[] = [];
    const r = await drain(q, async (o) => {
      seen.push(o.id);
      if (o.id === 'a') throw Object.assign(new Error('conflict'), { status: 409 });
    }, 10);
    expect(seen).toEqual(['a', 'b']); // a2 skipped, b still synced
    expect(r.sent).toBe(1);
    expect(r.queue.find((x) => x.id === 'a')?.state).toBe('conflict');
    expect(r.queue.find((x) => x.id === 'a2')?.state).toBe('queued');
  });
  it('transient failure still stops the drain (FIFO preserved)', async () => {
    let q: OutboxOp[] = [];
    q = enqueue(q, op('a', 'draft-a', 1), 1);
    q = enqueue(q, op('b', 'draft-b', 2), 2);
    const seen: string[] = [];
    await drain(q, async (o) => {
      seen.push(o.id);
      throw Object.assign(new Error('offline'), { status: 0 });
    }, 10);
    expect(seen).toEqual(['a']);
  });
});

describe('voice queue drain past deterministic failures', () => {
  const item = (id: string, at: number): QueuedVoiceRemark => ({
    clientMutationId: id, inspectionLocalId: 'd1', inspectionServerId: 'srv1',
    checkpointId: CP1, checkpointCode: 'CP01', transcript: 't',
    language: 'en', source: 'MANUAL', attempts: 0, createdAt: at,
  });
  it('4xx item is parked, later remarks still send; network stops', async () => {
    const seen: string[] = [];
    const r = await drainVoiceQueue(
      [item('v1', 1), item('v2', 2)],
      async (i) => {
        seen.push(i.clientMutationId);
        if (i.clientMutationId === 'v1') {
          throw Object.assign(new Error('already submitted'), { status: 409 });
        }
      },
      () => 'srv1',
    );
    expect(seen).toEqual(['v1', 'v2']);
    expect(r.sent).toBe(1);
    expect(r.queue.map((x) => x.clientMutationId)).toEqual(['v1']);
    expect(r.queue[0].attempts).toBe(1);

    const seen2: string[] = [];
    await drainVoiceQueue(
      [item('v1', 1), item('v2', 2)],
      async (i) => {
        seen2.push(i.clientMutationId);
        throw Object.assign(new Error('offline'), { status: 0 });
      },
      () => 'srv1',
    );
    expect(seen2).toEqual(['v1']);
  });
});
