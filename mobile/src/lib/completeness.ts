import { BARCODE_STEPS } from './barcodes';
import { validateBarcode } from './validate';
import { checkpointNeedsGauge } from './gauges';
import { barcodePhotoStatus } from './barcodePhotos';

export function missingItems(draft: any): string[] {
  if (!draft) return ['No active inspection'];
  const m: string[] = [];
  if (!draft.machine) m.push('Machine not selected');
  if (!draft.part || !draft.revision) m.push('Part / revision not selected');
  if (!draft.batchLot?.trim()) m.push('Batch / lot missing');
  for (const s of BARCODE_STEPS) {
    const b = draft.barcodes.find((x: any) => x.barcode_type === s.type);
    if (!b) { m.push(`${s.title} missing`); continue; }
    if (!validateBarcode(b.value ?? '').ok) m.push(`${s.title} is invalid — re-scan`);
    if (b.scan_source === 'MANUAL' && !b.manual_reason?.trim()) m.push(`${s.title}: manual-entry reason required`);
  }
  // Disabled placeholder checkpoints are never required of the inspector.
  const cps = (draft.checkpoints ?? []).filter((c: any) => c.is_enabled !== false);
  const pending = cps.filter((c: any) => c.is_required && !draft.results[c.checkpoint_id]?.result_value);
  if (pending.length) m.push(`${pending.length} required checkpoint(s) not marked`);
  const gaugeMissing = cps.filter((c: any) => checkpointNeedsGauge(c)
    && (draft.results[c.checkpoint_id]?.result_value || draft.results[c.checkpoint_id]?.numeric_value != null)
    && !draft.results[c.checkpoint_id]?.gauge_id && !draft.results[c.checkpoint_id]?.gauge_code);
  if (gaugeMissing.length) m.push(`Calibrated gauge required for checkpoint(s): ${gaugeMissing.map((c: any) => c.code).join(', ')} (select/scan in checkpoint detail)`);
  const ngNoRemark = cps.filter((c: any) => draft.results[c.checkpoint_id]?.result_value === 'NG' && !draft.results[c.checkpoint_id]?.remark?.trim());
  if (ngNoRemark.length) m.push(`${ngNoRemark.length} NG checkpoint(s) need remarks`);
  // Server submit gate: photo_required checkpoints need an UPLOADED (READY)
  // photo linked to that checkpoint — a general/local-only photo is not enough.
  const photoMissing = cps.filter((c: any) => c.photo_required &&
    !(draft.photoUris ?? []).some((p: any) => p.checkpoint_id === c.checkpoint_id && p.serverPhotoId));
  if (photoMissing.length) m.push(`Photo required for checkpoint(s): ${photoMissing.map((c: any) => c.code).join(', ')} (capture + upload)`);
  for (const s of barcodePhotoStatus(draft.photoUris)) {
    if (!s.present) m.push(`${s.title} photo missing (capture barcode label photo)`);
    else if (!s.uploaded) m.push(`${s.title} photo not uploaded yet (reconnect to upload)`);
  }
  if (!draft.gradeId) m.push('Surface grade not selected');
  if (!draft.photoUris?.length) m.push('No evidence photo captured');
  if (!draft.serverId) m.push('Not created on server yet (offline)');
  return m;
}
