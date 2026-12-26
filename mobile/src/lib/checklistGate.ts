/** 'Save & continue' gate: enabled only when every enabled required
 * checkpoint has a verdict (result_value OK/NG or a numeric value). */
export interface GateCheckpoint { checkpoint_id: string; is_enabled?: boolean; is_required?: boolean }
export type GateResults = Record<string, { result_value?: string | null; numeric_value?: number | null } | undefined>;

export const hasVerdict = (r?: { result_value?: string | null; numeric_value?: number | null }) =>
  r?.result_value === 'OK' || r?.result_value === 'NG'
  || (r?.numeric_value != null && Number.isFinite(r.numeric_value));

export function remainingRequiredCount(checkpoints: GateCheckpoint[], results: GateResults): number {
  return checkpoints.filter((c) => c.is_enabled !== false && c.is_required && !hasVerdict(results[c.checkpoint_id])).length;
}

export function canSaveAndContinue(checkpoints: GateCheckpoint[], results: GateResults): boolean {
  const enabled = checkpoints.filter((c) => c.is_enabled !== false);
  return enabled.length > 0 && remainingRequiredCount(checkpoints, results) === 0;
}
