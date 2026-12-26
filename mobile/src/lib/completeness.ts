import { BARCODE_STEPS } from './barcodes';

export function missingItems(draft: any): string[] {
  if (!draft) return ['No active inspection'];
  const m: string[] = [];
  if (!draft.machine) m.push('Machine not selected');
  if (!draft.part || !draft.revision) m.push('Part / revision not selected');
  if (!draft.batchLot?.trim()) m.push('Batch / lot missing');
  for (const s of BARCODE_STEPS) if (!draft.barcodes.some((b: any) => b.barcode_type === s.type)) m.push(`${s.title} missing`);
  const pending = (draft.checkpoints ?? []).filter((c: any) => c.is_required && !draft.results[c.checkpoint_id]?.result_value);
  if (pending.length) m.push(`${pending.length} required checkpoint(s) not marked`);
  const ngNoRemark = (draft.checkpoints ?? []).filter((c: any) => draft.results[c.checkpoint_id]?.result_value === 'NG' && !draft.results[c.checkpoint_id]?.remark?.trim());
  if (ngNoRemark.length) m.push(`${ngNoRemark.length} NG checkpoint(s) need remarks`);
  if (!draft.gradeId) m.push('Surface grade not selected');
  if (!draft.photoUris?.length) m.push('No evidence photo captured');
  if (!draft.serverId) m.push('Not created on server yet (offline)');
  return m;
}
