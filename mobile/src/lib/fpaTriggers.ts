/**
 * Repeat-defect warning at inspection start + change-trigger FPA.
 *
 * Pure helpers (panel summarisation, change-form validation, requirement
 * labels) live here so they are unit-tested in __tests__/fpa-triggers.test.ts
 * without an RN runtime. Backend RBAC/rules are the source of truth; the
 * client never decides whether FPA is required, never pre-marks a checkpoint
 * NG, and never blocks starting an inspection because of a warning.
 */
import { api } from './api';

/* ---------------- types (mirror backend serializers) ---------------- */

export interface NgOccurrence {
  inspection_id: string;
  inspection_number: string | null;
  inspection_status: string;
  machine_code: string | null;
  part_number: string | null;
  submitted_at: string | null;
  inspector_name: string | null;
  remark: string | null;
  photo_count: number;
  photos: { id: string; caption: string | null; content_type: string }[];
  photos_redacted: boolean;
}

export interface PreviousNgCheckpoint {
  checkpoint_id: string;
  checkpoint_code: string | null;
  label: string | null;
  ng_count: number;
  is_repeat: boolean;
  consecutive_ng: number;
  frequency: number;
  last_ng_at: string | null;
  last_inspector_name: string | null;
  last_remark: string | null;
  latest_inspection_status: string | null;
  alert_status: string | null;
  resolution_state: string; // UNRESOLVED | UNDER_REVIEW | RESOLVED | RECORDED
  occurrences: NgOccurrence[];
}

export interface WarningScope {
  inspections_considered: number;
  has_previous_ng: boolean;
  repeat_checkpoint_count: number;
  checkpoints: PreviousNgCheckpoint[];
  last_inspections: {
    inspection_id: string;
    inspection_number: string | null;
    status: string;
    machine_code: string | null;
    part_number: string | null;
    inspector_name: string | null;
    submitted_at: string | null;
    ng_checkpoint_codes: string[];
  }[];
}

export interface RepeatDefectWarning {
  machine_id: string;
  machine_code: string;
  machine_name: string;
  part_id: string | null;
  part_number: string | null;
  warning_only: boolean;
  blocking: boolean;
  has_warning: boolean;
  window_hours: number;
  min_repeat_count: number;
  lookback_inspections: number;
  config_is_demo: boolean;
  machine_history: WarningScope;
  machine_part_history: WarningScope | null;
  part_history: WarningScope | null;
}

export type ChangeType = 'MOULD' | 'MATERIAL' | 'OPERATOR' | 'SHIFT' | 'PROCESS' | 'OTHER';
export const CHANGE_TYPES: ChangeType[] = ['MOULD', 'MATERIAL', 'OPERATOR', 'SHIFT', 'PROCESS', 'OTHER'];

export interface FpaRequirement {
  id: string;
  change_event_id: string;
  machine_id: string;
  machine_code: string | null;
  machine_name: string | null;
  part_id: string | null;
  part_number: string | null;
  status: string; // PENDING | CONFIRMED | FULFILLED | WAIVED
  reasons: string[];
  change_types: string[];
  change_reason: string | null;
  change_occurred_at: string | null;
  linked_inspection_id: string | null;
  linked_inspection_status: string | null;
  review_remarks: string | null;
  created_at: string;
}

export interface ProductionChangeResult {
  id: string;
  machine_code: string | null;
  part_number: string | null;
  change_types: string[];
  fpa_required: boolean;
  duplicate: boolean;
  evaluation: { outcome?: string; detail?: string; [key: string]: unknown };
  requirement: FpaRequirement | null;
}

export interface ProductionChangeInput {
  client_event_id: string;
  machine_id: string;
  part_id?: string | null;
  part_revision_id?: string | null;
  change_types: ChangeType[];
  previous_mould?: string;
  new_mould?: string;
  previous_material?: string;
  new_material?: string;
  previous_operator?: string;
  new_operator?: string;
  previous_shift?: string;
  new_shift?: string;
  previous_process?: string;
  new_process?: string;
  operator_name?: string;
  shift_name?: string;
  reason?: string;
  notes?: string;
}

/* ---------------- pure helpers: warning panel ---------------- */

/** The scope the panel leads with: machine+part when a part is selected. */
export function primaryScope(w: RepeatDefectWarning | null | undefined): WarningScope | null {
  if (!w) return null;
  return w.machine_part_history ?? w.machine_history;
}

export interface WarningSummary {
  hasWarning: boolean;
  /** e.g. "2 checkpoints were NG before · 1 repeat" */
  headline: string;
  repeatCount: number;
  checkpointCount: number;
  /** Top rows for the panel (repeats first, then most frequent). */
  rows: PreviousNgCheckpoint[];
}

export function summarizeWarning(
  w: RepeatDefectWarning | null | undefined,
  maxRows = 5,
): WarningSummary {
  const scope = primaryScope(w);
  if (!w || !scope || !scope.has_previous_ng) {
    return { hasWarning: false, headline: 'No previous NG in the warning window',
             repeatCount: 0, checkpointCount: 0, rows: [] };
  }
  const rows = [...scope.checkpoints]
    .sort((a, b) => Number(b.is_repeat) - Number(a.is_repeat)
      || b.ng_count - a.ng_count
      || String(a.checkpoint_code).localeCompare(String(b.checkpoint_code)))
    .slice(0, maxRows);
  const n = scope.checkpoints.length;
  const repeats = scope.repeat_checkpoint_count;
  return {
    hasWarning: true,
    headline: `${n} checkpoint${n === 1 ? '' : 's'} NG before`
      + (repeats ? ` · ${repeats} repeat${repeats === 1 ? '' : 's'}` : ''),
    repeatCount: repeats,
    checkpointCount: n,
    rows,
  };
}

export function resolutionLabel(state?: string | null): string {
  switch ((state || '').toUpperCase()) {
    case 'UNRESOLVED': return 'Unresolved alert';
    case 'UNDER_REVIEW': return 'Under review';
    case 'RESOLVED': return 'Resolved';
    case 'RECORDED': return 'Recorded';
    default: return 'Recorded';
  }
}

export function repeatBadge(row: Pick<PreviousNgCheckpoint, 'ng_count' | 'is_repeat' | 'consecutive_ng'>): string {
  const base = `${row.ng_count}× NG`;
  if (row.consecutive_ng >= 2) return `${base} · ${row.consecutive_ng} in a row`;
  return row.is_repeat ? `${base} · repeat` : base;
}

/* ---------------- pure helpers: production change form ---------------- */

const NEW_VALUE: Partial<Record<ChangeType, keyof ProductionChangeInput>> = {
  MOULD: 'new_mould', MATERIAL: 'new_material',
  OPERATOR: 'new_operator', SHIFT: 'new_shift', PROCESS: 'new_process',
};
const PREV_VALUE: Partial<Record<ChangeType, keyof ProductionChangeInput>> = {
  MOULD: 'previous_mould', MATERIAL: 'previous_material',
  OPERATOR: 'previous_operator', SHIFT: 'previous_shift',
  PROCESS: 'previous_process',
};
export const CHANGE_TYPE_LABEL: Record<ChangeType, string> = {
  MOULD: 'Mould change', MATERIAL: 'Material change',
  OPERATOR: 'Operator change', SHIFT: 'Shift change',
  PROCESS: 'Process change', OTHER: 'Other change',
};

/**
 * Client-side completeness check mirroring backend minimum conditions.
 * Returns field -> message; empty object means submittable. The backend
 * re-validates everything and alone decides whether FPA is required.
 */
export function validateProductionChange(
  input: Partial<ProductionChangeInput>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!input.machine_id) errors.machine_id = 'Select a machine';
  const types = input.change_types ?? [];
  if (!types.length) errors.change_types = 'Select at least one change type';
  for (const type of types) {
    const newField = NEW_VALUE[type];
    if (!newField) continue;
    const newValue = String(input[newField] ?? '').trim();
    const prevValue = String(input[PREV_VALUE[type]!] ?? '').trim();
    if (!newValue) {
      errors[newField] = `New ${type.toLowerCase()} is required`;
    } else if (prevValue && prevValue.toLowerCase() === newValue.toLowerCase()) {
      errors[newField] = 'New value is the same as previous — not a change';
    }
  }
  if (!(input.reason ?? '').trim()) errors.reason = 'Reason is required';
  return errors;
}

export function requirementStatusLabel(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'PENDING': return 'FPA pending';
    case 'CONFIRMED': return 'FPA confirmed by QE';
    case 'FULFILLED': return 'FPA fulfilled';
    case 'WAIVED': return 'Waived by QE';
    default: return status || 'Unknown';
  }
}

export const isOpenRequirement = (r: Pick<FpaRequirement, 'status'>): boolean =>
  ['PENDING', 'CONFIRMED'].includes((r.status || '').toUpperCase());

export function sortRequirements<T extends Pick<FpaRequirement, 'status' | 'created_at'>>(
  rows: T[],
): T[] {
  return [...rows].sort((a, b) =>
    Number(isOpenRequirement(b)) - Number(isOpenRequirement(a))
    || String(b.created_at).localeCompare(String(a.created_at)));
}

/** Outcome copy after recording a change — never claims an approval. */
export function changeOutcomeMessage(result: ProductionChangeResult): string {
  if (result.duplicate) {
    return 'This change was already recorded — no duplicate requirement was created.';
  }
  if (result.requirement) {
    return `FPA required: a pending requirement was created for `
      + `${result.machine_code ?? 'this machine'}`
      + `${result.part_number ? ` / ${result.part_number}` : ''}. `
      + 'Inspector and Quality Engineer were notified in-app.';
  }
  switch (result.evaluation?.outcome) {
    case 'PENDING_REQUIREMENT_ALREADY_OPEN':
      return 'FPA is already pending for this machine/part — no duplicate requirement was created.';
    case 'APPROVED_FPA_ALREADY_AFTER_CHANGE':
      return 'An approved FPA already exists after this change, so no new requirement was created.';
    case 'NO_ENABLED_TRIGGER':
      return 'Change recorded. No enabled trigger rule requires FPA for this change '
        + '(shift-change trigger is configurable and defaults off).';
    default:
      return 'Change recorded. No FPA requirement was created for this change.';
  }
}

/* ---------------- API calls ---------------- */

export function fetchRepeatDefectWarning(
  machineId: string,
  opts: { partId?: string | null; partRevisionId?: string | null } = {},
) {
  const q = new URLSearchParams();
  if (opts.partId) q.set('part_id', opts.partId);
  if (opts.partRevisionId) q.set('part_revision_id', opts.partRevisionId);
  const qs = q.toString();
  return api<RepeatDefectWarning>(
    `/machines/${machineId}/repeat-defects${qs ? `?${qs}` : ''}`);
}

export const fetchFpaRequirements = (machineId?: string) =>
  api<{ data: FpaRequirement[] }>(
    // limit=max: the server default (100) silently hid older
    // pending requirements from the work queue.
    `/fpa-requirements?limit=500${machineId ? `&machine_id=${encodeURIComponent(machineId)}` : ''}`)
    .then((r) => sortRequirements(r.data ?? []));

export const recordProductionChange = (input: ProductionChangeInput) =>
  api<ProductionChangeResult>('/production-changes', { method: 'POST', body: input });

export const reviewFpaRequirement = (
  id: string, action: 'CONFIRM' | 'WAIVE', remarks?: string,
) => api<FpaRequirement>(`/fpa-requirements/${id}/review`, {
  method: 'POST',
  body: { action, ...(remarks?.trim() ? { remarks: remarks.trim() } : {}) },
});

/* ---------------- Phase 1: FPA validity + release gate ---------------- */

export type ReleaseGateState = 'VALID' | 'EXPIRING_SOON' | 'EXPIRED'
  | 'FPA_REQUIRED' | 'QUARANTINED' | 'CHANGEOVER_OPEN' | 'BLOCKED';

export interface ReleaseGate {
  machine_id: string;
  machine_code: string | null;
  part_id: string | null;
  part_number: string | null;
  batch_lot?: string | null; part_revision_id?: string | null;
  revision_code?: string | null; scope?: string;
  state: ReleaseGateState;
  can_release: boolean;
  blocking_reasons: { code: string; message: string }[];
  warnings: { code: string; message: string }[];
  approved_inspection_number: string | null;
  valid_until: string | null;
  minutes_remaining: number | null;
  policy_is_demo: boolean;
}

export function releaseGateLabel(state?: string | null): string {
  switch ((state || '').toUpperCase()) {
    case 'VALID': return 'FPA valid';
    case 'EXPIRING_SOON': return 'FPA expiring soon';
    case 'EXPIRED': return 'FPA expired';
    case 'FPA_REQUIRED': return 'FPA required';
    case 'QUARANTINED': return 'Quarantined';
    case 'CHANGEOVER_OPEN': return 'Changeover open';
    case 'BLOCKED': return 'Release blocked';
    default: return 'Release status unknown';
  }
}

/** Compact badge copy, e.g. "FPA valid · 10h left" / "FPA expired". */
export function releaseGateBadgeText(gate: ReleaseGate | null | undefined): string {
  if (!gate) return '';
  const label = releaseGateLabel(gate.state);
  const mins = gate.minutes_remaining;
  if ((gate.state === 'VALID' || gate.state === 'EXPIRING_SOON')
      && mins != null && mins > 0) {
    const left = mins >= 60 ? `${Math.floor(mins / 60)}h left` : `${mins}m left`;
    return `${label} · ${left}`;
  }
  return label;
}

export const fetchReleaseGate = (
  machineId: string, partId?: string | null,
  opts: { partRevisionId?: string | null; batchLot?: string | null } = {},
) => {
  const q = new URLSearchParams();
  if (partId) q.set('part_id', partId);
  if (opts.partRevisionId) q.set('part_revision_id', opts.partRevisionId);
  if (opts.batchLot) q.set('batch_lot', opts.batchLot);
  const qs = q.toString();
  return api<ReleaseGate>(
    `/machines/${machineId}/release-gate${qs ? `?${qs}` : ''}`);
};

export const fetchReleaseStatus = () =>
  api<{ data: ReleaseGate[] }>('/fpa-triggers/release-status')
    .then((r) => r.data ?? []);
