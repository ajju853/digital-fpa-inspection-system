import { api, qs } from './api';

// NCR + 8D / CAPA (Phase 3, backend /ncr). Severity-based:
// MINOR = correction/containment + verification only;
// MAJOR/CRITICAL = full 8D + 5-Why + CAPA + effectiveness PASS.
// Backend RBAC/four-eyes/gates are authoritative; helpers here are
// pure presentation/validation mirrors for unit tests.

export type Severity = 'MINOR' | 'MAJOR' | 'CRITICAL';
export type NcrStatus = 'OPEN' | 'CLOSED' | 'CANCELLED';
export type ActionType = 'CONTAINMENT' | 'CORRECTION' | 'CORRECTIVE'
  | 'PREVENTIVE';
export type ActionStatus = 'OPEN' | 'IN_PROGRESS' | 'DONE' | 'VERIFIED';

export const STAGES = ['D1', 'D2', 'D3', 'D4', 'D5', 'D6', 'D7',
  'D8'] as const;
export const STAGE_LABELS: Record<string, string> = {
  D1: 'Team', D2: 'Problem', D3: 'Contain', D4: 'Root Cause',
  D5: 'Corrective', D6: 'Verify', D7: 'Prevent', D8: 'Close',
};
export const SEVERITIES: Severity[] = ['MINOR', 'MAJOR', 'CRITICAL'];

export interface FiveWhy {
  id: string; ncr_id: string; level: number; question: string;
  answer: string; evidence_note: string | null;
  is_root_cause: boolean;
}

export interface CapaAction {
  id: string; ncr_id: string; ncr_number: string | null;
  action_type: ActionType; description: string;
  owner_id: string; owner_name: string | null;
  due_date: string | null; status: ActionStatus; is_overdue: boolean;
  completion_note: string | null;
  evidence_photo_key: string | null;
  evidence_content_type: string | null;
  evidence_sha256: string | null; evidence_size_bytes: number | null;
  completed_by: string | null; completed_at: string | null;
  verified_by: string | null; verified_by_name: string | null;
  verified_at: string | null; verification_note: string | null;
  version: number; created_at: string; updated_at: string;
  duplicate?: boolean;
}

export interface NcrRecord {
  id: string; ncr_number: string; source_type: string;
  inspection_id: string | null; inspection_number: string | null;
  quarantine_id: string | null; hold_tag_no: string | null;
  alert_id: string | null;
  machine_id: string; machine_code: string | null;
  machine_name: string | null; area_id: string;
  area_code: string | null; part_id: string;
  part_number: string | null; part_revision_id: string | null;
  revision_code: string | null;
  severity: Severity; requires_full_8d: boolean;
  status: NcrStatus; is_open: boolean;
  current_stage: string; stage_label: string | null;
  problem_statement: string; containment_summary: string | null;
  preventive_summary: string | null; team_user_ids: string[];
  owner_id: string; owner_name: string | null;
  created_by: string; creator_name: string | null;
  due_date: string | null; is_overdue: boolean;
  effectiveness_status: 'NOT_CHECKED' | 'PASS' | 'FAIL';
  effectiveness_note: string | null;
  effectiveness_checked_by: string | null;
  effectiveness_checked_by_name: string | null;
  effectiveness_checked_at: string | null;
  effectiveness_due_date: string | null;
  closed_by: string | null; closed_by_name: string | null;
  closed_at: string | null; closure_note: string | null;
  version: number; created_at: string; updated_at: string;
  five_whys?: FiveWhy[]; actions?: CapaAction[];
  close_blockers?: string[]; can_close?: boolean;
  duplicate?: boolean;
}

export interface NcrList {
  data: NcrRecord[]; total: number; page: number; page_size: number;
  summary: { open_ncrs: number; open_major_critical: number;
    open_minor: number; overdue_capas: number;
    avg_closure_days: number | null; repeat_root_causes: number };
}

export function severityLabel(s?: string | null): string {
  switch ((s || '').toUpperCase()) {
    case 'MINOR': return 'Minor';
    case 'MAJOR': return 'Major';
    case 'CRITICAL': return 'Critical';
    default: return s || 'Unknown';
  }
}

/** Safety semantics: Critical red, Major amber, Minor neutral —
 * never lime for a nonconformance. */
export function severityPillClass(s?: string | null): string {
  switch ((s || '').toUpperCase()) {
    case 'CRITICAL': return 'pill-ng';
    case 'MAJOR': return 'pill-warn';
    default: return 'pill-muted';
  }
}

export function disciplineNote(severity: Severity): string {
  return severity === 'MINOR'
    ? 'Minor: correction/containment + verification only — no full 8D'
    : `${severityLabel(severity)}: full 8D + 5-Why + CAPA + `
      + 'effectiveness PASS required to close';
}

export function nextStage(record: Pick<NcrRecord, 'current_stage'>):
  string | null {
  const idx = STAGES.indexOf(
    record.current_stage as typeof STAGES[number]);
  return idx >= 0 && idx < STAGES.length - 1 ? STAGES[idx + 1] : null;
}

/** Four-eyes mirror: action owner never sees Verify on own action. */
export function canVerifyAction(
  userId: string | null | undefined,
  action: Pick<CapaAction, 'owner_id' | 'status'>,
  hasVerifyPermission: boolean,
): boolean {
  return !!userId && hasVerifyPermission && action.status === 'DONE'
    && action.owner_id !== userId;
}

export function validateCreateNcr(input: {
  machine_id?: string; part_id?: string; severity?: string;
  problem_statement?: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!input.machine_id) errors.machine_id = 'Select a machine';
  if (!input.part_id) errors.part_id = 'Select a part';
  if (!SEVERITIES.includes(input.severity as Severity)) {
    errors.severity = 'Select Minor, Major or Critical';
  }
  if (!(input.problem_statement ?? '').trim()) {
    errors.problem_statement = 'Problem statement is required';
  }
  return errors;
}

/** Spreadsheet formula-injection guard, same rule as the backend
 * (app.reports._safe / bulk_import._safe_cell): strip C0/DEL
 * controls, prefix a leading = + - @ | % (after whitespace) or a
 * leading tab/CR with a single quote. */
export function csvCell(value: unknown): string {
  let text = value === null || value === undefined ? '' : String(value);
  text = [...text].filter((ch) => {
    const code = ch.codePointAt(0) ?? 0;
    return ch === '\t' || ch === '\r' || ch === '\n'
      || (code >= 32 && code !== 127);
  }).join('');
  if (text.startsWith('\t') || text.startsWith('\r')
      || /^[ \t\r\n]*[=+\-@|%]/.test(text)) {
    text = `'${text}`;
  }
  return /[",\r\n]/.test(text)
    ? `"${text.replace(/"/g, '""')}"` : text;
}

export function ncrCsv(rows: NcrRecord[]): string {
  const header = ['NCR', 'Severity', 'Status', 'Stage', 'Machine',
    'Part', 'Revision', 'Problem', 'Owner', 'Due date',
    'Effectiveness', 'Hold tag', 'Inspection', 'Created', 'Closed'];
  const lines = rows.map((r) => [
    r.ncr_number, r.severity, r.status, r.current_stage,
    r.machine_code ?? '', r.part_number ?? '', r.revision_code ?? '',
    r.problem_statement, r.owner_name ?? '', r.due_date ?? '',
    r.effectiveness_status, r.hold_tag_no ?? '',
    r.inspection_number ?? '', r.created_at, r.closed_at ?? '',
  ].map(csvCell).join(','));
  return [header.map(csvCell).join(','), ...lines].join('\r\n');
}

export const fetchNcrs = (params: {
  status?: string; severity?: string; q?: string; overdue?: boolean;
  page?: number; page_size?: number;
} = {}) => api<NcrList>(`/ncr${qs({
  status: params.status, severity: params.severity, q: params.q,
  overdue: params.overdue || undefined,
  page: params.page ?? 1, page_size: params.page_size ?? 100,
})}`);

export const fetchNcr = (id: string) => api<NcrRecord>(`/ncr/${id}`);

export const createNcr = (input: Record<string, unknown>) =>
  api<NcrRecord>('/ncr', { method: 'POST', body: input });

export const advanceStage = (id: string, stage: string,
  extra: Record<string, unknown> = {}) =>
  api<NcrRecord>(`/ncr/${id}/stage`, {
    method: 'PATCH', body: { stage, ...extra } });

export const escalateSeverity = (id: string, severity: Severity,
  reason?: string) =>
  api<NcrRecord>(`/ncr/${id}/severity`, {
    method: 'PATCH',
    body: { severity, reason: reason?.trim() || null } });

export const putFiveWhys = (id: string, fiveWhys: {
  level: number; question?: string; answer: string;
  evidence_note?: string | null; is_root_cause?: boolean;
}[]) => api<NcrRecord>(`/ncr/${id}/five-whys`, {
  method: 'PUT', body: { five_whys: fiveWhys } });

export const addAction = (id: string, input: {
  action_type: ActionType; description: string;
  owner_id?: string | null; due_date?: string | null;
}) => api<CapaAction>(`/ncr/${id}/actions`,
  { method: 'POST', body: input });

/** Backend proof rule (ncr_service.complete_action): a CORRECTIVE
 * action can only be marked DONE with BOTH a completion note and a
 * photo proof (JPEG/PNG/WebP, max 10 MB) — a bare "done" 422s.
 * Existing note/evidence already on the action also satisfy it.
 * Returns the blocking message, or null when completion may send. */
export function completionProofError(
  action: Pick<CapaAction, 'action_type' | 'completion_note'
    | 'evidence_photo_key'>,
  note: string,
  photo: File | null,
): string | null {
  if (photo) {
    if (!['image/jpeg', 'image/png', 'image/webp']
      .includes(photo.type)) {
      return 'Photo proof must be JPEG, PNG or WebP';
    }
    if (photo.size > 10 * 1024 * 1024) {
      return 'Photo proof is too large (max 10 MB)';
    }
    if (photo.size === 0) return 'Photo proof file is empty';
  }
  if (action.action_type !== 'CORRECTIVE') return null;
  if (!note.trim() && !(action.completion_note ?? '').trim()) {
    return 'Corrective action requires a completion note';
  }
  if (!photo && !action.evidence_photo_key) {
    return 'Corrective action requires a photo proof';
  }
  return null;
}

/** Complete an action. With a photo this MUST go multipart
 * (`file` + `completion_note` form fields) — the backend rejects
 * photo proof sent as JSON / a client-supplied key. Without a
 * photo (non-CORRECTIVE only) plain JSON is accepted. */
export const completeAction = (actionId: string, note?: string,
  photo?: File | null) => {
  if (photo) {
    const formData = new FormData();
    formData.append('file', photo);
    formData.append('completion_note', note?.trim() ?? '');
    return api<CapaAction>(`/ncr/actions/${actionId}/complete`,
      { method: 'POST', formData });
  }
  return api<CapaAction>(`/ncr/actions/${actionId}/complete`, {
    method: 'POST',
    body: { completion_note: note?.trim() || null } });
};

export const verifyAction = (actionId: string,
  outcome: 'VERIFIED' | 'REJECTED', note?: string) =>
  api<CapaAction>(`/ncr/actions/${actionId}/verify`, {
    method: 'POST',
    body: { outcome, verification_note: note?.trim() || null } });

export const recordEffectiveness = (id: string,
  result: 'PASS' | 'FAIL', note: string) =>
  api<NcrRecord>(`/ncr/${id}/effectiveness`, {
    method: 'POST', body: { result, note: note.trim() } });

export const closeNcr = (id: string, note?: string) =>
  api<NcrRecord>(`/ncr/${id}/close`, {
    method: 'POST', body: { closure_note: note?.trim() || null } });

export interface Assignee {
  id: string; full_name: string; username: string; roles: string[];
}
export const fetchAssignees = () =>
  api<{ data: Assignee[]; total: number }>('/ncr/assignees');

/** Root = last non-empty why; gaps compacted; min 3 enforced by caller. */
export function fiveWhyPayload(whys:string[]){
  const filled=whys.map((w)=>w.trim()).filter(Boolean);
  return filled.map((answer,i)=>({level:i+1,answer,
    is_root_cause:i===filled.length-1}));
}
export const fiveWhyError=(whys:string[]):string|null=>
  whys.filter((w)=>w.trim()).length<3
    ? '5-Why needs at least 3 answers (root cause = last one).' : null;
