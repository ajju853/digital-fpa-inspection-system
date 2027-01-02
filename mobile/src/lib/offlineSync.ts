/**
 * Complete offline inspection sync — pure logic, zero React Native imports
 * (unit-tested with an injected API). This is the ONLY path that turns a
 * local draft into a submitted server inspection, used by both the online
 * Submit screen and the offline outbox drain, so the sequence can never
 * diverge:
 *
 *   create (idempotent: client UUID `id` + distinct create key)
 *   → checkpoints PUT → barcodes PUT → grade/batch PATCH
 *   → photos (idempotent client photo UUID, then upload)
 *   → photo tombstone DELETEs → submit
 *
 * Clear/deletion semantics (FPA-QA-006): sync is NOT upsert-only. Every
 * sync sends the complete explicit state with nulls for cleared values —
 * every server checkpoint (result/numeric/remark/gauge null when cleared
 * or never entered), all three barcode types (value null = delete that
 * barcode server-side), and grade/batch PATCH with explicit nulls when
 * cleared — even when the local collections are empty. Locally deleted
 * server photos travel as tombstones (draft.deletedServerPhotoIds) and
 * are DELETEd. All of this only ever mutates a server DRAFT: a non-DRAFT
 * server record conflicts (below) and is never edited.
 *   (distinct submit key — the backend rejects reusing one
 *   Idempotency-Key across endpoints with 422 IDEMPOTENCY_KEY_REUSE)
 *
 * Safety rules:
 * - A queued/offline inspection is NEVER shown approved here; only the
 *   server submit response carries a status.
 * - 409 (server already submitted / version conflict) propagates to the
 *   caller, which marks the outbox op `conflict` and keeps the draft —
 *   local work is never dropped. A version-conflict retry is NEVER blind
 *   (SEC-FPA-003): the mutation is re-sent with the fresh version only
 *   after re-reading the server record and proving its content is
 *   exactly what this sync last saw/pushed (pure version drift, e.g. a
 *   photo upload bump). If anyone else changed the DRAFT meanwhile,
 *   sync stops with a surfaced conflict instead of overwriting their
 *   work with the complete local state.
 * - Idempotent retry: if a previous sync pushed everything and submitted
 *   but the response was lost, the next sync sees a non-DRAFT server
 *   inspection whose content fingerprint matches the local draft and
 *   reports success instead of re-submitting or conflicting. If the local
 *   draft has changes that never reached the now-submitted server record,
 *   that is a real conflict (409), surfaced with the draft retained.
 * - onProgress is called after every confirmed step (server id, photo ids,
 *   version, fingerprint) so a crash/network drop mid-sync resumes from
 *   the last confirmed state instead of duplicating work.
 */
import {
  BarcodeEntry, Checkpoint, CheckpointResult, Draft, Inspection,
} from './types';
import { randomBytes } from './crypto';

export const BARCODE_TYPES = ['INTERNAL', 'EXTERNAL', 'BIN_CARD'] as const;

/** Complete checkpoint payload with explicit nulls (FPA-QA-006): a
 * checkpoint missing from local results, or cleared locally, is sent as
 * all-nulls so the server clears any stale value instead of keeping it.
 * Gauge fields are always present (null = clear gauge selection). */
export function buildCheckpointResultsPayload(
  draft: Draft, serverCheckpointIds: Iterable<string>,
): CheckpointResult[] {
  const ids = [...serverCheckpointIds];
  const ordered = ids.length ? ids : Object.keys(draft.results);
  return ordered.map((id) => {
    const r = draft.results[id];
    return {
      checkpoint_id: id,
      result_value: r?.result_value ?? null,
      numeric_value: r?.numeric_value ?? null,
      remark: r?.remark?.trim() ? r.remark : null,
      gauge_id: r?.gauge_id ?? null,
      gauge_code: r?.gauge_code ?? null,
      measurement_unit: r?.measurement_unit ?? null,
    };
  });
}

/** Complete barcode payload (FPA-QA-006): all three types always sent;
 * a type absent locally is sent with value null, which the backend
 * treats as an explicit deletion of that barcode row. */
export function buildBarcodesPayload(draft: Draft): {
  barcode_type: string; value: string | null;
  scan_source: BarcodeEntry['scan_source']; manual_reason: string | null;
}[] {
  const known = BARCODE_TYPES.map((type) => {
    const b = draft.barcodes.find((x) => x.barcode_type === type);
    return b
      ? {
        barcode_type: type, value: b.value, scan_source: b.scan_source,
        manual_reason: b.manual_reason ?? null,
      }
      : {
        barcode_type: type, value: null,
        scan_source: 'SCAN' as const, manual_reason: null,
      };
  });
  const extra = draft.barcodes
    .filter((b) => !(BARCODE_TYPES as readonly string[]).includes(b.barcode_type))
    .map((b) => ({
      barcode_type: b.barcode_type, value: b.value,
      scan_source: b.scan_source, manual_reason: b.manual_reason ?? null,
    }));
  return [...known, ...extra];
}

/** Grade/batch PATCH with explicit nulls (FPA-QA-006): cleared grade or
 * batch lot is sent as null so the backend clears it; omitting the field
 * would keep the stale server value. */
export function buildGradeBatchPatch(draft: Draft): {
  batch_lot: string | null; surface_grade_id: string | null;
  material_batch_id: string | null;
} {
  return {
    batch_lot: draft.batchLot?.trim() ? draft.batchLot : null,
    surface_grade_id: draft.gradeId ?? null,
    // Explicit material-lot link (SQM genealogy): omitting it left an
    // offline material-lot edit on an existing server draft unsynced
    // forever — PATCH only carried batch text + grade, and the
    // fingerprint below did not see the edit either, so logout could
    // wipe the only copy. Explicit null clears the link (backend
    // re-links/re-validates when batch_lot still names the lot).
    material_batch_id: draft.materialBatchId ?? null,
  };
}

/** Remove a photo from a draft, recording a tombstone when the server
 * already holds it so the deletion propagates on next sync
 * (FPA-QA-006). Matching is by client id, server id, or uri. */
export function removeDraftPhoto(
  draft: Draft,
  match: { clientPhotoId?: string; serverPhotoId?: string; uri?: string },
): Draft {
  const removed = draft.photoUris.filter((p) => (
    (match.clientPhotoId && p.clientPhotoId === match.clientPhotoId)
    || (match.serverPhotoId && p.serverPhotoId === match.serverPhotoId)
    || (match.uri && p.uri === match.uri)));
  if (!removed.length) return draft;
  const tombstones = new Set(draft.deletedServerPhotoIds ?? []);
  for (const p of removed) if (p.serverPhotoId) tombstones.add(p.serverPhotoId);
  return {
    ...draft,
    photoUris: draft.photoUris.filter((p) => !removed.includes(p)),
    deletedServerPhotoIds: [...tombstones],
    updatedAt: Date.now(),
  };
}

/** FIFO async mutex serializing every sync-path operation (outbox
 * drain, online submit, logout wipe). Without it, submitDraft could
 * overlap a syncNow drain of the same draft (double push; the loser's
 * submit hits 422 IDEMPOTENCY_KEY_REUSE because expected_version
 * differs from the stored submit hash), and a force logout could wipe
 * while a sync was in flight — the sync's onProgress then re-added the
 * draft and recreated the encryption key after the wipe, resurrecting
 * the previous user's work on a shared device. Errors never jam it. */
export function createSyncLock(): {
  run: <T>(fn: () => Promise<T>) => Promise<T>;
} {
  let tail: Promise<unknown> = Promise.resolve();
  return {
    run<T>(fn: () => Promise<T>): Promise<T> {
      const result = tail.then(fn, fn);
      tail = result.then(() => undefined, () => undefined);
      return result;
    },
  };
}

export interface SyncDeps {
  api: <T = any>(path: string, opts?: {
    method?: string; body?: any; idempotencyKey?: string;
  }) => Promise<T>;
  uploadPhoto: (photoId: string, uri: string) => Promise<any>;
  onProgress?: (draft: Draft) => void | Promise<void>;
}

export interface SyncResult {
  draft: Draft;
  submitted: boolean;
  serverStatus?: string;
  inspectionNumber?: string;
  statusReasons?: { code: string; message: string }[];
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isUuid = (v: unknown): v is string =>
  typeof v === 'string' && UUID_RE.test(v);

/** Client-generated UUID (identifier only, never a secret). Uses the
 * CSPRNG when the runtime provides one. */
export function newUuid(): string {
  // randomBytes uses WebCrypto OR the registered native CSPRNG
  // (expo-crypto on Hermes, lib/csprng.ts). Checking only
  // globalThis.crypto here meant every native client/photo UUID was
  // Math.random-based despite the registered OS CSPRNG.
  let bytes: Uint8Array;
  try { bytes = Uint8Array.from(randomBytes(16)); } catch {
    bytes = new Uint8Array(16);
    for (let i = 0; i < 16; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** Distinct, stable idempotency keys per operation. Reusing the raw draft
 * key for both create and submit made the backend reject submit with
 * 422 IDEMPOTENCY_KEY_REUSE (different endpoint). */
export const createIdempotencyKey = (d: Draft): string => `${d.idempotencyKey}:create`;
export const submitIdempotencyKey = (d: Draft): string => `${d.idempotencyKey}:submit`;

/** Assign stable client UUIDs (inspection + each photo) before any network
 * call, so every retry of create/photo-create is idempotent server-side
 * (backend honours body.id for both). Caller must persist the result. */
export function ensureClientIds(draft: Draft): Draft {
  return {
    ...draft,
    clientInspectionId: isUuid(draft.clientInspectionId)
      ? draft.clientInspectionId : newUuid(),
    photoUris: draft.photoUris.map((p) => (isUuid(p.clientPhotoId)
      ? p : { ...p, clientPhotoId: newUuid() })),
  };
}

/** Stable content fingerprint of everything sync pushes. Used only to tell
 * "already submitted with exactly this content" (idempotent success) apart
 * from "submitted on server, different local changes pending" (conflict). */
export function draftFingerprint(d: Draft): string {
  const canonical = JSON.stringify({
    machine: d.machine?.id ?? null,
    revision: d.revision?.id ?? null,
    batchLot: d.batchLot ?? '',
    materialBatchId: d.materialBatchId ?? null,
    internalLotCode: d.internalLotCode ?? null,
    gradeId: d.gradeId ?? null,
    barcodes: [...d.barcodes]
      .sort((a, b) => a.barcode_type.localeCompare(b.barcode_type))
      .map((b) => [b.barcode_type, b.value, b.scan_source, b.manual_reason ?? '']),
    results: Object.values(d.results)
      .sort((a, b) => a.checkpoint_id.localeCompare(b.checkpoint_id))
      .map((r) => [r.checkpoint_id, r.result_value, r.numeric_value ?? null,
        r.remark ?? '', r.gauge_id ?? '', r.gauge_code ?? '',
        r.measurement_unit ?? '']),
    photos: d.photoUris.map((p) => [
      p.clientPhotoId ?? p.serverPhotoId ?? p.uri, p.photo_type,
      p.checkpoint_id ?? '']),
    deletedPhotos: [...(d.deletedServerPhotoIds ?? [])].sort(),
  });
  // FNV-1a 64-bit (two 32-bit lanes) — collision risk is irrelevant here:
  // a mismatch only ever produces a surfaced conflict, never data loss.
  let h1 = 0x811c9dc5; let h2 = 0x01000193;
  for (let i = 0; i < canonical.length; i += 1) {
    const code = canonical.charCodeAt(i);
    h1 = Math.imul(h1 ^ code, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (code + i), 0x85ebca6b) >>> 0;
  }
  return `${h1.toString(16)}-${h2.toString(16)}-${canonical.length}`;
}

/**
 * Merge sync progress into the CURRENT local draft. The inspector
 * can keep editing while auto-sync pushes a snapshot; writing the
 * snapshot back verbatim (updateDraft) silently reverted those
 * edits. When current content differs from the progress snapshot,
 * user-content fields come from current, sync metadata (server id,
 * version, checkpoints template, photo server ids, fingerprint of
 * what was actually pushed) comes from incoming — so the merged
 * draft still reads as needing sync for the new edits.
 */
export function mergeSyncProgress(current: Draft, incoming: Draft): Draft {
  if (current.localId !== incoming.localId) return incoming;
  if (draftFingerprint(current) === draftFingerprint(incoming)) {
    return incoming;
  }
  const serverPhotoIdByKey = new Map<string, string>();
  for (const p of incoming.photoUris) {
    if (!p.serverPhotoId) continue;
    if (p.clientPhotoId) serverPhotoIdByKey.set(p.clientPhotoId, p.serverPhotoId);
    serverPhotoIdByKey.set(p.uri, p.serverPhotoId);
  }
  const tombstones = new Set([
    ...(current.deletedServerPhotoIds ?? []),
    ...(incoming.deletedServerPhotoIds ?? []),
  ]);
  return {
    ...incoming,
    machine: current.machine, part: current.part,
    revision: current.revision, batchLot: current.batchLot,
    materialBatchId: current.materialBatchId,
    internalLotCode: current.internalLotCode,
    gradeId: current.gradeId, barcodes: current.barcodes,
    results: current.results,
    photoUris: current.photoUris.map((p) => (p.serverPhotoId ? p : {
      ...p,
      serverPhotoId: (p.clientPhotoId
        ? serverPhotoIdByKey.get(p.clientPhotoId) : undefined)
        ?? serverPhotoIdByKey.get(p.uri),
    })),
    deletedServerPhotoIds: [...tombstones],
    queuedSubmit: current.queuedSubmit,
    syncConflict: current.syncConflict,
    updatedAt: Math.max(current.updatedAt, incoming.updatedAt),
  };
}

function conflictError(message: string): Error & { status: number } {
  return Object.assign(new Error(message), { status: 409 });
}

function enabledCheckpoints(insp: Inspection): Checkpoint[] {
  return (insp.checkpoints ?? [])
    .filter((c) => c.is_enabled)
    .sort((a, b) => a.sort_order - b.sort_order);
}

/** Mark local photos the server already holds READY (upload succeeded in a
 * previous attempt but local persistence of serverPhotoId was lost). */
function mergeServerPhotos(draft: Draft, insp: Inspection): Draft {
  const ready = new Map((insp.photos ?? [])
    .filter((p) => p.upload_status === 'READY')
    .map((p) => [p.id, p]));
  if (!ready.size) return draft;
  return {
    ...draft,
    photoUris: draft.photoUris.map((p) => {
      if (p.serverPhotoId) return p;
      const hit = p.clientPhotoId ? ready.get(p.clientPhotoId) : undefined;
      return hit ? { ...p, serverPhotoId: hit.id } : p;
    }),
  };
}


/** Canonical server-content snapshot for SEC-FPA-003 divergence checks.
 * Only user-content fields; version/timestamps/validation metadata are
 * excluded so pure version drift compares equal. Handles both backend
 * shapes (result fields on checkpoints, and a separate results[]). */
export interface ServerContentSnapshot {
  status: string; machineId: string | null; revisionId: string | null;
  batchLot: string | null; gradeId: string | null;
  materialBatchId: string | null;
  results: [string, string | null, number | null, string | null,
    string | null, string | null, string | null][];
  barcodes: [string, string, string | null, string | null][];
  photos: [string, string, string | null, string | null][];
}
const normText = (v: unknown): string | null => {
  const t = typeof v === 'string' ? v.trim() : '';
  return t ? t : null;
};
const normNum = (v: unknown): number | null => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
export function serverContentSnapshot(insp: Inspection): ServerContentSnapshot {
  // results may arrive as an array or an id-keyed map depending on the
  // endpoint/mock — normalise both, skipping malformed entries.
  const resultRows = (Array.isArray(insp.results)
    ? insp.results
    : Object.values(insp.results ?? {}) as CheckpointResult[])
    .filter((r) => !!r && typeof r.checkpoint_id === 'string');
  const fromResults = resultRows.map((r): ServerContentSnapshot['results'][number] => [
    r.checkpoint_id, r.result_value ?? null, normNum(r.numeric_value),
    normText(r.remark), r.gauge_id ?? null, r.gauge_code ?? null,
    r.measurement_unit ?? null,
  ]);
  const fromCheckpoints = (insp.checkpoints ?? [])
    .filter((c) => c.result_value != null || c.numeric_value != null
      || normText(c.remark) || c.gauge?.gauge_id)
    .map((c): ServerContentSnapshot['results'][number] => [
      c.checkpoint_id, c.result_value ?? null, normNum(c.numeric_value),
      normText(c.remark), c.gauge?.gauge_id ?? null,
      (c.gauge as any)?.gauge_code ?? null,
      c.gauge?.measurement_unit ?? null,
    ]);
  const results = (fromResults.length ? fromResults : fromCheckpoints)
    .filter((r) => r[1] !== null || r[2] !== null || r[3] !== null || r[4] !== null)
    .sort((a, b) => a[0].localeCompare(b[0]));
  return {
    status: insp.status ?? '',
    machineId: insp.machine_id ?? insp.machine?.id ?? null,
    revisionId: insp.part_revision_id ?? null,
    batchLot: normText(insp.batch_lot),
    gradeId: insp.surface_grade_id ?? null,
    materialBatchId: (insp as any).material_batch_id ?? null,
    results,
    barcodes: (insp.barcodes ?? [])
      .filter((b) => normText(b.value))
      .map((b): ServerContentSnapshot['barcodes'][number] => [
        b.barcode_type, b.value, b.scan_source ?? null,
        normText(b.manual_reason)])
      .sort((a, b) => a[0].localeCompare(b[0])),
    photos: (insp.photos ?? [])
      .map((ph): ServerContentSnapshot['photos'][number] => [
        ph.id, ph.upload_status ?? '', ph.photo_type ?? null,
        ph.checkpoint_id ?? null])
      .sort((a, b) => a[0].localeCompare(b[0])),
  };
}
export const serverContentEquals = (
  a: ServerContentSnapshot, b: ServerContentSnapshot,
): boolean => JSON.stringify(a) === JSON.stringify(b);

export async function syncDraftInspection(
  input: Draft, deps: SyncDeps, opts: { submit: boolean },
): Promise<SyncResult> {
  let draft = ensureClientIds(input);
  const progress = async () => { await deps.onProgress?.(draft); };
  await progress(); // persist client UUIDs before any network call

  // Offline-typed material lot: part-info could not resolve the typed
  // internal lot code to a MaterialBatch id without network, so the
  // draft carries only internalLotCode. Resolve it now (exact code
  // match, same lookup as part-info) or stop loudly — syncing past it
  // would submit without the SQM genealogy link the inspector entered,
  // and recording the fingerprint would then call the draft synced.
  if (draft.internalLotCode && !draft.materialBatchId) {
    const code = draft.internalLotCode;
    const res = await deps.api<any>(
      `/sqm/batches?search=${encodeURIComponent(code)}&page_size=20`);
    const hit = (res?.data ?? []).find(
      (b: any) => b?.internal_lot_code === code);
    if (!hit?.id) {
      throw Object.assign(
        new Error(`Material lot ${code} was entered offline but no such lot exists on the server — sync stopped so the lot link is not silently dropped. Correct the lot code in Part information, or clear it, then sync again. The local draft is kept.`),
        { status: 422 });
    }
    draft = { ...draft, materialBatchId: hit.id, updatedAt: Date.now() };
    await progress();
  }

  // ---- 1. Create on server (idempotent) or load current server state ----
  let server: Inspection;
  if (!draft.serverId) {
    if (!draft.machine?.id || !draft.revision?.id) {
      throw Object.assign(
        new Error('Draft has no machine/part selected — open the draft and complete Part information before syncing.'),
        { status: 422 });
    }
    try {
      server = await deps.api<Inspection>('/inspections', {
        method: 'POST',
        idempotencyKey: createIdempotencyKey(draft),
        body: {
          id: draft.clientInspectionId,
          machine_id: draft.machine.id,
          part_revision_id: draft.revision.id,
          batch_lot: draft.batchLot || null,
          material_batch_id: draft.materialBatchId || null,
        },
      });
    } catch (e: any) {
      // Create applied server-side but its response was lost, and the
      // inspector edited the draft before retrying: the stored
      // Idempotency-Key hash no longer matches the new body, so the
      // backend answers 422 IDEMPOTENCY_KEY_REUSE on every retry —
      // permanently stuck. Recover by loading the record via the
      // client UUID: a batch edit is then applied by the PATCH step,
      // and a machine/part edit hits the 409 conflict check below
      // instead of a misleading 422. If no such record exists, the
      // original error stands.
      // Same trap when the key record is gone (expired/purged or a
      // fresh key): the backend refuses a same-UUID create whose
      // batch_lot/material_batch_id differs with 409 instead of
      // silently dropping the changed traceability. Recover from
      // both by loading the record via the client UUID: a
      // batch/material edit is then applied by the PATCH step, and
      // a machine/part edit hits the 409 conflict check below. If
      // no such record is visible to this user, the original
      // error stands.
      const recoverable = (e?.status === 422
        && e?.code === 'IDEMPOTENCY_KEY_REUSE')
        || (e?.status === 409 && e?.code === 'CONFLICT'
          && /different (batch_lot|material_batch_id)/
            .test(String(e?.apiMessage ?? e?.message ?? '')));
      if (!recoverable) throw e;
      try {
        server = await deps.api<Inspection>(
          `/inspections/${draft.clientInspectionId}`);
      } catch { throw e; }
    }
    draft = {
      ...draft, serverId: server.id, version: server.version,
      checkpoints: enabledCheckpoints(server).length
        ? enabledCheckpoints(server) : draft.checkpoints,
      updatedAt: Date.now(),
    };
    draft = mergeServerPhotos(draft, server);
    await progress();
  } else {
    server = await deps.api<Inspection>(`/inspections/${draft.serverId}`);
    draft = {
      ...draft, version: server.version,
      checkpoints: enabledCheckpoints(server).length
        ? enabledCheckpoints(server) : draft.checkpoints,
    };
    draft = mergeServerPhotos(draft, server);
    await progress();
  }
  const serverId = draft.serverId as string;
  let version: number | undefined = draft.version;
  // SEC-FPA-003: content this sync believes the server holds. Updated
  // after every confirmed push; a 409 retry must re-prove it (below).
  let expectedContent = serverContentSnapshot(server);

  // Machine/part-revision are fixed at create and no sync step can change
  // them server-side (PATCH only carries grade/batch). If the inspector
  // changed part/revision locally after the server draft was created,
  // pushing the rest and fingerprinting it would silently submit the OLD
  // machine/part record while the UI shows the new one — and
  // draftNeedsSync would then call it synced, so logout could wipe the
  // only copy of the change. Surface a conflict, keep the draft.
  const serverMachineId = server.machine_id ?? server.machine?.id;
  if ((draft.machine?.id && serverMachineId && draft.machine.id !== serverMachineId)
    || (draft.revision?.id && server.part_revision_id
      && draft.revision.id !== server.part_revision_id)) {
    throw conflictError(
      'This draft was created on the server for a different machine/part revision than the one now selected on this device. '
      + 'Syncing would submit the original server record, so nothing was pushed. The local draft is kept — discard it and start a new inspection for the corrected machine/part, or restore the original selection.');
  }

  // Already submitted server-side: success only if the exact local content
  // is what was pushed before that submit; otherwise a real conflict.
  if (server.status && server.status !== 'DRAFT') {
    if (draft.lastSyncedFingerprint
      && draft.lastSyncedFingerprint === draftFingerprint(draft)) {
      draft = { ...draft, queuedSubmit: false, syncConflict: undefined, updatedAt: Date.now() };
      await progress();
      return {
        draft, submitted: true, serverStatus: server.status,
        inspectionNumber: server.inspection_number,
        statusReasons: server.status_reasons,
      };
    }
    throw conflictError(
      `Inspection is already ${server.status} on the server, but this device has changes that were never synced. `
      + 'The local draft is kept — review it against the server record before discarding.');
  }

  // A local result for a checkpoint the server template does not contain
  // must surface, never be silently dropped by the PUT below.
  // All server checkpoint rows (incl. disabled placeholders) are valid
  // result targets; draft.checkpoints holds only the enabled display set.
  const serverCpIds = new Set(
    (server.checkpoints?.length ? server.checkpoints : draft.checkpoints)
      .map((c) => c.checkpoint_id));
  if (serverCpIds.size) {
    const unknown = Object.keys(draft.results).filter((id) => !serverCpIds.has(id));
    if (unknown.length) {
      throw conflictError(
        `Local results reference ${unknown.length} checkpoint(s) that are not part of the server inspection template. `
        + 'The local draft is kept for review.');
    }
  }

  /** Run a versioned mutation. On a version-conflict 409, re-read the
   * server record and retry ONCE with the fresh version only if its
   * content is provably unchanged from what this sync last saw/pushed
   * (SEC-FPA-003 — never blind-overwrite a concurrent edit with the
   * complete local state). Any divergence (or a non-DRAFT state) is a
   * surfaced conflict; the local draft is kept for review. */
  const versioned = async (
    fn: (expectedVersion: number | undefined) => Promise<any>,
  ): Promise<any> => {
    try {
      const res = await fn(version);
      if (typeof res?.version === 'number') version = res.version;
      return res;
    } catch (e: any) {
      if (e?.status !== 409) throw e;
      const cur = await deps.api<Inspection>(`/inspections/${serverId}`);
      if (cur.status !== 'DRAFT') throw e;
      if (!serverContentEquals(serverContentSnapshot(cur), expectedContent)) {
        throw conflictError(
          'This inspection was changed on the server by someone else since this device last synced. '
          + 'Sync stopped instead of overwriting those changes. The local draft is kept — review both versions before discarding either.');
      }
      version = cur.version;
      const res = await fn(version);
      if (typeof res?.version === 'number') version = res.version;
      return res;
    }
  };

  // ---- 2. Checkpoints (complete explicit state, nulls clear) ----
  // Always PUT — even with zero local results — so a checkpoint cleared
  // offline clears on the server too (FPA-QA-006).
  {
    const results = buildCheckpointResultsPayload(draft, serverCpIds);
    if (results.length) {
      await versioned((v) => deps.api(`/inspections/${serverId}/checkpoints`, {
        method: 'PUT', body: { results, expected_version: v },
      }));
      expectedContent = {
        ...expectedContent,
        results: results
          .filter((r) => r.result_value !== null || r.numeric_value != null
            || normText(r.remark) || r.gauge_id)
          .map((r): ServerContentSnapshot['results'][number] => [
            r.checkpoint_id, r.result_value ?? null, normNum(r.numeric_value),
            normText(r.remark), r.gauge_id ?? null, r.gauge_code ?? null,
            r.measurement_unit ?? null])
          .sort((a, b) => a[0].localeCompare(b[0])),
      };
      draft = { ...draft, version, updatedAt: Date.now() };
      await progress();
    }
  }

  // ---- 3. Barcodes (all types; value null deletes server-side) ----
  {
    const res = await versioned((v) => deps.api(`/inspections/${serverId}/barcodes`, {
      method: 'PUT',
      body: { barcodes: buildBarcodesPayload(draft), expected_version: v },
    }));
    expectedContent = {
      ...expectedContent,
      barcodes: draft.barcodes
        .filter((b) => normText(b.value))
        .map((b): ServerContentSnapshot['barcodes'][number] => [
          b.barcode_type, b.value, b.scan_source ?? null,
          normText(b.manual_reason)])
        .sort((a, b) => a[0].localeCompare(b[0])),
    };
    draft = {
      ...draft, version, updatedAt: Date.now(),
      barcodes: draft.barcodes.map((b) => ({
        ...b,
        validation_status: (res?.barcodes ?? [])
          .find((x: any) => x.barcode_type === b.barcode_type)?.validation_status
          ?? b.validation_status,
      })),
    };
    await progress();
  }

  // ---- 4. Grade + batch lot (explicit nulls clear stale values) ----
  {
    const patch = buildGradeBatchPatch(draft);
    const patched = await versioned((v) => deps.api(`/inspections/${serverId}`, {
      method: 'PATCH',
      body: { ...patch, expected_version: v },
    }));
    // Fold the confirmed grade/batch into the expected server content
    // (like checkpoints/barcodes/photos): without this, a submit-time
    // version-drift 409 re-read saw the NEW batch/grade against the
    // stale pre-PATCH snapshot and reported a false concurrent-edit
    // conflict instead of retrying with the fresh version.
    // Prefer the PATCH response: the backend canonicalises the pair
    // (batch text naming a lot re-links it; a linked lot restores its
    // internal code as batch_lot), so the confirmed server values can
    // differ from what was sent.
    expectedContent = {
      ...expectedContent,
      batchLot: patched && 'batch_lot' in patched
        ? normText(patched.batch_lot) : normText(patch.batch_lot),
      gradeId: patched && 'surface_grade_id' in patched
        ? patched.surface_grade_id ?? null : patch.surface_grade_id,
      materialBatchId: patched && 'material_batch_id' in patched
        ? patched.material_batch_id ?? null : patch.material_batch_id,
    };
    if (patched && 'material_batch_id' in patched
      && (patched.material_batch_id ?? null) !== (draft.materialBatchId ?? null)) {
      draft = { ...draft, materialBatchId: patched.material_batch_id ?? null };
    }
    draft = { ...draft, version, updatedAt: Date.now() };
    await progress();
  }

  // ---- 5. Photos (create idempotently by client UUID, then upload) ----
  for (let i = 0; i < draft.photoUris.length; i += 1) {
    const photo = draft.photoUris[i];
    if (photo.serverPhotoId) continue; // upload already confirmed
    const created = await deps.api<any>(`/inspections/${serverId}/photos`, {
      method: 'POST',
      body: {
        id: photo.clientPhotoId,
        photo_type: photo.photo_type,
        checkpoint_id: photo.checkpoint_id || undefined,
        content_type: 'image/jpeg',
      },
    });
    // Idempotent create may return a photo a previous attempt already
    // uploaded (READY) but whose serverPhotoId persistence was lost
    // after the merge step: re-uploading identical bytes is wasteful
    // and fails outright if the local vault file is gone, even though
    // the server already holds the evidence.
    if (created.upload_status !== 'READY') {
      await deps.uploadPhoto(created.id, photo.uri);
    }
    draft = {
      ...draft, updatedAt: Date.now(),
      photoUris: draft.photoUris.map((p, j) => (j === i
        ? { ...p, serverPhotoId: created.id } : p)),
    };
    await progress();
  }

  // ---- 5b. Photo deletions (tombstones) ----
  // Server is DRAFT here (non-DRAFT conflicted above), so DELETE is
  // legal; a 404 means a previous sync already deleted it — done.
  if (draft.deletedServerPhotoIds?.length) {
    for (const photoId of draft.deletedServerPhotoIds) {
      try {
        await deps.api(`/photos/${photoId}`, { method: 'DELETE' });
      } catch (e: any) {
        if (e?.status !== 404) throw e;
      }
    }
    draft = { ...draft, deletedServerPhotoIds: [], updatedAt: Date.now() };
    await progress();
  }

  // Photo pushes/deletions above are confirmed: fold them into the
  // expected server content so a submit-time 409 can still prove that
  // only the version drifted (SEC-FPA-003).
  expectedContent = {
    ...expectedContent,
    photos: draft.photoUris
      .filter((ph) => ph.serverPhotoId)
      .map((ph): ServerContentSnapshot['photos'][number] => [
        ph.serverPhotoId as string, 'READY', ph.photo_type ?? null,
        ph.checkpoint_id ?? null])
      .sort((a, b) => a[0].localeCompare(b[0])),
  };

  // Everything local is now on the server. Persist the fingerprint BEFORE
  // submit so a lost submit response is recognisable as success on retry.
  draft = {
    ...draft, version, syncConflict: undefined,
    lastSyncedFingerprint: draftFingerprint(draft), updatedAt: Date.now(),
  };
  await progress();

  if (!opts.submit) return { draft, submitted: false, serverStatus: 'DRAFT' };

  // ---- 6. Submit (server alone decides APPROVED/REJECTED/UNDER_REVIEW) ----
  const res = await versioned((v) => deps.api<any>(`/inspections/${serverId}/submit`, {
    method: 'POST',
    idempotencyKey: submitIdempotencyKey(draft),
    body: { expected_version: v },
  }));
  draft = {
    ...draft, version: res?.version ?? version,
    queuedSubmit: false, updatedAt: Date.now(),
  };
  await progress();
  return {
    draft, submitted: true, serverStatus: res?.status,
    inspectionNumber: res?.inspection_number, statusReasons: res?.status_reasons,
  };
}
