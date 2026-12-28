/**
 * Compact-checklist logic (pure, unit-tested): pending detection for the
 * "Next pending" jump, the Save & continue gate, and OK/NG selection
 * styling (selected = solid green/red, unselected = pale tint).
 */
import { C } from '../theme';
import { Checkpoint, CheckpointResult, ResultValue } from './types';

export function hasCheckpointResult(result?: CheckpointResult | null): boolean {
  // Only a real verdict counts: a stray 'UNSET'/garbage result_value from a
  // resumed server draft must stay pending (same rule as checklistGate),
  // and a NaN numeric value is not a measurement.
  return result?.result_value === 'OK' || result?.result_value === 'NG'
    || (result?.numeric_value != null && Number.isFinite(result.numeric_value));
}

const isEnabled = (cp: Checkpoint) => cp.is_enabled !== false;

/** Pending = unmarked, or NG without the mandatory remark. */
export function isCheckpointPending(
  cp: Checkpoint,
  results: Record<string, CheckpointResult>,
): boolean {
  if (!isEnabled(cp)) return false; // disabled placeholders are never pending
  const r = results[cp.checkpoint_id];
  if (!hasCheckpointResult(r)) return true;
  return r?.result_value === 'NG' && !r?.remark?.trim();
}

export function pendingCheckpoints(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
): Checkpoint[] {
  return cps.filter((c) => isCheckpointPending(c, results));
}

/**
 * Index of the next pending checkpoint after `fromIndex`, wrapping to the
 * start of the list. Returns -1 when nothing is pending.
 */
export function nextPendingIndex(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
  fromIndex = -1,
): number {
  if (!cps.length) return -1;
  const from = Number.isFinite(fromIndex) ? Math.trunc(fromIndex) : -1;
  for (let step = 1; step <= cps.length; step++) {
    // Normalised modulo: a stale/out-of-range cursor can never index -1.
    const i = (((from + step) % cps.length) + cps.length) % cps.length;
    if (isCheckpointPending(cps[i], results)) return i;
  }
  return -1;
}

export function requiredMissingCount(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
): number {
  return cps.filter((c) => isEnabled(c) && c.is_required && !hasCheckpointResult(results[c.checkpoint_id])).length;
}

export function ngMissingRemarkCount(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
): number {
  return cps.filter((c) => {
    if (!isEnabled(c)) return false;
    const r = results[c.checkpoint_id];
    return r?.result_value === 'NG' && !r?.remark?.trim();
  }).length;
}

/** Save & continue gate: every required checkpoint marked + NG remarks present. */
export function canSaveChecklist(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
): boolean {
  return cps.some(isEnabled)
    && requiredMissingCount(cps, results) === 0
    && ngMissingRemarkCount(cps, results) === 0;
}

/**
 * Whether the Save & continue button is disabled. An empty / all-disabled
 * list (offline draft, checkpoints not loaded yet) is NOT blocked: the tap
 * must reach the explanation + continue-to-grades alert instead of
 * dead-ending on a disabled button with no hint.
 */
export function isSaveBlocked(
  cps: Checkpoint[],
  results: Record<string, CheckpointResult>,
  gaugeMissingCount = 0,
): boolean {
  return cps.some(isEnabled)
    && (!canSaveChecklist(cps, results) || gaugeMissingCount > 0);
}

export interface OkNgSelectionStyle {
  selected: boolean;
  backgroundColor: string;
  borderColor: string;
  textColor: string;
}

/** Selected OK = solid green, selected NG = solid red; unselected = tint. */
export function okNgSelectionStyle(value: ResultValue, kind: 'OK' | 'NG'): OkNgSelectionStyle {
  const selected = value === kind;
  const solid = kind === 'OK' ? C.ok : C.ng;
  const tint = kind === 'OK' ? C.okBg : C.ngBg;
  const dark = kind === 'OK' ? C.okDark : C.ngDark;
  return {
    selected,
    backgroundColor: selected ? solid : tint,
    borderColor: selected ? solid : solid + '66',
    textColor: selected ? (kind === 'NG' ? C.onNg : '#121412') : dark, // obsidian: black on #FF3B30; daylight NG #DC2626 needs white (C.onNg)
  };
}
