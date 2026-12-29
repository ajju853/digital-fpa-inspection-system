/** 2-hourly Patrol Inspection (Phase 4) — API + pure helpers.
 * Slots exist only for RUNNING machines in the active IST shift;
 * patrol runs as inspection_kind=PATROL (FPA KPIs stay pure).
 * Backend RBAC authoritative; Inspector can never skip. */
import { api } from './api';
import { newId, newIdempotencyKey } from './outbox';
import {
  CheckpointResult, Draft, DraftPhoto, Inspection,
} from './types';

export type SlotStatus = 'UPCOMING' | 'DUE' | 'IN_PROGRESS'
  | 'COMPLETED_OK' | 'COMPLETED_NG' | 'MISSED' | 'SKIPPED';

export interface PatrolSlot {
  id: string; machine_id: string; machine_code: string | null;
  machine_name: string | null; area_code: string | null;
  shift_name: string; window_start: string; window_end: string;
  grace_end: string; window_label_ist: string; status: SlotStatus;
  inspection_id: string | null; skip_reason: string | null;
  running_status: string | null; duplicate?: boolean;
}

export interface MyDue {
  items: PatrolSlot[]; due_count: number; missed_count: number;
  upcoming_count: number; active_shift: string | null;
  disclaimer: string;
}

export const SLOT_LABELS: Record<SlotStatus, string> = {
  UPCOMING: 'Upcoming', DUE: 'Due now', IN_PROGRESS: 'In progress',
  COMPLETED_OK: 'Done OK', COMPLETED_NG: 'Done NG',
  MISSED: 'Missed', SKIPPED: 'Skipped',
};

/** Minutes until window close (negative = in grace / overdue). */
export function minutesToClose(
  slot: Pick<PatrolSlot, 'window_end'>, now = Date.now(),
): number {
  return Math.round((Date.parse(slot.window_end) - now) / 60000);
}

export function countdownLabel(
  slot: Pick<PatrolSlot, 'status' | 'window_end' | 'grace_end'>,
  now = Date.now(),
): string {
  if (slot.status === 'MISSED') return 'Missed — escalated to QE/QM';
  if (slot.status === 'UPCOMING') return 'Upcoming window';
  const mins = minutesToClose(slot, now);
  if (mins > 0) return `Closes in ${mins} min`;
  const graceMins = Math.round(
    (Date.parse(slot.grace_end) - now) / 60000);
  return graceMins > 0
    ? `Grace period — ${graceMins} min left`
    : 'Past grace period';
}

export function sortMyDue(items: PatrolSlot[]): PatrolSlot[] {
  const rank: Record<SlotStatus, number> = {
    DUE: 0, IN_PROGRESS: 1, MISSED: 2, UPCOMING: 3,
    COMPLETED_OK: 4, COMPLETED_NG: 4, SKIPPED: 5,
  };
  return [...items].sort((a, b) =>
    rank[a.status] - rank[b.status]
    || a.window_start.localeCompare(b.window_start));
}

export const fetchMyDue = () => api<MyDue>('/patrol/my-due');

export const startPatrol = (slotId: string) =>
  api<PatrolSlot>(`/patrol/${slotId}/start`,
    { method: 'POST', body: {} });

export const skipPatrol = (slotId: string, reason: string) =>
  api<PatrolSlot>(`/patrol/${slotId}/skip`,
    { method: 'POST', body: { reason } });

export const setRunningStatus = (
  machineId: string, status: 'RUNNING' | 'IDLE' | 'OFF'
    | 'MAINTENANCE',
) => api(`/patrol/machines/${machineId}/running-status`,
  { method: 'PUT', body: { status } });

/**
 * Hydrate a server-created patrol inspection into the local draft
 * store shape the checklist flow runs on. Start/Open must land in
 * /checklist with this draft active — routing to the read-only
 * /detail/[id] was a dead end (no way to mark checkpoints).
 *
 * Server record is authoritative for identity (machine / part /
 * revision / version / checkpoints template): those are fixed at
 * create and sync conflicts if local selection diverges. An existing
 * local draft for the same serverId keeps its identity and its
 * unsynced local edits (results, barcodes, grade, batch, local
 * photos) — re-opening a patrol must never clobber work that has
 * not reached the server yet. Server READY photos merge in as
 * serverPhotoId entries (uri '' = server-only, no local file) so
 * completeness/photo gates see evidence the server already holds;
 * non-READY server photos are not evidence and are excluded.
 */
export function inspectionToDraft(
  insp: Inspection,
  existing?: Draft | null,
  now = Date.now(),
): Draft {
  const local = existing && existing.serverId === insp.id
    ? existing : null;
  const checkpoints = (insp.checkpoints ?? [])
    .filter((c) => c.is_enabled !== false)
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));
  const serverResults: Record<string, CheckpointResult> = {};
  for (const c of insp.checkpoints ?? []) {
    if (c.result_value == null && c.numeric_value == null
      && !c.remark && !c.gauge?.gauge_id) continue;
    serverResults[c.checkpoint_id] = {
      checkpoint_id: c.checkpoint_id,
      result_value: c.result_value === 'OK' || c.result_value === 'NG'
        ? c.result_value : null,
      numeric_value: c.numeric_value ?? null,
      remark: c.remark ?? null,
      gauge_id: c.gauge?.gauge_id ?? null,
    };
  }
  const localPhotos = local?.photoUris ?? [];
  const knownServerPhotos = new Set(
    localPhotos.map((ph) => ph.serverPhotoId).filter(Boolean));
  const serverPhotos: DraftPhoto[] = (insp.photos ?? [])
    .filter((ph) => ph.upload_status === 'READY'
      && !knownServerPhotos.has(ph.id))
    .map((ph) => ({
      uri: '', photo_type: ph.photo_type,
      checkpoint_id: ph.checkpoint_id ?? undefined,
      serverPhotoId: ph.id, clientPhotoId: ph.id,
    }));
  const revisionId = insp.part_revision_id
    ?? insp.part?.part_revision_id ?? local?.revision?.id;
  const revision = revisionId ? {
    id: revisionId,
    revision_code: insp.part?.revision_code
      ?? local?.revision?.revision_code ?? '',
    is_current: local?.revision?.is_current,
  } : local?.revision;
  return {
    localId: local?.localId ?? newId('draft'),
    ownerId: local?.ownerId,
    serverId: insp.id,
    version: insp.version ?? local?.version,
    inspectionKind: insp.inspection_kind ?? 'PATROL',
    machine: insp.machine?.id ? {
      id: insp.machine.id, code: insp.machine.code,
      name: insp.machine.name ?? insp.machine_name ?? '',
      area_name: insp.area_name ?? undefined,
    } : local?.machine,
    part: insp.part?.id ? {
      id: insp.part.id,
      part_number: insp.part.part_number ?? '',
      name: insp.part.name ?? '',
      revisions: revision ? [revision] : [],
    } : local?.part,
    revision,
    // Local batch edit wins; otherwise the server value (patrol
    // start may leave it null — inspector fills it before submit).
    batchLot: local?.batchLot?.trim()
      ? local.batchLot : (insp.batch_lot ?? ''),
    materialBatchId: local?.materialBatchId ?? null,
    internalLotCode: local?.internalLotCode ?? null,
    barcodes: local?.barcodes?.length
      ? local.barcodes : (insp.barcodes ?? []),
    checkpoints: checkpoints.length
      ? checkpoints : (local?.checkpoints ?? []),
    results: local && Object.keys(local.results ?? {}).length
      ? local.results : serverResults,
    gradeId: local?.gradeId ?? insp.surface_grade_id ?? undefined,
    photoUris: [...localPhotos, ...serverPhotos],
    deletedServerPhotoIds: local?.deletedServerPhotoIds,
    idempotencyKey: local?.idempotencyKey ?? newIdempotencyKey(),
    clientInspectionId: local?.clientInspectionId ?? insp.id,
    queuedSubmit: local?.queuedSubmit,
    lastSyncedFingerprint: local?.lastSyncedFingerprint,
    syncConflict: local?.syncConflict,
    updatedAt: now,
  };
}

/** Fetch the patrol inspection and hydrate it into a checklist draft. */
export async function fetchPatrolDraft(
  inspectionId: string,
  existing?: Draft | null,
): Promise<Draft> {
  const insp = await api<Inspection>(`/inspections/${inspectionId}`);
  if (insp.status !== 'DRAFT') {
    throw Object.assign(
      new Error(`Patrol inspection is ${insp.status} — it can no `
        + 'longer be edited. Refresh the patrol list.'),
      { status: 409 });
  }
  return inspectionToDraft(insp, existing);
}
