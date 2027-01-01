/**
 * Pending-sync accounting for the logout guard — pure logic, unit-tested.
 *
 * Logout wipes drafts/outbox/voice queue and deletes the offline
 * encryption key (shared-device safety), so anything not yet confirmed by
 * the server would be permanently lost. Logout must therefore be blocked
 * (with counts) while pending sync exists, unless the user explicitly
 * confirms discarding it after being told exactly what will be lost.
 */
import { draftFingerprint } from './offlineSync';
import { OutboxOp, pendingCount } from './outbox';
import { Draft } from './types';
import { QueuedVoiceRemark } from '../voice/queue';

export interface PendingSyncSummary {
  /** Local drafts with content the server has not confirmed. */
  drafts: number;
  /** Outbox ops queued/sending/failed/conflict. */
  outbox: number;
  /** Queued voice remarks not yet on the server. */
  voice: number;
  /** Queued NCR CAPA completions (KEYS.ncrQueue) — wiped on logout. */
  ncr: number;
  /** Queued IQC submissions (KEYS.iqcQueue) — wiped on logout. */
  iqc: number;
  total: number;
  hasPending: boolean;
}

/** A draft counts as unsynced when the server cannot reproduce it:
 * never created, queued for submit, in conflict, holding local-only
 * photos, or edited since the last confirmed sync fingerprint. A draft
 * whose content was fully pushed (fingerprint recorded by sync) and that
 * exists on the server is safe to wipe locally — it stays resumable from
 * the server draft list. Drafts from before fingerprint tracking have no
 * fingerprint and are conservatively counted. */
export function draftNeedsSync(d: Draft): boolean {
  if (d.queuedSubmit || d.syncConflict) return true;
  if (!d.serverId) return true;
  if (d.photoUris.some((p) => !p.serverPhotoId)) return true;
  if (d.deletedServerPhotoIds?.length) return true; // photo deletions not yet propagated
  // Edited since the last confirmed push (or never pushed): fingerprint
  // of current content no longer matches what the server confirmed.
  return d.lastSyncedFingerprint !== draftFingerprint(d);
}

export function pendingSyncSummary(input: {
  drafts: Draft[]; outbox: OutboxOp[]; voiceQueue: QueuedVoiceRemark[];
  ncrQueue?: unknown[]; iqcQueue?: unknown[];
}): PendingSyncSummary {
  const drafts = input.drafts.filter(draftNeedsSync).length;
  const outbox = pendingCount(input.outbox);
  const voice = input.voiceQueue.length;
  const ncr = input.ncrQueue?.length ?? 0;
  const iqc = input.iqcQueue?.length ?? 0;
  const total = drafts + outbox + voice + ncr + iqc;
  return { drafts, outbox, voice, ncr, iqc, total,
    hasPending: total > 0 };
}

/** Auto-sync trigger predicate: only work the user explicitly queued
 * (offline submit ops, queued voice remarks) auto-syncs when the app
 * foregrounds / connectivity returns / on the retry timer. A merely
 * edited in-progress draft is NOT auto-pushed — the inspector may
 * still be typing, and manual Sync now remains the explicit push. */
export function shouldAutoSync(input: {
  drafts: Draft[]; outbox: OutboxOp[]; voiceQueue: QueuedVoiceRemark[];
}): boolean {
  return pendingCount(input.outbox) > 0
    || input.voiceQueue.length > 0
    || input.drafts.some((d) => d.queuedSubmit);
}

export function pendingSyncMessage(s: PendingSyncSummary): string {
  const parts: string[] = [];
  if (s.drafts) parts.push(`${s.drafts} unsynced draft(s)`);
  if (s.outbox) parts.push(`${s.outbox} queued sync item(s)`);
  if (s.voice) parts.push(`${s.voice} queued voice remark(s)`);
  if (s.ncr) parts.push(`${s.ncr} queued NCR completion(s)`);
  if (s.iqc) parts.push(`${s.iqc} queued IQC submission(s)`);
  return `${parts.join(', ')} on this device have not reached the server. `
    + 'Continuing permanently deletes them from this device. '
    + 'Sync first (previous user), or explicitly discard them.';
}

/** Thrown by logout() when pending sync exists and the caller did not pass
 * an explicit discard confirmation. Carries the counts for the UI. */
export class PendingSyncError extends Error {
  summary: PendingSyncSummary;
  constructor(summary: PendingSyncSummary) {
    super(pendingSyncMessage(summary));
    this.name = 'PendingSyncError';
    this.summary = summary;
  }
}

/** Execute logout only when nothing unsynced would be destroyed, or the
 * user explicitly confirmed discarding it (force). The store passes its
 * real revocation+wipe as doLogout; blocked logout never calls it, so
 * the session and all local work stay intact. */
export async function guardedLogout(
  summary: PendingSyncSummary, force: boolean,
  doLogout: () => Promise<void>,
): Promise<void> {
  if (summary.hasPending && !force) throw new PendingSyncError(summary);
  await doLogout();
}

