/** E2E agent 3/10 regression tests: offline→sync draft cleanup,
 * duplicate-submit dedupe in every outbox state, IST machine dates. */
import {
  applySyncedSubmitCleanup, drain, enqueue, markFailed,
  syncedSubmitLocalIds, OutboxOp,
} from '../src/lib/outbox';
import { machineFpaStatus } from '../src/lib/machines';

const op = (key: string, localId = 'loc1') => ({
  id: `id_${key}`, kind: 'submit_inspection' as const,
  inspectionLocalId: localId, idempotencyKey: key, payload: {},
});

describe('offline submit → sync cleanup', () => {
  it('synced submit localId is reported; conflict/failed ops are not', async () => {
    const before = enqueue(enqueue([], op('a', 'locA'), 0), op('b', 'locB'), 1);
    const { queue, sent } = await drain(before, async (o) => {
      if (o.idempotencyKey === 'b') throw Object.assign(new Error('conflict'), { status: 409 });
    }, 100);
    expect(sent).toBe(1);
    expect(syncedSubmitLocalIds(before, queue)).toEqual(['locA']);
    expect(queue[0].state).toBe('conflict');
  });
  it('nothing synced → no draft removed', () => {
    const q = enqueue([], op('a'), 0);
    expect(syncedSubmitLocalIds(q, q)).toEqual([]);
    expect(syncedSubmitLocalIds([], [])).toEqual([]);
  });
  it('synced drafts leave the resumable list; conflict + unrelated stay', async () => {
    // Behavioral (FPA-QA-020): run a real drain, then apply the same
    // cleanup the store applies — no source-string matching.
    const drafts = [{ localId: 'locA' }, { localId: 'locB' }, { localId: 'locC' }];
    const before = enqueue(enqueue([], op('a', 'locA'), 0), op('b', 'locB'), 1);
    const { queue } = await drain(before, async (o) => {
      if (o.idempotencyKey === 'b') throw Object.assign(new Error('conflict'), { status: 409 });
    }, 100);
    const cleaned = applySyncedSubmitCleanup(drafts, 'locA', before, queue);
    expect(cleaned.removedLocalIds).toEqual(['locA']);
    expect(cleaned.drafts.map((d) => d.localId)).toEqual(['locB', 'locC']);
    expect(cleaned.activeLocalId).toBeNull(); // active draft was synced
    // Active draft that did not sync is untouched.
    const kept = applySyncedSubmitCleanup(drafts, 'locB', before, queue);
    expect(kept.activeLocalId).toBe('locB');
    // No drain progress -> list identity preserved.
    const noop = applySyncedSubmitCleanup(drafts, 'locA', before, before);
    expect(noop.drafts).toBe(drafts);
    expect(noop.removedLocalIds).toEqual([]);
  });
});

describe('duplicate submit idempotency (outbox)', () => {
  it('same key deduped even when existing op is conflict or failed', () => {
    let q: OutboxOp[] = enqueue([], op('k'), 0);
    q = markFailed(q, 'id_k', 'version conflict', 409, 0);
    expect(q[0].state).toBe('conflict');
    expect(enqueue(q, op('k'), 10)).toHaveLength(1);
    let f: OutboxOp[] = enqueue([], op('f'), 0);
    // Network failures (status 0) never burn MAX_ATTEMPTS.
    for (let i = 0; i < 8; i++) f = markFailed(f, 'id_f', 'net', 0, i * 100000);
    expect(f[0].state).toBe('queued');
    expect(f[0].attempts).toBe(0);
    for (let i = 0; i < 8; i++) f = markFailed(f, 'id_f', 'srv', 503, i * 100000);
    expect(f[0].state).toBe('failed');
    expect(enqueue(f, op('f'), 10)).toHaveLength(1);
  });
});

describe('machine FPA status dates are IST DD/MM/YYYY', () => {
  // 2026-12-26T19:30Z = 27/12/2026 01:00 IST (26 Dec in UTC/device-west).
  const map: any = { m1: { machine_id: 'm1', status: 'APPROVED', created_at: '2026-12-26T19:30:00Z' } };
  it('today is judged on the IST calendar day', () => {
    const nowIst27 = new Date('2026-12-26T20:00:00Z'); // 27/12 01:30 IST
    expect(machineFpaStatus('m1', map, nowIst27).kind).toBe('today');
    const nowIst28 = new Date('2026-12-27T20:00:00Z'); // 28/12 IST
    const s = machineFpaStatus('m1', map, nowIst28);
    expect(s.kind).toBe('latest');
    expect(s.caption).toBe('Latest · 27/12/2026');
  });
});
