/**
 * Module 4 — Customer Complaints (mobile containment view).
 * D3 countdown + linked NCR shortcut + containment photo upload
 * with the same encrypted-vault offline queue pattern as NCR CAPA
 * proof (lib/ncr.ts): photo sealed in vault BEFORE queueing,
 * owner-stamped quarantine, client_event_id replay dedupe on the
 * server. Debit note is read-only here — QM approval stays on web.
 */
import { ApiError, api, apiMultipart } from './api';
import { KEYS, currentWipeEpoch, getJSON, setJSON } from './storage';
import {
  deleteVaultPhoto, persistCapturedPhoto, resolvePhotoForUse,
} from './photoVault';

export interface SlaInfo {
  due_at: string; due_at_ist: string; seconds_left: number;
  overdue: boolean; pct_elapsed: number;
}

export interface DebitNoteSummary {
  id: string; dn_number: string; status: string;
  total_inr: number; total_formatted: string;
  erp_ref_no: string | null;
}

export interface Complaint {
  id: string; complaint_no: string; customer_name: string;
  part_number: string | null; affected_lot_code: string | null;
  reported_qty: number; severity: string; discipline: string;
  description: string; status: string;
  sla: Record<string, SlaInfo>;
  ncr_id: string | null; ncr_number: string | null;
  ncr_stage: string | null; evidence_count: number;
  debit_notes: DebitNoteSummary[]; created_at: string;
}

export const fetchComplaint = (id: string) =>
  api<Complaint>(`/complaints/${encodeURIComponent(id)}`);

/** en-IN INR; null = honest No Data (never fake ₹0). */
export function formatInr(amount: number | null | undefined): string {
  if (amount === null || amount === undefined
      || !Number.isFinite(amount)) return 'No Data';
  try {
    return new Intl.NumberFormat('en-IN', {
      style: 'currency', currency: 'INR',
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `₹${amount.toFixed(2)}`;
  }
}

/** Countdown text + tone for an SLA stage. Lime is never a
 * warning colour: overdue=ng, >=50% elapsed=warn, else muted. */
export function slaCountdown(
  sla: SlaInfo | undefined, status: string, nowMs = Date.now(),
): { text: string; tone: 'ng' | 'warn' | 'muted' | 'ok' } {
  if (!sla) return { text: 'No Data', tone: 'muted' };
  if (status === 'CLOSED') return { text: 'Closed', tone: 'ok' };
  const leftSec = Math.round(
    (new Date(sla.due_at).getTime() - nowMs) / 1000);
  const fmt = (s: number) => {
    const a = Math.abs(s);
    if (a >= 86400) {
      return `${Math.floor(a / 86400)}d ${Math.floor((a % 86400) / 3600)}h`;
    }
    if (a >= 3600) {
      return `${Math.floor(a / 3600)}h ${Math.floor((a % 3600) / 60)}m`;
    }
    return `${Math.max(Math.floor(a / 60), 0)}m`;
  };
  if (leftSec < 0) return { text: `${fmt(leftSec)} overdue`, tone: 'ng' };
  return {
    text: `${fmt(leftSec)} left`,
    tone: sla.pct_elapsed >= 50 ? 'warn' : 'muted',
  };
}

export interface QueuedEvidence {
  owner_id?: string | null;
  client_event_id: string;
  complaint_id: string;
  complaint_no: string | null;
  photo_uri: string;
  queued_at: number;
  last_error?: string;
}

export function enqueueEvidence(
  queue: QueuedEvidence[], op: QueuedEvidence,
): QueuedEvidence[] {
  if (queue.some((q) => q.client_event_id === op.client_event_id)) {
    return queue;
  }
  return [...queue, op];
}

export function removeEvidence(
  queue: QueuedEvidence[], clientEventId: string,
): QueuedEvidence[] {
  return queue.filter((q) => q.client_event_id !== clientEventId);
}

export async function loadEvidenceQueue(): Promise<QueuedEvidence[]> {
  return getJSON<QueuedEvidence[]>(KEYS.complaintQueue, []);
}

async function saveEvidenceQueue(queue: QueuedEvidence[]) {
  await setJSON(KEYS.complaintQueue, queue);
}

export function newEvidenceEventId(): string {
  return `complaint-${Date.now().toString(36)}-`
    + Math.random().toString(36).slice(2, 12);
}

export async function uploadEvidenceOnline(
  complaintId: string, clientEventId: string, photoUri: string,
): Promise<Complaint> {
  const resolved = await resolvePhotoForUse(photoUri);
  try {
    return await apiMultipart<Complaint>(
      `/complaints/${complaintId}/evidence`, () => {
        const form = new FormData();
        form.append('file', {
          uri: resolved.uri,
          name: `containment-${complaintId}.jpg`,
          type: 'image/jpeg',
        } as any);
        form.append('client_event_id', clientEventId);
        return form;
      }, { errorMessage: 'Could not upload containment photo.' });
  } finally {
    await resolved.cleanup();
  }
}

/** Upload now, or seal into the encrypted vault + queue offline
 * on network failure (ApiError status 0), mirroring NCR proof. */
export async function uploadEvidenceOfflineSafe(
  complaint: Pick<Complaint, 'id' | 'complaint_no'>,
  pickedPhotoUri: string, ownerId?: string | null,
): Promise<{ queued: boolean }> {
  const clientEventId = newEvidenceEventId();
  const vaultUri = await persistCapturedPhoto(
    pickedPhotoUri, clientEventId);
  try {
    await uploadEvidenceOnline(complaint.id, clientEventId, vaultUri);
    await deleteVaultPhoto(vaultUri).catch(() => {});
    return { queued: false };
  } catch (e: any) {
    if (!(e instanceof ApiError) || e.status !== 0) {
      await deleteVaultPhoto(vaultUri).catch(() => {});
      throw e;
    }
    const owner = ownerId ?? (await getJSON<{ id?: string } | null>(
      KEYS.userCache, null).catch(() => null))?.id ?? null;
    const queue = await loadEvidenceQueue();
    await saveEvidenceQueue(enqueueEvidence(queue, {
      owner_id: owner, client_event_id: clientEventId,
      complaint_id: complaint.id,
      complaint_no: complaint.complaint_no,
      photo_uri: vaultUri, queued_at: Date.now(),
    }));
    return { queued: true };
  }
}

let flushInFlight: Promise<{ sent: number; remaining: number }>
  | null = null;

/** Replay queued evidence. Owner-quarantined like the NCR queue:
 * background auto-sync flushes only the signed-in user's items;
 * deterministic 4xx is recorded, never silently dropped. */
export function flushEvidenceQueue(opts: {
  ownerId?: string | null; includeLegacy?: boolean;
  skipFailed?: boolean; isCurrent?: () => boolean;
} = {}): Promise<{ sent: number; remaining: number }> {
  if (flushInFlight) return flushInFlight;
  const run = (async () => {
    const epoch = currentWipeEpoch();
    let queue = await loadEvidenceQueue();
    let sent = 0;
    const eligible = (op: QueuedEvidence) => {
      if (opts.skipFailed && op.last_error) return false;
      if (!opts.ownerId) return true;
      if (op.owner_id) return op.owner_id === opts.ownerId;
      return !!opts.includeLegacy;
    };
    for (const op of [...queue]) {
      if (!eligible(op)) continue;
      if (currentWipeEpoch() !== epoch) break;
      if (opts.isCurrent && !opts.isCurrent()) break;
      try {
        await uploadEvidenceOnline(
          op.complaint_id, op.client_event_id, op.photo_uri);
        await deleteVaultPhoto(op.photo_uri).catch(() => {});
        const fresh = await loadEvidenceQueue().catch(() => queue);
        queue = removeEvidence(fresh, op.client_event_id);
        sent += 1;
        if (currentWipeEpoch() === epoch) {
          await saveEvidenceQueue(queue);
        }
      } catch (e: any) {
        if (e instanceof ApiError && e.status === 0) break;
        const fresh = await loadEvidenceQueue().catch(() => queue);
        queue = fresh.map((q) => (q.client_event_id
          === op.client_event_id
          ? { ...q, last_error: e?.message || 'Sync failed' } : q));
        if (currentWipeEpoch() === epoch) {
          await saveEvidenceQueue(queue);
        }
      }
    }
    return { sent,
             remaining: currentWipeEpoch() === epoch
               ? queue.length : 0 };
  })();
  flushInFlight = run;
  run.finally(() => {
    if (flushInFlight === run) flushInFlight = null;
  }).catch(() => {});
  return run;
}
