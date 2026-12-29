import { api, qs } from './api';

// Repeat-defect warning + change-trigger FPA API
// (backend: /machines/{id}/repeat-defects, /production-changes,
// /fpa-requirements, /change-trigger-config).
// Trigger rules/thresholds are backend-configured proposed values — never
// official factory standards. The warning never blocks an inspection and
// never pre-marks a checkpoint NG; recording a change never approves FPA.

export type ChangeType = 'MOULD' | 'MATERIAL' | 'OPERATOR' | 'SHIFT' | 'PROCESS' | 'OTHER';
export const CHANGE_TYPES: ChangeType[] = ['MOULD', 'MATERIAL', 'OPERATOR', 'SHIFT', 'PROCESS', 'OTHER'];
export const CHANGE_TYPE_LABEL: Record<ChangeType, string> = {
  MOULD: 'Mould change', MATERIAL: 'Material change',
  OPERATOR: 'Operator change', SHIFT: 'Shift change',
  PROCESS: 'Process change', OTHER: 'Other change',
};

export interface PreviousNgCheckpoint {
  checkpoint_id: string; checkpoint_code: string | null; label: string | null;
  ng_count: number; is_repeat: boolean; consecutive_ng: number; frequency: number;
  last_ng_at: string | null; last_inspector_name: string | null;
  last_remark: string | null; latest_inspection_status: string | null;
  alert_status: string | null; resolution_state: string;
}
export interface WarningScope {
  inspections_considered: number; has_previous_ng: boolean;
  repeat_checkpoint_count: number; checkpoints: PreviousNgCheckpoint[];
  last_inspections: {
    inspection_id: string; inspection_number: string | null; status: string;
    machine_code: string | null; part_number: string | null;
    submitted_at: string | null; ng_checkpoint_codes: string[];
  }[];
}
export interface RepeatDefectWarning {
  machine_id: string; machine_code: string; part_number: string | null;
  warning_only: boolean; blocking: boolean; has_warning: boolean;
  window_hours: number; min_repeat_count: number; lookback_inspections: number;
  config_is_demo: boolean;
  machine_history: WarningScope;
  machine_part_history: WarningScope | null;
  part_history: WarningScope | null;
}
export interface FpaRequirement {
  id: string; change_event_id: string; machine_code: string | null;
  machine_name: string | null; part_number: string | null; status: string;
  reasons: string[]; change_types: string[]; change_reason: string | null;
  change_occurred_at: string | null; linked_inspection_status: string | null;
  review_remarks: string | null; created_at: string;
}
export interface ProductionChangeResult {
  id: string; machine_code: string | null; part_number: string | null;
  change_types: string[]; fpa_required: boolean; duplicate: boolean;
  evaluation: { outcome?: string; detail?: string };
  requirement: FpaRequirement | null;
}
export interface TriggerConfig {
  version: number; is_demo: boolean;
  rules: Record<string, { enabled: boolean }>;
  exclusions: Record<string, string[]>;
  minimum_conditions: Record<string, boolean>;
  note: string | null; disclaimer: string;
}
export interface ProductionChangeInput {
  client_event_id: string; machine_id: string; part_id?: string | null;
  change_types: ChangeType[];
  previous_mould?: string; new_mould?: string;
  previous_material?: string; new_material?: string;
  previous_operator?: string; new_operator?: string;
  previous_shift?: string; new_shift?: string;
  previous_process?: string; new_process?: string;
  operator_name?: string; shift_name?: string; reason?: string; notes?: string;
}

/* ---------------- pure helpers (unit-tested) ---------------- */

export function primaryScope(w: RepeatDefectWarning | null | undefined): WarningScope | null {
  if (!w) return null;
  return w.machine_part_history ?? w.machine_history;
}

export function warningHeadline(w: RepeatDefectWarning | null | undefined): string {
  const scope = primaryScope(w);
  if (!scope || !scope.has_previous_ng) return 'No previous NG in the warning window';
  const n = scope.checkpoints.length;
  const repeats = scope.repeat_checkpoint_count;
  return `${n} checkpoint${n === 1 ? '' : 's'} NG before`
    + (repeats ? ` · ${repeats} repeat${repeats === 1 ? '' : 's'}` : '');
}

export function resolutionLabel(state?: string | null): string {
  switch ((state || '').toUpperCase()) {
    case 'UNRESOLVED': return 'Unresolved alert';
    case 'UNDER_REVIEW': return 'Under review';
    case 'RESOLVED': return 'Resolved';
    default: return 'Recorded';
  }
}

export function requirementPill(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'PENDING': return 'pill-warn';
    case 'CONFIRMED': return 'pill-info';
    case 'FULFILLED': return 'pill-ok';
    case 'WAIVED': return 'pill-muted';
    default: return 'pill-muted';
  }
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

const NEW_VALUE: Partial<Record<ChangeType, keyof ProductionChangeInput>> = {
  MOULD: 'new_mould', MATERIAL: 'new_material',
  OPERATOR: 'new_operator', SHIFT: 'new_shift', PROCESS: 'new_process',
};
const PREV_VALUE: Partial<Record<ChangeType, keyof ProductionChangeInput>> = {
  MOULD: 'previous_mould', MATERIAL: 'previous_material',
  OPERATOR: 'previous_operator', SHIFT: 'previous_shift',
  PROCESS: 'previous_process',
};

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
    if (!newValue) errors[newField] = `New ${type.toLowerCase()} is required`;
    else if (prevValue && prevValue.toLowerCase() === newValue.toLowerCase()) {
      errors[newField] = 'New value is the same as previous — not a change';
    }
  }
  if (!(input.reason ?? '').trim()) errors.reason = 'Reason is required';
  return errors;
}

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

/* ---------------- API ---------------- */

export const fpaTriggersApi = {
  warning: (machineId: string, partId?: string) =>
    api<RepeatDefectWarning>(
      `/machines/${machineId}/repeat-defects${qs({ part_id: partId })}`),
  requirements: (status?: string) =>
    api<{ data: FpaRequirement[] }>(`/fpa-requirements${qs({ status, limit: 200 })}`)
      .then((r) => r.data ?? []),
  recordChange: (input: ProductionChangeInput) =>
    api<ProductionChangeResult>('/production-changes', { method: 'POST', body: input }),
  review: (id: string, action: 'CONFIRM' | 'WAIVE', remarks?: string) =>
    api<FpaRequirement>(`/fpa-requirements/${id}/review`, {
      method: 'POST',
      body: { action, ...(remarks?.trim() ? { remarks: remarks.trim() } : {}) },
    }),
  triggerConfig: () => api<TriggerConfig>('/change-trigger-config'),
  saveTriggerConfig: (cfg: TriggerConfig) =>
    api<TriggerConfig>('/change-trigger-config', {
      method: 'PUT',
      body: {
        rules: cfg.rules, exclusions: cfg.exclusions,
        minimum_conditions: cfg.minimum_conditions, note: cfg.note,
      },
    }),
  validityPolicy: () => api<ValidityPolicy>('/fpa-triggers/validity-policy'),
  saveValidityPolicy: (policy: ValidityPolicy) =>
    api<ValidityPolicy>('/fpa-triggers/validity-policy', {
      method: 'PUT',
      body: {
        validity_hours: policy.validity_hours,
        expiring_soon_minutes: policy.expiring_soon_minutes,
        expire_on_shift_change: policy.expire_on_shift_change,
        block_on_expired: policy.block_on_expired,
        block_on_missing_fpa: policy.block_on_missing_fpa,
        block_on_open_requirement: policy.block_on_open_requirement,
        block_on_quarantine: policy.block_on_quarantine,
        block_on_changeover: policy.block_on_changeover,
        note: policy.note,
      },
    }),
  releaseStatus: () =>
    api<{ data: ReleaseGate[]; policy: ValidityPolicy }>(
      '/fpa-triggers/release-status'),
  releaseGate: (machineId: string, partId?: string) =>
    api<ReleaseGate>(`/machines/${machineId}/release-gate${qs({ part_id: partId })}`),
  // Release check requires the FULL gate key (part + revision +
  // non-blank batch/lot); the server blocks a partial key (409).
  releaseCheck: (machineId: string, key: ReleaseCheckKey) =>
    api<ReleaseGate>(`/machines/${machineId}/release-check`, {
      method: 'POST',
      body: {
        part_id: key.part_id,
        part_revision_id: key.part_revision_id,
        batch_lot: key.batch_lot.trim(),
        ...(key.material_batch_id
          ? { material_batch_id: key.material_batch_id } : {}),
      },
    }),
};

/* ---------------- Phase 1: FPA validity + release gate ---------------- */

export type ReleaseGateState = 'VALID' | 'EXPIRING_SOON' | 'EXPIRED'
  | 'FPA_REQUIRED' | 'QUARANTINED' | 'CHANGEOVER_OPEN' | 'BLOCKED';

export interface ValidityPolicy {
  version: number; is_demo: boolean;
  validity_hours: number; expiring_soon_minutes: number;
  expire_on_shift_change: boolean;
  block_on_expired: boolean; block_on_missing_fpa: boolean;
  block_on_open_requirement: boolean; block_on_quarantine: boolean;
  block_on_changeover: boolean;
  note: string | null; disclaimer: string;
}
export interface ReleaseCheckKey {
  part_id: string;
  part_revision_id: string;
  batch_lot: string;
  material_batch_id?: string | null;
}
export interface ReleaseGate {
  machine_id: string; machine_code: string | null;
  machine_name: string | null; part_id: string | null;
  part_number: string | null;
  batch_lot?: string | null; part_revision_id?: string | null;
  revision_code?: string | null; scope?: string;
  state: ReleaseGateState;
  can_release: boolean;
  blocking_reasons: { code: string; message: string }[];
  warnings: { code: string; message: string }[];
  approved_inspection_number: string | null;
  valid_until: string | null; minutes_remaining: number | null;
  policy_version: number; policy_is_demo: boolean;
  disclaimer: string | null; evaluated_at: string;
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
export function releaseGatePill(state?: string | null): string {
  switch ((state || '').toUpperCase()) {
    case 'VALID': return 'pill-ok';
    case 'EXPIRING_SOON': return 'pill-warn';
    case 'EXPIRED': case 'FPA_REQUIRED':
    case 'QUARANTINED': case 'CHANGEOVER_OPEN':
    case 'BLOCKED': return 'pill-ng';
    default: return 'pill-muted';
  }
}
