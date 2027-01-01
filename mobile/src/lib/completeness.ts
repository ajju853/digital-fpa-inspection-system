import { BARCODE_STEPS } from './barcodes';
import { validateBarcode, validateBatchLot } from './validate';
import { checkpointNeedsGauge } from './gauges';
import { barcodePhotoStatus } from './barcodePhotos';
import { hasVerdict } from './checklistGate';

/**
 * Sync-resolvable items are the ONLY missing entries the sync sequence
 * itself fixes before submit (server creation, uploading an already
 * captured photo). Everything else is a HARD gate: the server 422s an
 * incomplete submit, so no screen may filter it out or offer a
 * "submit anyway" bypass for it (NG defect photo included).
 * Classification lives here, next to the messages, so summary/submit
 * cannot drift apart with their own substring filters.
 */
export function isSyncResolvableMissing(m: string): boolean {
  return m.includes('Not created on server')
    || m.includes('not uploaded yet');
}

/** Hard submit blockers: missing items sync cannot resolve itself. */
export function hardMissingItems(draft: any): string[] {
  return missingItems(draft).filter((m) => !isSyncResolvableMissing(m));
}

export function missingItems(draft: any): string[] {
  if (!draft) return ['No active inspection'];
  const m: string[] = [];
  if (!draft.machine) m.push('Machine not selected');
  if (!draft.part || !draft.revision) m.push('Part / revision not selected');
  // Same rule as part-info entry: a lot edited after Proceed (or a
  // legacy/corrupt resumed draft) with invalid chars / over-length
  // must block here, not reach the server as a 422 sync conflict.
  if (typeof draft.batchLot !== 'string' || !draft.batchLot.trim()) m.push('Batch / lot missing');
  else if (!validateBatchLot(draft.batchLot).ok) m.push('Batch / lot has invalid characters');
  // Legacy/corrupt resumed drafts may lack these collections entirely;
  // the submit gate must report them missing, never crash the list screen.
  const barcodes = Array.isArray(draft.barcodes) ? draft.barcodes : [];
  const results = draft.results && typeof draft.results === 'object' ? draft.results : {};
  for (const s of BARCODE_STEPS) {
    const b = barcodes.find((x: any) => x?.barcode_type === s.type);
    if (!b) { m.push(`${s.title} missing`); continue; }
    if (!validateBarcode(b.value ?? '').ok) m.push(`${s.title} is invalid — re-scan`);
    if (b.scan_source === 'MANUAL' && !b.manual_reason?.trim?.()) m.push(`${s.title}: manual-entry reason required`);
  }
  // Disabled placeholder checkpoints are never required of the inspector.
  const cps = (Array.isArray(draft.checkpoints) ? draft.checkpoints : [])
    .filter((c: any) => c?.is_enabled !== false);
  // Same verdict rule as the checklist gate: OK/NG or a finite numeric
  // measurement counts; garbage result_value / NaN stays pending.
  const pending = cps.filter((c: any) => c.is_required && !hasVerdict(results[c.checkpoint_id]));
  if (pending.length) m.push(`${pending.length} required checkpoint(s) not marked`);
  const gaugeMissing = cps.filter((c: any) => checkpointNeedsGauge(c)
    && hasVerdict(results[c.checkpoint_id])
    && !results[c.checkpoint_id]?.gauge_id && !results[c.checkpoint_id]?.gauge_code);
  if (gaugeMissing.length) m.push(`Calibrated gauge required for checkpoint(s): ${gaugeMissing.map((c: any) => c.code).join(', ')} (select/scan in checkpoint detail)`);
  const ngNoRemark = cps.filter((c: any) => results[c.checkpoint_id]?.result_value === 'NG' && !results[c.checkpoint_id]?.remark?.trim?.());
  if (ngNoRemark.length) m.push(`${ngNoRemark.length} NG checkpoint(s) need remarks`);
  // Server submit gate: photo_required checkpoints need an UPLOADED (READY)
  // photo linked to that checkpoint — a general/local-only photo is not
  // enough. Never-captured is a HARD missing item (sync has nothing to
  // upload, so it must never be filtered out as sync-resolvable);
  // captured-but-not-uploaded IS sync-resolvable (the sync sequence
  // uploads it before submit, online or from the offline queue).
  const photoUris = Array.isArray(draft.photoUris) ? draft.photoUris : [];
  const photoNeverCaptured = cps.filter((c: any) => c.photo_required &&
    !photoUris.some((p: any) => p?.checkpoint_id === c.checkpoint_id));
  if (photoNeverCaptured.length) m.push(`Photo required for checkpoint(s): ${photoNeverCaptured.map((c: any) => c.code).join(', ')} (capture in checkpoint detail)`);
  const photoNotUploaded = cps.filter((c: any) => c.photo_required &&
    photoUris.some((p: any) => p?.checkpoint_id === c.checkpoint_id)
    && !photoUris.some((p: any) => p?.checkpoint_id === c.checkpoint_id && p.serverPhotoId));
  if (photoNotUploaded.length) m.push(`Photo required for checkpoint(s): ${photoNotUploaded.map((c: any) => c.code).join(', ')} photo not uploaded yet (reconnect to upload)`);
  // DEF-002: EVERY NG checkpoint needs a defect photo linked to that
  // checkpoint, whether or not photo_required is set — the server
  // rejects the submit without a READY one. A captured-but-not-yet-
  // uploaded local photo satisfies this gate (sync uploads it before
  // submitting, online or from the offline queue); never capturing
  // one must block here instead of failing later as a sync conflict.
  const ngNoPhoto = cps.filter((c: any) =>
    results[c.checkpoint_id]?.result_value === 'NG'
    && !photoUris.some((p: any) => p?.checkpoint_id === c.checkpoint_id));
  if (ngNoPhoto.length) m.push(`NG defect photo required for checkpoint(s): ${ngNoPhoto.map((c: any) => c.code).join(', ')} (open checkpoint detail and capture)`);
  for (const s of barcodePhotoStatus(photoUris)) {
    if (!s.present) m.push(`${s.title} photo missing (capture barcode label photo)`);
    else if (!s.uploaded) m.push(`${s.title} photo not uploaded yet (reconnect to upload)`);
  }
  if (!draft.gradeId) m.push('Surface grade not selected');
  if (!photoUris.length) m.push('No evidence photo captured');
  if (!draft.serverId) m.push('Not created on server yet (offline)');
  return m;
}
