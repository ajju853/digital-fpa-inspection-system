import { api, apiBlob, qs } from './api';

// Module 4 — Customer Complaints & Debit Notes (backend
// /complaints + /debit-notes). Backend RBAC/four-eyes/server
// totals are authoritative; helpers here are presentation mirrors.

export type ComplaintSeverity = 'LOW' | 'MED' | 'HIGH' | 'CRITICAL';
export type ComplaintStatus = 'OPEN' | 'CONTAINED' | 'CAPA' | 'CLOSED';
export type DebitStatus = 'DRAFT' | 'REVIEW' | 'APPROVED' | 'REJECTED';
export type ChargeType = 'SORTING' | 'FREIGHT' | 'REPLACEMENT'
  | 'REWORK' | 'PENALTY';

export const SEVERITIES: ComplaintSeverity[] =
  ['LOW', 'MED', 'HIGH', 'CRITICAL'];
export const CHARGE_TYPES: ChargeType[] =
  ['SORTING', 'FREIGHT', 'REPLACEMENT', 'REWORK', 'PENALTY'];
export const SLA_STAGES = ['D3', 'D4', 'D6', 'D8'] as const;
export const SLA_LABELS: Record<string, string> = {
  D3: 'Contain', D4: 'Root Cause', D6: 'CAPA Verify',
  D8: 'Close & Learn',
};

export interface SlaInfo {
  due_at: string; due_at_ist: string; seconds_left: number;
  overdue: boolean; pct_elapsed: number;
}

export interface DebitLine {
  id: string; debit_note_id: string; charge_type: ChargeType;
  description: string; qty: number; rate_inr: number;
  amount_inr: number; amount_formatted: string;
}

export interface DebitNote {
  id: string; dn_number: string; complaint_id: string;
  complaint_no: string | null; customer_name: string | null;
  status: DebitStatus; currency: string; subtotal_inr: number;
  tax_note: string | null; total_inr: number;
  total_formatted: string; created_by: string;
  creator_name: string | null; approved_by: string | null;
  approver_name: string | null; approved_at: string | null;
  erp_ref_no: string | null; rejection_note: string | null;
  version: number; created_at: string; updated_at: string;
  lines: DebitLine[]; copq_emitted?: boolean; copq_reason?: string;
}

export interface Complaint {
  id: string; complaint_no: string; customer_name: string;
  part_id: string; part_number: string | null;
  part_name: string | null; affected_lot_code: string | null;
  reported_qty: number; severity: ComplaintSeverity;
  requires_full_8d: boolean; discipline: string;
  description: string; status: ComplaintStatus;
  sla: Record<string, SlaInfo>;
  d3_due_at: string; d4_due_at: string; d6_due_at: string;
  d8_due_at: string; ncr_id: string | null;
  ncr_number: string | null; ncr_status: string | null;
  ncr_stage: string | null; ncr_severity: string | null;
  effectiveness_status: string | null; created_by: string;
  creator_name: string | null; assigned_to: string | null;
  assignee_name: string | null; evidence_count: number;
  debit_notes: DebitNote[]; closed_at: string | null;
  closure_note: string | null; version: number;
  created_at: string; updated_at: string;
  close_blockers?: string[];
}

export interface ComplaintList {
  data: Complaint[]; total: number; page: number; page_size: number;
}

export interface DebitLineInput {
  charge_type: ChargeType; description: string;
  qty: number; rate_inr: number;
}

/** en-IN INR: 342800 -> ₹3,42,800.00. Null/undefined = No Data. */
export function formatInr(amount: number | null | undefined): string {
  if (amount === null || amount === undefined
      || !Number.isFinite(amount)) return 'No Data';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR',
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(amount);
}

/** Live SLA badge: overdue red, >=50% elapsed amber, else muted.
 * Lime is primary/active only — never a warning colour. */
export function slaBadge(stage: string, sla: SlaInfo | undefined,
                         status: string, nowMs = Date.now()):
    { label: string; pill: string } {
  if (!sla) return { label: `${stage} · No Data`, pill: 'pill-muted' };
  if (status === 'CLOSED') {
    return { label: `${stage} · Closed`, pill: 'pill-ok' };
  }
  const left = Math.round(
    (new Date(sla.due_at).getTime() - nowMs) / 1000);
  const fmt = (s: number) => {
    const a = Math.abs(s);
    if (a >= 86400) return `${Math.floor(a / 86400)}d ${Math.floor((a % 86400) / 3600)}h`;
    if (a >= 3600) return `${Math.floor(a / 3600)}h ${Math.floor((a % 3600) / 60)}m`;
    return `${Math.max(Math.floor(a / 60), 0)}m`;
  };
  if (left < 0) {
    return { label: `${stage} · ${fmt(left)} overdue`, pill: 'pill-ng' };
  }
  if (sla.pct_elapsed >= 50) {
    return { label: `${stage} · ${fmt(left)} left`, pill: 'pill-warn' };
  }
  return { label: `${stage} · ${fmt(left)} left`, pill: 'pill-muted' };
}

export function severityPill(severity: string): string {
  switch (severity) {
    case 'CRITICAL': return 'pill-ng';
    case 'HIGH': return 'pill-warn';
    case 'MED': return 'pill-info';
    default: return 'pill-muted';
  }
}

/** Preview only — the server recomputes and is the truth. */
export function previewTotal(lines: DebitLineInput[]): number {
  return Math.round(lines.reduce(
    (sum, ln) => sum + (Number(ln.qty) || 0)
      * (Number(ln.rate_inr) || 0), 0) * 100) / 100;
}

export function validateDebitLines(lines: DebitLineInput[]):
    string | null {
  if (!lines.length) return 'At least one charge line is required.';
  for (const ln of lines) {
    if (!CHARGE_TYPES.includes(ln.charge_type)) {
      return `Unknown charge type ${ln.charge_type}.`;
    }
    if (!ln.description.trim()) return 'Every line needs a description.';
    if (!(Number(ln.qty) > 0)) return 'Qty must be greater than 0.';
    if (!(Number(ln.rate_inr) >= 0)) return 'Rate cannot be negative.';
  }
  return null;
}

/** UI mirror of the server four-eyes rule (QM + not creator +
 * DRAFT/REVIEW). Backend re-checks; hiding is UX only. */
export function canApproveDebitNote(
  userId: string | null | undefined, hasApprovePerm: boolean,
  note: Pick<DebitNote, 'created_by' | 'status'>): boolean {
  return !!userId && hasApprovePerm && userId !== note.created_by
    && (note.status === 'DRAFT' || note.status === 'REVIEW');
}

export const fetchComplaints = (params: {
  status?: string; severity?: string; q?: string;
  overdue?: boolean;
} = {}) => api<ComplaintList>(`/complaints${qs({
  status: params.status, severity: params.severity, q: params.q,
  overdue: params.overdue || undefined, page_size: 100,
})}`);

export const fetchComplaint = (id: string) =>
  api<Complaint>(`/complaints/${id}`);

export const createComplaint = (body: Record<string, unknown>) =>
  api<Complaint>('/complaints', { method: 'POST', body });

export const setComplaintStatus = (id: string, status: string) =>
  api<Complaint>(`/complaints/${id}/status`,
    { method: 'PATCH', body: { status } });

export const closeComplaint = (id: string, closureNote: string) =>
  api<Complaint>(`/complaints/${id}/close`,
    { method: 'POST', body: { closure_note: closureNote || null } });

export const createDebitNote = (complaintId: string,
                                taxNote: string,
                                lines: DebitLineInput[]) =>
  api<DebitNote>('/debit-notes', {
    method: 'POST',
    body: { complaint_id: complaintId,
            tax_note: taxNote || null, lines },
  });

export const approveDebitNote = (id: string) =>
  api<DebitNote>(`/debit-notes/${id}/approve`, { method: 'POST' });

export const rejectDebitNote = (id: string, note: string) =>
  api<DebitNote>(`/debit-notes/${id}/reject`,
    { method: 'POST', body: { note: note || null } });

export const submitDebitNote = (id: string) =>
  api<DebitNote>(`/debit-notes/${id}/submit`, { method: 'POST' });

export const setErpRef = (id: string, erpRefNo: string) =>
  api<DebitNote>(`/debit-notes/${id}/erp-ref`,
    { method: 'PATCH', body: { erp_ref_no: erpRefNo } });

export const fetchDebitPdf = (id: string) =>
  apiBlob(`/debit-notes/${id}/pdf`);
