/**
 * Mold Life & Shot-Count PM (Module 5) — mobile floor flow.
 * Auto-suggests the mounted mold, logs shift shots with observation
 * tag + optional photo, and queues offline in the encrypted store
 * (KEYS.moldQueue is sensitive) with a client_event_id the backend
 * dedupes — a retry can never double-count. Honest data: total_shots
 * null = UNINITIALIZED / No Data, never 0.
 */
import { ApiError, api, apiMultipart } from './api';
import { KEYS, getJSON, setJSON } from './storage';
import {
  deleteVaultPhoto, persistCapturedPhoto, resolvePhotoForUse,
} from './photoVault';

export type ObservationTag = 'VENTING' | 'FLASH' | 'OK';

export interface Mold {
  id: string; mold_code: string; name: string | null;
  part_number: string | null; cavity_count: number;
  pm_interval_shots: number | null; rated_life_shots: number | null;
  total_shots: number | null;
  total_shots_state: 'UNINITIALIZED' | 'INITIALIZED';
  shots_since_pm: number | null;
  pm_percent: number | null; life_percent: number | null;
  pm_lock_mode: 'WARN' | 'BLOCK';
  status: 'ACTIVE' | 'PM_DUE' | 'IN_PM' | 'RETIRED';
  is_demo: boolean;
  mounted_machine_id: string | null;
  mounted_machine_code: string | null;
}

export const fetchMolds = async (): Promise<Mold[]> => {
  const res = await api<{ data: Mold[]; total: number }>(
    '/molds?page_size=200');
  return res.data;
};

/** Auto-suggest: mounted mold first (MLD- machine), then PM_DUE. */
export function suggestMold(molds: Mold[]): Mold | null {
  const usable = molds.filter((m) => m.status !== 'RETIRED');
  return usable.find((m) => m.mounted_machine_code?.startsWith('MLD-'))
    ?? usable.find((m) => m.mounted_machine_id)
    ?? usable.find((m) => m.status === 'PM_DUE')
    ?? usable[0] ?? null;
}

/** Projected PM % after adding delta; null = No Data (no interval). */
export function projectedPmPercent(
  mold: Pick<Mold, 'shots_since_pm' | 'pm_interval_shots'>,
  delta: number,
): number | null {
  if (!mold.pm_interval_shots || delta <= 0) return null;
  const since = (mold.shots_since_pm ?? 0) + delta;
  return Math.round((1000 * since) / mold.pm_interval_shots) / 10;
}

export function partsProduced(delta: number, cavities: number): number {
  return delta * cavities;
}

export interface QueuedShotLog {
  owner_id?: string | null;
  client_event_id: string;
  mold_id: string;
  mold_code: string;
  machine_id: string | null;
  shift_date: string; // IST YYYY-MM-DD
  shift_code: string;
  delta_shots: number;
  observation_tag: ObservationTag | null;
  photo_uri: string | null; // encrypted-vault URI
  queued_at: number;
  last_error?: string;
}

/** Pure queue helpers (unit-tested): dedupe by client_event_id. */
export function enqueueShotLog(
  queue: QueuedShotLog[], op: QueuedShotLog,
): QueuedShotLog[] {
  if (queue.some((q) => q.client_event_id === op.client_event_id)) {
    return queue;
  }
  return [...queue, op];
}
export function removeShotLog(
  queue: QueuedShotLog[], clientEventId: string,
): QueuedShotLog[] {
  return queue.filter((q) => q.client_event_id !== clientEventId);
}

export async function loadMoldQueue(): Promise<QueuedShotLog[]> {
  return getJSON<QueuedShotLog[]>(KEYS.moldQueue, []);
}
async function saveMoldQueue(queue: QueuedShotLog[]): Promise<void> {
  await setJSON(KEYS.moldQueue, queue);
}

export function newMoldClientEventId(): string {
  return `mold-${Date.now().toString(36)}-`
    + Math.random().toString(36).slice(2, 12);
}

/** IST calendar date (Asia/Kolkata), en-IN plant day. */
export function istToday(now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit',
    day: '2-digit',
  }).format(now);
}

async function uploadShotPhoto(
  moldId: string, vaultUri: string,
): Promise<string> {
  const resolved = await resolvePhotoForUse(vaultUri);
  try {
    const res = await apiMultipart<{ photo_storage_key: string }>(
      `/molds/${moldId}/shot-photo`, () => {
        const form = new FormData();
        form.append('file', {
          uri: resolved.uri, name: `mold-shot-${moldId}.jpg`,
          type: 'image/jpeg',
        } as any);
        return form;
      }, { errorMessage: 'Could not upload photo.' });
    return res.photo_storage_key;
  } finally {
    await resolved.cleanup();
  }
}

export async function logShotsOnline(op: QueuedShotLog): Promise<unknown> {
  let photoKey: string | null = null;
  if (op.photo_uri) photoKey = await uploadShotPhoto(op.mold_id, op.photo_uri);
  return api(`/molds/${op.mold_id}/shots`, {
    method: 'POST',
    body: {
      machine_id: op.machine_id, shift_date: op.shift_date,
      shift_code: op.shift_code, delta_shots: op.delta_shots,
      source: 'MANUAL_SHIFT', client_event_id: op.client_event_id,
      observation_tag: op.observation_tag, photo_storage_key: photoKey,
    },
  });
}

/** Log now, queue encrypted offline on network failure. Photo is
 * sealed into the vault BEFORE queueing (existing outbox pattern). */
export async function logShotsOfflineSafe(
  input: Omit<QueuedShotLog, 'client_event_id' | 'queued_at' | 'photo_uri'>,
  pickedPhotoUri?: string | null,
): Promise<{ queued: boolean }> {
  const clientEventId = newMoldClientEventId();
  let vaultUri: string | null = null;
  if (pickedPhotoUri) {
    vaultUri = await persistCapturedPhoto(pickedPhotoUri, clientEventId);
  }
  const op: QueuedShotLog = {
    ...input, client_event_id: clientEventId, photo_uri: vaultUri,
    queued_at: Date.now(),
  };
  try {
    await logShotsOnline(op);
    if (vaultUri) await deleteVaultPhoto(vaultUri).catch(() => {});
    return { queued: false };
  } catch (e: any) {
    if (!(e instanceof ApiError) || e.status !== 0) {
      if (vaultUri) await deleteVaultPhoto(vaultUri).catch(() => {});
      throw e;
    }
    const queue = await loadMoldQueue();
    await saveMoldQueue(enqueueShotLog(queue, op));
    return { queued: true };
  }
}

/** Flush queued logs for the signed-in owner; stops at first failure. */
export async function flushMoldQueue(ownerId?: string | null): Promise<{
  sent: number; remaining: number;
}> {
  let queue = await loadMoldQueue();
  let sent = 0;
  for (const op of [...queue]) {
    if (ownerId && op.owner_id && op.owner_id !== ownerId) continue;
    try {
      await logShotsOnline(op);
      if (op.photo_uri) await deleteVaultPhoto(op.photo_uri).catch(() => {});
      queue = removeShotLog(queue, op.client_event_id);
      sent += 1;
      await saveMoldQueue(queue);
    } catch (e: any) {
      queue = queue.map((q) => (q.client_event_id === op.client_event_id
        ? { ...q, last_error: e?.message ?? 'sync failed' } : q));
      await saveMoldQueue(queue);
      break;
    }
  }
  return { sent, remaining: queue.length };
}
