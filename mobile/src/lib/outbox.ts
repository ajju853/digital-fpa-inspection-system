/**
 * Offline outbox — pure logic, zero React Native imports (unit-tested).
 * Rules: idempotency-key dedupe, FIFO, exponential backoff, conflict (409)
 * stops auto-retry, an offline-queued submit is NEVER "approved".
 */
import { hexEncode, randomBytes } from './crypto';

export type OpKind = 'create_inspection' | 'update_checkpoints' | 'update_barcodes' | 'set_grade' | 'submit_inspection';
export type OpState = 'queued' | 'sending' | 'failed' | 'conflict' | 'done';
export interface OutboxOp {
  id: string; kind: OpKind; inspectionLocalId: string;
  idempotencyKey: string; payload: Record<string, unknown>;
  state: OpState; attempts: number; nextAttemptAt: number;
  createdAt: number; lastError?: string;
}
export const MAX_ATTEMPTS = 8;
export function backoffMs(attempts: number): number {
  return Math.min(60_000, 1000 * 2 ** Math.max(0, attempts - 1));
}
/** CSPRNG suffix (WebCrypto or registered expo-crypto source);
 * Math.random only when no CSPRNG exists at all. Idempotency keys
 * must not be predictable/collidable across devices sharing a user
 * account — a collision makes the backend replay/reject another
 * draft's create/submit. */
function randomSuffix(bytes: number): string {
  try { return hexEncode(randomBytes(bytes)); } catch {
    return Math.random().toString(36).slice(2, 2 + bytes * 2);
  }
}
export function newId(prefix = 'op'): string {
  return `${prefix}_${Date.now().toString(36)}_${randomSuffix(6)}`;
}
export function newIdempotencyKey(): string {
  return `idem_${Date.now().toString(36)}_${randomSuffix(12)}`;
}
/** Enqueue with dedupe: same idempotencyKey already in the outbox (any
 * state — incl. conflict/failed awaiting manual retry) → no-op, so a
 * duplicate submit tap can never create a second op for one inspection. */
export function enqueue(queue: OutboxOp[], op: Omit<OutboxOp, 'state' | 'attempts' | 'nextAttemptAt' | 'createdAt'>, now = Date.now()): OutboxOp[] {
  if (queue.some((q) => q.idempotencyKey === op.idempotencyKey)) return queue;
  return [...queue, { ...op, state: 'queued', attempts: 0, nextAttemptAt: now, createdAt: now }];
}
/** Next op eligible to send (FIFO, respects backoff, skips conflict/failed-exhausted). */
export function nextEligible(queue: OutboxOp[], now = Date.now()): OutboxOp | null {
  const sorted = [...queue].sort((a, b) => a.createdAt - b.createdAt);
  return sorted.find((q) => q.state === 'queued' && q.nextAttemptAt <= now && q.attempts < MAX_ATTEMPTS) ?? null;
}
/** Crash/kill recovery: an op persisted as 'sending' was never confirmed.
 * Reset to 'queued' on load or it would be stuck forever (nextEligible only
 * picks 'queued'). Idempotency key makes the retry safe. */
export function recoverStuckSending(queue: OutboxOp[], now = Date.now()): OutboxOp[] {
  return queue.map((q) => (q.state === 'sending' ? { ...q, state: 'queued' as OpState, nextAttemptAt: Math.min(q.nextAttemptAt, now) } : q));
}
export function markSending(queue: OutboxOp[], id: string): OutboxOp[] {
  return queue.map((q) => (q.id === id ? { ...q, state: 'sending' as OpState } : q));
}
export function markDone(queue: OutboxOp[], id: string): OutboxOp[] {
  return queue.filter((q) => q.id !== id);
}
/** Failure: 409 and other deterministic 4xx (422 incomplete, 403, 404,
 * 401 session) → conflict (needs human, no auto-retry — retrying the
 * identical payload can never succeed and each attempt blocked the
 * FIFO head for later drafts); transient failures (network, 408, 429,
 * 5xx) → backoff retry. Manual retry re-queues conflict ops. */
export function markFailed(queue: OutboxOp[], id: string, error: string, httpStatus?: number, now = Date.now()): OutboxOp[] {
  return queue.map((q) => {
    if (q.id !== id) return q;
    // Network failure (status 0): the server never saw the op, so it
    // must not burn MAX_ATTEMPTS — 8 auto-sync ticks offline used to
    // park a perfectly good queued submit as 'failed' forever.
    // Backoff still applies so a dead connection is not hammered.
    if (httpStatus === 0) {
      return { ...q, state: 'queued' as OpState, lastError: error,
        nextAttemptAt: now + backoffMs(q.attempts + 1) };
    }
    const attempts = q.attempts + 1;
    if (httpStatus === 409
      || (httpStatus !== undefined && httpStatus >= 400 && httpStatus < 500
        && httpStatus !== 408 && httpStatus !== 429)) {
      return { ...q, state: 'conflict' as OpState, attempts, lastError: error };
    }
    if (attempts >= MAX_ATTEMPTS) return { ...q, state: 'failed' as OpState, attempts, lastError: error };
    return { ...q, state: 'queued' as OpState, attempts, lastError: error, nextAttemptAt: now + backoffMs(attempts) };
  });
}
/** Connectivity is back: revive ops parked as 'failed' by network
 * errors (pre-fix queues, or a failure recorded without a status)
 * so they drain without a manual retry tap. Conflict ops and
 * server-refused failures stay parked for a human. */
export function resetNetworkFailedOps(
  queue: OutboxOp[], now = Date.now(),
): OutboxOp[] {
  return queue.map((q) => (q.state === 'failed'
    && /cannot reach server|no connection|network/i
      .test(q.lastError ?? '')
    ? { ...q, state: 'queued' as OpState, attempts: 0,
        nextAttemptAt: now, lastError: undefined }
    : q));
}
/** Manual retry resets failed/conflict ops. */
export function retryOp(queue: OutboxOp[], id: string, now = Date.now()): OutboxOp[] {
  return queue.map((q) => (q.id === id ? { ...q, state: 'queued' as OpState, attempts: 0, nextAttemptAt: now, lastError: undefined } : q));
}
export function pendingCount(queue: OutboxOp[]): number {
  return queue.filter((q) => q.state === 'queued' || q.state === 'sending' || q.state === 'failed' || q.state === 'conflict').length;
}
/** Display status for a locally-queued inspection — never APPROVED offline. */
export function offlineDisplayStatus(hasQueuedSubmit: boolean, serverStatus?: string | null): string {
  if (hasQueuedSubmit) return 'PENDING SYNC — NOT APPROVED';
  return serverStatus ?? 'DRAFT (LOCAL)';
}
/** Local ids whose queued submit the server confirmed during a drain
 * (op present before, gone after — markDone removes it; conflict/failed
 * ops stay). Their drafts must leave the resumable list, otherwise a
 * synced inspection shows "PENDING SYNC — NOT APPROVED" forever. */
export function syncedSubmitLocalIds(before: OutboxOp[], after: OutboxOp[]): string[] {
  const remaining = new Set(after.map((q) => q.id));
  return before
    .filter((q) => q.kind === 'submit_inspection' && !remaining.has(q.id))
    .map((q) => q.inspectionLocalId);
}
export type Executor = (op: OutboxOp) => Promise<void>;
/** Drain eligible ops sequentially. A transient failure (network,
 * 408/429, 5xx) stops the drain to preserve FIFO order and avoid
 * hammering a dead connection. A deterministic conflict/4xx op is
 * parked as `conflict` and the drain CONTINUES with other
 * inspections' ops — one draft needing human review must not block
 * every later draft's sync until the user taps Sync again. Later ops
 * for the SAME inspection as a conflicted op are skipped this drain. */
export async function drain(queue: OutboxOp[], exec: Executor, now = Date.now()): Promise<{ queue: OutboxOp[]; sent: number }> {
  // Single FIFO pass. Eligibility of an unprocessed op never changes
  // during a drain (only processed ops change state, and the blocked
  // set only grows), so scanning the createdAt-sorted queue once is
  // exactly equivalent to repeatedly picking the earliest eligible op
  // — without re-sorting and re-mapping the whole queue per op
  // (previously O(n^2 log n) allocations on every Sync-now drain).
  // Returned queue preserves the input order; untouched ops keep
  // their identity, done ops are removed, failed ops are replaced.
  let sent = 0;
  const blockedInspections = new Set<string>();
  const updates = new Map<string, OutboxOp | null>(); // null = done/removed
  const ordered = [...queue].sort((a, b) => a.createdAt - b.createdAt);
  for (const op of ordered) {
    if (op.state !== 'queued' || op.nextAttemptAt > now
      || op.attempts >= MAX_ATTEMPTS
      || blockedInspections.has(op.inspectionLocalId)) continue;
    try { await exec(op); updates.set(op.id, null); sent += 1; }
    catch (e: any) {
      const [parked] = markFailed([op], op.id,
        String(e?.message ?? 'sync failed'), e?.status, now);
      updates.set(op.id, parked);
      if (parked.state !== 'conflict') break; // transient: preserve FIFO
      blockedInspections.add(op.inspectionLocalId);
    }
  }
  if (!updates.size) return { queue, sent };
  const q = queue.flatMap((op) => {
    if (!updates.has(op.id)) return [op];
    const next = updates.get(op.id);
    return next ? [next] : [];
  });
  return { queue: q, sent };
}

/** Apply a drain result to the resumable drafts list (behavioral core
 * of the store's post-sync cleanup, FPA-QA-020): drafts whose queued
 * submit the server confirmed leave the list, and the active draft is
 * cleared if it was one of them. Conflict/failed drafts stay. */
export function applySyncedSubmitCleanup<T extends { localId: string }>(
  drafts: T[], activeLocalId: string | null,
  before: OutboxOp[], after: OutboxOp[],
): { drafts: T[]; activeLocalId: string | null; removedLocalIds: string[] } {
  const removedLocalIds = syncedSubmitLocalIds(before, after);
  if (!removedLocalIds.length) return { drafts, activeLocalId, removedLocalIds };
  return {
    drafts: drafts.filter((d) => !removedLocalIds.includes(d.localId)),
    activeLocalId: activeLocalId && removedLocalIds.includes(activeLocalId)
      ? null : activeLocalId,
    removedLocalIds,
  };
}
