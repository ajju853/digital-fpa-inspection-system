// Audit-log presentation helpers. Entity-type values must match the
// backend exactly (services.audit call sites) — the filter is an exact
// match server-side, so a guessed value like "template" or
// "shift_handover" silently returns zero rows forever.

export interface AuditEntityOption { value: string; label: string; }

export const AUDIT_ENTITY_OPTIONS: AuditEntityOption[] = [
  { value: 'inspection', label: 'Inspection' },
  { value: 'machine', label: 'Machine' },
  { value: 'part', label: 'Part' },
  { value: 'inspection_template', label: 'Inspection template' },
  { value: 'checkpoint', label: 'Checkpoint' },
  { value: 'surface_grade', label: 'Surface grade' },
  { value: 'golden_sample', label: 'Golden sample' },
  { value: 'gauge', label: 'Gauge' },
  { value: 'user', label: 'User' },
  { value: 'application_setting', label: 'Application setting' },
  { value: 'report_export', label: 'Report export' },
  { value: 'qr_label_download', label: 'QR label download' },
  { value: 'import_job', label: 'Import job' },
  { value: 'device', label: 'Device sync' },
  { value: 'fpa_requirement', label: 'FPA requirement' },
  { value: 'change_trigger_config', label: 'Change trigger config' },
  { value: 'production_shift', label: 'Production shift' },
  { value: 'production_change_event', label: 'Production change event' },
  { value: 'repeat_defect_alert', label: 'Repeat defect alert' },
  { value: 'quality_alert_config', label: 'Quality alert config' },
  { value: 'health_score_configuration', label: 'Health score configuration' },
  { value: 'shift_handover_record', label: 'Shift handover' },
  // PERMISSION_DENIED rows (routers deps) — security events must be
  // filterable, not only findable by free-text search.
  { value: 'permission', label: 'Permission denied' },
  { value: 'ncr_record', label: 'NCR / CAPA' },
  { value: 'quarantine_record', label: 'Quarantine / containment' },
  { value: 'changeover_clearance', label: 'Changeover clearance' },
  { value: 'patrol_schedule', label: 'Patrol schedule' },
  { value: 'patrol_config', label: 'Patrol policy' },
  { value: 'fpa_validity_policy', label: 'FPA validity policy' },
  { value: 'supplier', label: 'Supplier' },
  { value: 'supplier_material', label: 'Supplier material' },
  { value: 'grn_receipt', label: 'GRN receipt' },
  { value: 'material_batch', label: 'Material batch / lot' },
  { value: 'iqc_inspection', label: 'IQC inspection' },
  { value: 'supplier_scorecard', label: 'Supplier scorecard' },
  { value: 'supplier_scorecard_config', label: 'Scorecard config' },
  { value: 'sqm_report', label: 'SQM report' },
];

const ENTITY_LABELS = new Map(AUDIT_ENTITY_OPTIONS.map((o) => [o.value, o.label]));

/** Human label for an entity type; unknown future types are title-cased, never hidden. */
export function auditEntityLabel(entityType: string): string {
  return ENTITY_LABELS.get(entityType)
    ?? entityType.split('_').filter(Boolean)
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

/** "USER_ROLES_CHANGED" -> "User roles changed" for display (raw kept in title). */
export function auditActionLabel(action: string): string {
  const words = action.split('_').filter(Boolean).map((w) => w.toLowerCase());
  if (words.length === 0) return action;
  words[0] = words[0].charAt(0).toUpperCase() + words[0].slice(1);
  return words.join(' ');
}

export interface AuditActorDisplay { name: string; username: string | null; role: string | null; }

/**
 * Actor cell: prefer the API's actor_name/actor_username (joined server
 * side), fall back to the users-list label for older rows. An empty role
 * string becomes null so no blank pill renders.
 */
export function auditActorDisplay(
  row: { actor_name?: string | null; actor_username?: string | null },
  fallback: { name: string; role: string | null },
): AuditActorDisplay {
  const role = fallback.role?.trim() ? fallback.role.trim() : null;
  if (row.actor_name?.trim()) {
    return { name: row.actor_name.trim(), username: row.actor_username?.trim() || null, role };
  }
  return { name: fallback.name, username: null, role };
}

/** True when both dates are set and From is after To (typed input can invert despite min/max). */
export function auditDateRangeInvalid(dateFrom: string, dateTo: string): boolean {
  return !!dateFrom && !!dateTo && dateFrom > dateTo;
}

/** Failed/denied auth & security actions read as a red pill, not the
 *  neutral lime tag — e.g. AUTH_LOGIN_FAILED -> "Auth login failed". */
export function auditActionTone(action: string): 'ng' | 'tag' {
  return /(^|_)(FAILED|FAILURE|FAIL|DENIED|REJECTED|LOCKED|INVALID|UNAUTHORIZED|FORBIDDEN|ERROR)($|_)/.test(action.toUpperCase())
    ? 'ng' : 'tag';
}

/** GET /audit-logs/verify-chain report (backend audit_verify.py). */
export interface AuditChainResult {
  ok: boolean;
  checked: number;
  head_hash: string | null;
  first_broken: {
    id: string; created_at: string | null; action: string;
    entity_type: string; reason: string;
  } | null;
  verified_at: string;
}

/** One-line verify-chain verdict; never claims more than was checked. */
export function auditChainSummary(r: AuditChainResult): string {
  if (r.ok) {
    const head = r.head_hash ? ` · head ${r.head_hash.slice(0, 12)}…` : '';
    return `Hash chain intact — ${r.checked} ${r.checked === 1 ? 'entry' : 'entries'} verified${head}.`;
  }
  const b = r.first_broken;
  const where = b ? ` First broken entry: ${auditActionLabel(b.action)} (${auditEntityLabel(b.entity_type)}), reason ${b.reason.replace(/_/g, ' ').toLowerCase()}.` : '';
  return `Hash chain BROKEN after ${r.checked} verified ${r.checked === 1 ? 'entry' : 'entries'}.${where} Escalate to Quality IT — do not edit audit rows.`;
}
