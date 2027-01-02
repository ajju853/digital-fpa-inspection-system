/**
 * NCR + 8D/CAPA (Phase 3) — mobile floor flow: my assigned CAPA
 * actions, mark done with photo proof, offline-safe queue.
 * Severity discipline: MINOR = correction/containment only;
 * MAJOR/CRITICAL = full 8D on web (desktop-first), mobile only
 * executes assigned actions. Backend RBAC/four-eyes authoritative.
 */
import { ApiError, api, apiMultipart } from './api';
import { fetchAllPages } from './pagination';
import { KEYS, currentWipeEpoch, getJSON, setJSON, tokens } from './storage';
import {
  deleteVaultPhoto, persistCapturedPhoto, resolvePhotoForUse,
} from './photoVault';

export type Severity = 'MINOR' | 'MAJOR' | 'CRITICAL';

export interface CapaAction {
  id: string; ncr_id: string; ncr_number: string | null;
  action_type: string; description: string;
  owner_id: string; owner_name: string | null;
  due_date: string | null; status: string; is_overdue: boolean;
  completion_note: string | null;
  evidence_photo_key: string | null;
  verified_by_name: string | null;
  created_at: string; duplicate?: boolean;
}

export interface NcrRecord {
  id: string; ncr_number: string; severity: Severity;
  requires_full_8d: boolean; status: string; current_stage: string;
  stage_label: string | null; machine_code: string | null;
  part_number: string | null; problem_statement: string;
  owner_name: string | null; effectiveness_status: string;
  is_overdue: boolean; created_at: string;
}

export function severityLabel(s?: string | null): string {
  switch ((s || '').toUpperCase()) {
    case 'MINOR': return 'Minor — correction only';
    case 'MAJOR': return 'Major — full 8D';
    case 'CRITICAL': return 'Critical — full 8D';
    default: return s || 'Unknown';
  }
}

export function actionTypeLabel(t?: string | null): string {
  switch ((t || '').toUpperCase()) {
    case 'CONTAINMENT': return 'Containment';
    case 'CORRECTION': return 'Correction';
    case 'CORRECTIVE': return 'Corrective';
    case 'PREVENTIVE': return 'Preventive';
    default: return t || 'Action';
  }
}

export const fetchMyActions = () =>
  api<{ data: CapaAction[]; total: number }>('/ncr/my-actions');

/** Page-walked (summary from page 1): open NCRs past row 50 were
 * silently hidden from the register. */
export const fetchOpenNcrs = async (machineId?: string): Promise<{
  data: NcrRecord[]; summary: { open_ncrs: number };
}> => {
  let summary = { open_ncrs: 0 };
  const data = await fetchAllPages<NcrRecord>(
    async (page, pageSize) => {
      const res = await api<{
        data: NcrRecord[]; total?: number;
        summary: { open_ncrs: number };
      }>(`/ncr?status=OPEN&page=${page}&page_size=${pageSize}${machineId
        ? `&machine_id=${encodeURIComponent(machineId)}` : ''}`);
      if (page === 1 && res.summary) summary = res.summary;
      return res;
    });
  return { data, summary };
};

/** One queued offline completion. Photo proof lives in the
 * encrypted vault (photoUri is a vault URI); the queue record
 * itself is encrypted at rest (KEYS.ncrQueue is sensitive). */
export interface QueuedCompletion {
  /** Owner at queue time (quarantine): global auto-sync only ever
   * flushes the signed-in user's own items. Legacy items queued
   * before owner stamping have no owner_id. */
  owner_id?: string | null;
  client_event_id: string;
  action_id: string;
  ncr_number: string | null;
  completion_note: string;
  photo_uri: string | null;
  queued_at: number;
  last_error?: string;
}

/** Pure queue helpers (unit-tested): dedupe by client_event_id so
 * a double-tap/retry never completes twice — the backend also
 * replays the same client_event_id idempotently. */
export function enqueueCompletion(
  queue: QueuedCompletion[], op: QueuedCompletion,
): QueuedCompletion[] {
  if (queue.some((q) => q.client_event_id === op.client_event_id)) {
    return queue;
  }
  return [...queue, op];
}

export function removeCompletion(
  queue: QueuedCompletion[], clientEventId: string,
): QueuedCompletion[] {
  return queue.filter((q) => q.client_event_id !== clientEventId);
}

export async function loadQueue(): Promise<QueuedCompletion[]> {
  return getJSON<QueuedCompletion[]>(KEYS.ncrQueue, []);
}

async function saveQueue(queue: QueuedCompletion[]): Promise<void> {
  await setJSON(KEYS.ncrQueue, queue);
}

export function newClientEventId(): string {
  return `ncr-${Date.now().toString(36)}-`
    + Math.random().toString(36).slice(2, 12);
}

/** Complete an action online. Multipart when a photo is attached
 * (backend validates via upload_validation); JSON otherwise. */
export async function completeActionOnline(
  actionId: string, note: string, clientEventId: string,
  photoUri?: string | null,
): Promise<CapaAction> {
  if (!photoUri) {
    return api<CapaAction>(`/ncr/actions/${actionId}/complete`, {
      method: 'POST',
      body: { completion_note: note.trim() || null,
        client_event_id: clientEventId },
    });
  }
  const resolved = await resolvePhotoForUse(photoUri);
  try {
    return await apiMultipart<CapaAction>(
      `/ncr/actions/${actionId}/complete`, () => {
        const form = new FormData();
        form.append('file', {
          uri: resolved.uri, name: `capa-proof-${actionId}.jpg`,
          type: 'image/jpeg',
        } as any);
        form.append('completion_note', note.trim());
        form.append('client_event_id', clientEventId);
        return form;
      }, { errorMessage: 'Could not mark action done.' });
  } finally {
    await resolved.cleanup();
  }
}

/** Backend proof rule (ncr_service.complete_action): a CORRECTIVE
 * action needs BOTH a completion note and a photo proof — the
 * server 422s without them, so block here instead of queueing a
 * completion that can never sync. Existing note/evidence already
 * on the action also satisfy it. Null = may send. */
export function completionProofError(
  action: Pick<CapaAction, 'action_type' | 'completion_note'
    | 'evidence_photo_key'>,
  note: string,
  photoUri?: string | null,
): string | null {
  if (action.action_type !== 'CORRECTIVE') return null;
  if (!note.trim() && !(action.completion_note ?? '').trim()) {
    return 'Corrective action requires a completion note.';
  }
  if (!photoUri && !action.evidence_photo_key) {
    return 'Corrective action requires a photo proof — '
      + 'attach a photo before marking it done.';
  }
  return null;
}

/** Mark done, queueing offline on network failure. The photo is
 * sealed into the encrypted vault BEFORE queueing, so proof
 * survives app kill and never sits as plaintext cache. */
export async function completeActionOfflineSafe(
  action: Pick<CapaAction, 'id' | 'ncr_number' | 'action_type'
    | 'completion_note' | 'evidence_photo_key'>,
  note: string, pickedPhotoUri?: string | null,
  ownerId?: string | null,
): Promise<{ queued: boolean; action?: CapaAction }> {
  const proofError = completionProofError(
    action, note, pickedPhotoUri);
  if (proofError) {
    throw new ApiError(422, 'VALIDATION_ERROR', proofError);
  }
  const clientEventId = newClientEventId();
  let vaultUri: string | null = null;
  if (pickedPhotoUri) {
    vaultUri = await persistCapturedPhoto(pickedPhotoUri, clientEventId);
  }
  try {
    const done = await completeActionOnline(
      action.id, note, clientEventId, vaultUri);
    if (vaultUri) await deleteVaultPhoto(vaultUri).catch(() => {});
    return { queued: false, action: done };
  } catch (e: any) {
    if (!(e instanceof ApiError) || e.status !== 0) {
      if (vaultUri) await deleteVaultPhoto(vaultUri).catch(() => {});
      throw e;
    }
    const queue = await loadQueue();
    // Stamp the owner for quarantine-scoped auto-sync; fall back to
    // the cached signed-in user when the caller did not pass one.
    const owner = ownerId ?? (await getJSON<{ id?: string } | null>(
      KEYS.userCache, null).catch(() => null))?.id ?? null;
    await saveQueue(enqueueCompletion(queue, {
      owner_id: owner,
      client_event_id: clientEventId,
      action_id: action.id,
      ncr_number: action.ncr_number,
      completion_note: note.trim(),
      photo_uri: vaultUri,
      queued_at: Date.now(),
    }));
    return { queued: true };
  }
}

/** Replay queued completions. Called on screen focus AND globally
 * by the store auto-sync (foreground / online / 30s timer), so a
 * queued completion syncs without revisiting the NCR screen.
 *
 * Quarantine: when ownerId is given, only that user's stamped items
 * flush — another user's queued work never syncs under this
 * session. Legacy unstamped items flush only on the explicit
 * screen-focus path (includeLegacy), never from background
 * auto-sync under whoever happens to be signed in.
 * skipFailed (auto-sync) leaves deterministic-4xx items with a
 * recorded last_error alone instead of retrying every timer tick;
 * the explicit screen flush retries them. isCurrent is checked
 * before each send so a logout/user-switch mid-flush stops it.
 * Concurrent flushes dedupe onto one in-flight run.
 * Network failure stops the flush keeping order; a deterministic
 * 4xx is recorded on the op and kept for the user to see, never
 * silently dropped. */
export interface FlushQueueOptions {
  ownerId?: string | null;
  includeLegacy?: boolean;
  skipFailed?: boolean;
  isCurrent?: () => boolean;
}

let flushInFlight: Promise<{ sent: number; remaining: number }> | null =
  null;

export function flushQueue(
  opts: FlushQueueOptions = {},
): Promise<{ sent: number; remaining: number }> {
  if (flushInFlight) return flushInFlight;
  const run = (async () => {
    const epoch = currentWipeEpoch();
    let queue = await loadQueue();
    let sent = 0;
    const eligible = (op: QueuedCompletion) => {
      if (opts.skipFailed && op.last_error) return false;
      if (!opts.ownerId) return true;
      if (op.owner_id) return op.owner_id === opts.ownerId;
      return !!opts.includeLegacy;
    };
    for (const op of [...queue]) {
      if (!eligible(op)) continue;
      // Logout wipe landed mid-flush: never write the queue back.
      if (currentWipeEpoch() !== epoch) break;
      if (opts.isCurrent && !opts.isCurrent()) break;
      try {
        await completeActionOnline(op.action_id, op.completion_note,
          op.client_event_id, op.photo_uri);
        if (op.photo_uri) {
          await deleteVaultPhoto(op.photo_uri).catch(() => {});
        }
        // Re-read before saving so an item queued while this flush
        // was in flight is not overwritten by the stale snapshot.
        const fresh = await loadQueue().catch(() => queue);
        queue = removeCompletion(fresh, op.client_event_id);
        sent += 1;
        if (currentWipeEpoch() === epoch) await saveQueue(queue);
      } catch (e: any) {
        if (e instanceof ApiError && e.status === 0) break;
        const fresh = await loadQueue().catch(() => queue);
        queue = fresh.map((q) => (q.client_event_id === op.client_event_id
          ? { ...q, last_error: e?.message || 'Sync failed' } : q));
        if (currentWipeEpoch() === epoch) await saveQueue(queue);
      }
    }
    return { sent, remaining: currentWipeEpoch() === epoch ? queue.length : 0 };
  })();
  flushInFlight = run;
  run.finally(() => {
    if (flushInFlight === run) flushInFlight = null;
  }).catch(() => {});
  return run;
}
