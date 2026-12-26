import { enqueue, nextEligible, markFailed, markDone, retryOp, drain, backoffMs, offlineDisplayStatus, pendingCount, OutboxOp } from '../src/lib/outbox';

const base = (key: string) => ({ id: `id_${key}`, kind: 'submit_inspection' as const, inspectionLocalId: 'loc1', idempotencyKey: key, payload: {} });

describe('outbox', () => {
  it('dedupes by idempotency key', () => {
    let q: OutboxOp[] = enqueue([], base('k1'), 1000);
    q = enqueue(q, base('k1'), 2000);
    expect(q).toHaveLength(1);
    q = enqueue(q, base('k2'), 2000);
    expect(q).toHaveLength(2);
  });
  it('FIFO + backoff eligibility', () => {
    let q = enqueue(enqueue([], base('a'), 0), base('b'), 10);
    expect(nextEligible(q, 20)?.idempotencyKey).toBe('a');
    q = markFailed(q, 'id_a', 'net', undefined, 100);
    expect(nextEligible(q, 100)?.idempotencyKey).toBe('b'); // a backing off
    expect(backoffMs(1)).toBe(1000); expect(backoffMs(10)).toBe(60000);
  });
  it('409 becomes conflict, manual retry re-queues', () => {
    let q = enqueue([], base('c'), 0);
    q = markFailed(q, 'id_c', 'version conflict', 409, 0);
    expect(q[0].state).toBe('conflict');
    expect(nextEligible(q, 999999)).toBeNull();
    q = retryOp(q, 'id_c', 5000);
    expect(q[0].state).toBe('queued'); expect(q[0].attempts).toBe(0);
  });
  it('drain sends in order and stops on failure', async () => {
    const q = enqueue(enqueue([], base('x'), 0), base('y'), 1);
    const seen: string[] = [];
    const r = await drain(q, async (op) => { seen.push(op.idempotencyKey); if (op.idempotencyKey === 'x') throw Object.assign(new Error('offline'), { status: 0 }); }, 100);
    expect(seen).toEqual(['x']); expect(r.sent).toBe(0); expect(pendingCount(r.queue)).toBe(2);
    const r2 = await drain(enqueue([], base('z'), 0), async () => {}, 100);
    expect(r2.sent).toBe(1); expect(r2.queue).toHaveLength(0);
  });
  it('offline submit is never shown approved', () => {
    expect(offlineDisplayStatus(true, 'APPROVED')).toContain('NOT APPROVED');
    expect(offlineDisplayStatus(false, 'APPROVED')).toBe('APPROVED');
    expect(markDone(enqueue([], base('d'), 0), 'id_d')).toHaveLength(0);
  });
});
