/**
 * Offline voice-remark queue (pure logic, unit-tested).
 *
 * Deliberately separate from the inspection submit outbox
 * (src/lib/outbox.ts): a queued voice remark must never block or be
 * confused with a queued submit, and its retry is idempotent via
 * client_mutation_id (server replays the original record). The
 * transcript is also written into the checkpoint remark in the local
 * draft immediately, so the NG-remark gate is satisfied offline and
 * the text survives even if this queue is never drained.
 */
import type { Locale } from '../i18n';
import type { VoiceSource } from './transcript';

export interface QueuedVoiceRemark {
  clientMutationId: string;
  /** Local draft id (resolves to serverId once the draft is created). */
  inspectionLocalId: string;
  inspectionServerId: string | null;
  checkpointId: string;
  checkpointCode: string;
  transcript: string;
  language: Locale;
  source: VoiceSource;
  attempts: number;
  createdAt: number;
  lastError?: string;
}

export const MAX_VOICE_ATTEMPTS = 8;

/** Enqueue with dedupe on clientMutationId (retry-safe). */
export function enqueueVoiceRemark(
  queue: QueuedVoiceRemark[], item: QueuedVoiceRemark,
): QueuedVoiceRemark[] {
  if (queue.some((q) => q.clientMutationId === item.clientMutationId)) {
    return queue;
  }
  return [...queue, item];
}

export function markVoiceFailed(
  queue: QueuedVoiceRemark[], clientMutationId: string, error: string,
): QueuedVoiceRemark[] {
  return queue.map((q) => (q.clientMutationId === clientMutationId
    ? { ...q, attempts: q.attempts + 1, lastError: error } : q));
}

export function removeVoiceRemark(
  queue: QueuedVoiceRemark[], clientMutationId: string,
): QueuedVoiceRemark[] {
  return queue.filter((q) => q.clientMutationId !== clientMutationId);
}

export type VoiceSender = (item: QueuedVoiceRemark) => Promise<void>;

/**
 * Drain FIFO. Stops at the first failure (offline / server error) so
 * order is preserved and a dead connection is not hammered; items
 * whose inspection has no server id yet are skipped (kept queued)
 * until the draft is created on the server. Exhausted items
 * (>= MAX_VOICE_ATTEMPTS) stay queued for manual retry via sync —
 * they are never silently dropped, because the transcript is
 * inspection evidence.
 */
export async function drainVoiceQueue(
  queue: QueuedVoiceRemark[],
  send: VoiceSender,
  resolveServerId: (item: QueuedVoiceRemark) => string | null,
): Promise<{ queue: QueuedVoiceRemark[]; sent: number }> {
  let q = [...queue];
  let sent = 0;
  for (const item of [...q].sort((a, b) => a.createdAt - b.createdAt)) {
    if (item.attempts >= MAX_VOICE_ATTEMPTS) continue;
    const serverId = item.inspectionServerId ?? resolveServerId(item);
    if (!serverId) continue; // draft not on server yet; keep queued
    try {
      await send({ ...item, inspectionServerId: serverId });
      q = removeVoiceRemark(q, item.clientMutationId);
      sent += 1;
    } catch (e: any) {
      q = markVoiceFailed(q, item.clientMutationId,
                          String(e?.message ?? 'sync failed'));
      // Deterministic 4xx (e.g. inspection already submitted, remark
      // rejected): park this item and keep draining later remarks —
      // breaking here head-of-line blocked the whole voice queue on
      // every sync. Transient failures (network/408/429/5xx) stop.
      const status = e?.status;
      if (!(typeof status === 'number' && status >= 400 && status < 500
        && status !== 408 && status !== 429)) break;
    }
  }
  return { queue: q, sent };
}

/** Manual retry: reset attempts so the next sync tries again. */
export function retryVoiceQueue(queue: QueuedVoiceRemark[]): QueuedVoiceRemark[] {
  return queue.map((q) => ({ ...q, attempts: 0, lastError: undefined }));
}
