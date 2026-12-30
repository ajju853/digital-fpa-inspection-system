import { api, apiBlob, qs } from './api';

// SQM Phase 1 (backend /sqm): supplier master + ASL + GRN + lots.
// Internal-only V1 — no external supplier login. A new supplier is
// PROBATION + UNRATED with cached_score null ("No IQC data"); the
// score is computed by SQM-3 scorecards, never typed in. Backend
// RBAC is authoritative; helpers here are presentation mirrors.

export type SupplierStatus = 'PROBATION' | 'APPROVED' | 'CONDITIONAL'
  | 'BLOCKED' | 'INACTIVE';
export type QualityTier = 'A' | 'B' | 'C' | 'CRITICAL' | 'UNRATED';
export type MaterialCategory = 'RAW_MATERIAL' | 'BOUGHT_OUT'
  | 'SUB_ASSEMBLY' | 'PACKAGING';
export type InspectionMode = 'NORMAL' | 'TIGHTENED' | 'SKIP_LOT';
export type AslStatus = 'APPROVED' | 'PROBATION' | 'SUSPENDED';

export const SUPPLIER_STATUSES: SupplierStatus[] = [
  'PROBATION', 'APPROVED', 'CONDITIONAL', 'BLOCKED', 'INACTIVE',
];
export const MATERIAL_CATEGORIES: MaterialCategory[] = [
  'RAW_MATERIAL', 'BOUGHT_OUT', 'SUB_ASSEMBLY', 'PACKAGING',
];
export const INSPECTION_MODES: InspectionMode[] = [
  'NORMAL', 'TIGHTENED', 'SKIP_LOT',
];

export const STATUS_LABELS: Record<SupplierStatus, string> = {
  PROBATION: 'Probation', APPROVED: 'Approved',
  CONDITIONAL: 'Conditional', BLOCKED: 'Blocked',
  INACTIVE: 'Inactive',
};
export const CATEGORY_LABELS: Record<MaterialCategory, string> = {
  RAW_MATERIAL: 'Raw material', BOUGHT_OUT: 'Bought out',
  SUB_ASSEMBLY: 'Sub-assembly', PACKAGING: 'Packaging',
};
export const MODE_LABELS: Record<InspectionMode, string> = {
  NORMAL: 'Normal', TIGHTENED: 'Tightened (100%)',
  SKIP_LOT: 'Skip-lot',
};

/** ASL create options by authority (backend sqm_service mirrors
 * this): an APPROVED mapping and SKIP_LOT (reduced inspection)
 * are QM decisions (sqm:approve_vendor) only — QE mappings start
 * PROBATION with NORMAL/TIGHTENED. Never offer an option the
 * backend will 403. */
export function aslInspectionModes(
  qmApproveVendor: boolean,
): InspectionMode[] {
  return INSPECTION_MODES.filter(
    (m) => qmApproveVendor || m !== 'SKIP_LOT');
}
export function aslStatuses(
  qmApproveVendor: boolean,
): AslStatus[] {
  return qmApproveVendor ? ['PROBATION', 'APPROVED'] : ['PROBATION'];
}

/** Safety semantics: Approved green, Blocked red, Probation/
 * Conditional amber, Inactive neutral grey (never lime). */
export function statusPillClass(status: SupplierStatus): string {
  switch (status) {
    case 'APPROVED': return 'pill pill-ok';
    case 'BLOCKED': return 'pill pill-ng';
    case 'PROBATION': case 'CONDITIONAL': return 'pill pill-warn';
    default: return 'pill pill-muted';
  }
}

export function tierLabel(tier: QualityTier): string {
  if (tier === 'UNRATED') return 'Unrated';
  if (tier === 'CRITICAL') return 'Critical';
  return `Tier ${tier}`;
}

/** Tier safety semantics: A green, B neutral-ok, C amber,
 * CRITICAL red, UNRATED grey (never lime, never fake). */
export function tierPillClass(tier: QualityTier): string {
  switch (tier) {
    case 'A': return 'pill pill-ok';
    case 'B': return 'pill pill-muted';
    case 'C': return 'pill pill-warn';
    case 'CRITICAL': return 'pill pill-ng';
    default: return 'pill pill-muted';
  }
}

/** Null metric = honest No Data, never 0% or 100%. */
export function fmtMetric(v: number | null | undefined,
                          suffix = '%'): string {
  return v === null || v === undefined ? 'No Data' : `${v}${suffix}`;
}

export interface Supplier {
  id: string; supplier_code: string; legal_name: string;
  contact_person: string | null; email: string | null;
  phone: string | null; address: string | null;
  gst_or_tax_id: string | null;
  approval_status: SupplierStatus; quality_tier: QualityTier;
  cached_score: number | null; score_label: string;
  external_portal_enabled: boolean;
  approved_by: string | null; approved_at: string | null;
  status_remarks: string | null;
  materials_count: number | null; open_lots: number | null;
  last_grn_at: string | null;
  version: number; deleted_at: string | null;
  created_at: string; updated_at: string;
}

export interface SupplierMaterial {
  id: string; supplier_id: string;
  supplier_code: string | null; supplier_name: string | null;
  supplier_status: SupplierStatus | null;
  part_id: string; part_number: string | null;
  part_name: string | null;
  part_revision_id: string | null; revision_code: string | null;
  material_category: MaterialCategory;
  supplier_part_code: string | null;
  inspection_mode: InspectionMode;
  iqc_template_id: string | null; is_primary: boolean;
  approval_status: AslStatus; valid_until: string | null;
  expired: boolean; version: number;
}

export interface MaterialBatch {
  id: string; internal_lot_code: string;
  grn_id: string; grn_number: string | null;
  supplier_id: string; supplier_code: string | null;
  supplier_name: string | null;
  supplier_status?: SupplierStatus | null;
  part_id: string; part_number: string | null;
  part_name: string | null; revision_code: string | null;
  material_category: MaterialCategory;
  supplier_batch_no: string;
  qty_received: number; qty_available: number;
  qty_quarantined: number; qty_consumed: number;
  qty_returned: number; unit: string;
  mfg_date: string | null; expiry_date: string | null;
  storage_bin: string | null; iqc_status: string;
  inspection_mode: InspectionMode; expired: boolean;
  coa_present: boolean; received_by: string | null;
  version: number; created_at: string;
}

export interface SupplierDetail extends Supplier {
  materials: SupplierMaterial[];
  recent_lots: MaterialBatch[];
  scorecard: Scorecard | null; scorecard_label: string;
  open_scars: number;
}

export interface Grn {
  id: string; grn_number: string; client_event_id: string;
  supplier_id: string; supplier_code: string | null;
  supplier_name: string | null;
  received_by: string; received_at: string;
  invoice_no: string | null; po_no: string | null;
  status: string; remarks: string | null;
  waiver_reason: string | null; waiver_by: string | null;
  coa: { file_name: string; content_type: string;
         size_bytes: number; sha256: string } | null;
  batches?: MaterialBatch[]; batch_count?: number;
  duplicate?: boolean; version: number;
}

export interface Page<T> {
  data: T[]; total: number; page: number; page_size: number;
}

export const fetchSuppliers = (params: {
  status?: string; tier?: string; category?: string; search?: string;
} = {}) => api<Page<Supplier>>(`/sqm/suppliers${qs({ ...params, page_size: 200 })}`);

export const fetchSupplier = (id: string) =>
  api<SupplierDetail>(`/sqm/suppliers/${id}`);

export interface SupplierForm {
  legal_name: string; contact_person?: string; email?: string;
  phone?: string; address?: string; gst_or_tax_id?: string;
}

export const createSupplier = (body: SupplierForm) =>
  api<Supplier>('/sqm/suppliers', { method: 'POST', body });

export const updateSupplier = (id: string, version: number,
                               body: SupplierForm) =>
  api<Supplier>(`/sqm/suppliers/${id}`,
    { method: 'PATCH', body: { ...body, version } });

export const setSupplierStatus = (id: string, version: number,
                                  approval_status: SupplierStatus,
                                  remarks: string) =>
  api<Supplier>(`/sqm/suppliers/${id}/status`,
    { method: 'POST', body: { approval_status, remarks, version } });

export const deleteSupplier = (id: string) =>
  api<Supplier>(`/sqm/suppliers/${id}`, { method: 'DELETE' });

export interface MaterialForm {
  part_id: string; material_category: MaterialCategory;
  supplier_part_code?: string; inspection_mode: InspectionMode;
  is_primary: boolean; approval_status: AslStatus;
  valid_until?: string;
}

export const addMaterial = (supplierId: string, body: MaterialForm) =>
  api<SupplierMaterial>(`/sqm/suppliers/${supplierId}/materials`,
    { method: 'POST', body });

export const suspendMaterial = (supplierId: string,
                                materialId: string) =>
  api<SupplierMaterial>(
    `/sqm/suppliers/${supplierId}/materials/${materialId}`,
    { method: 'DELETE' });

export const fetchGrns = (supplierId?: string) =>
  api<Page<Grn>>(`/sqm/grn${qs({ supplier_id: supplierId, page_size: 100 })}`);

export interface GrnLineForm {
  part_id: string; material_category: MaterialCategory;
  supplier_batch_no: string; qty_received: number; unit?: string;
  storage_bin?: string; expiry_date?: string;
}

export const createGrn = (body: {
  client_event_id: string; supplier_id: string;
  invoice_no?: string; po_no?: string; remarks?: string;
  waiver_reason?: string; lines: GrnLineForm[];
}) => api<Grn>('/sqm/grn', { method: 'POST', body });

export const uploadCoa = (grnId: string, file: File) => {
  const formData = new FormData();
  formData.append('file', file);
  return api<Grn>(`/sqm/grn/${grnId}/coa`,
    { method: 'POST', formData });
};

export const downloadLotLabel = (batch: MaterialBatch) =>
  apiBlob(`/sqm/batches/${batch.id}/label-pdf`);

/** Parts for the ASL/GRN pickers (operational read). */
export interface PartOption {
  id: string; part_number: string; name: string;
}
export const fetchPartOptions = async (): Promise<PartOption[]> => {
  const res = await api<{ data?: PartOption[] } | PartOption[]>(
    '/parts?page_size=200');
  return Array.isArray(res) ? res : (res.data ?? []);
};

/* ---------------- SQM Phase 2: IQC ---------------- */

export type IqcVerdict = 'DRAFT' | 'ACCEPTED' | 'ON_HOLD' | 'REJECTED';
export type IqcResultVerdict = 'OK' | 'NG' | 'NA';
export type IqcPhotoKind = 'PACKAGING' | 'LABEL' | 'COA' | 'DEFECT'
  | 'SAMPLE';

export const IQC_PHOTO_KINDS: IqcPhotoKind[] = [
  'PACKAGING', 'LABEL', 'COA', 'DEFECT', 'SAMPLE',
];

/** Safety semantics: Accepted green, Rejected red, On hold amber,
 * Draft/Pending neutral (never lime). */
export function iqcPillClass(status: string): string {
  switch (status) {
    case 'ACCEPTED': case 'RELEASED': return 'pill pill-ok';
    case 'REJECTED': case 'EXPIRED': return 'pill pill-ng';
    case 'ON_HOLD': return 'pill pill-warn';
    default: return 'pill pill-muted';
  }
}

export interface DecisionReason {
  code: string; message: string; severity: string;
}
export interface IqcResult {
  id?: string; check_label: string; is_mandatory: boolean;
  spec_min: number | null; spec_max: number | null;
  unit: string | null; measured_value: number | null;
  verdict: IqcResultVerdict; remark: string | null;
  sort_order?: number;
}
export interface IqcPhoto {
  id: string; kind: IqcPhotoKind; file_name: string | null;
  content_type: string; size_bytes: number; sha256: string;
  uploaded_by: string; created_at: string;
}
export interface Iqc {
  id: string; iqc_number: string; batch_id: string;
  internal_lot_code: string | null;
  supplier_batch_no: string | null;
  grn_id: string | null; grn_number: string | null;
  coa_present: boolean;
  supplier_id: string; supplier_code: string | null;
  supplier_name: string | null;
  part_id: string | null; part_number: string | null;
  part_name: string | null;
  inspector_id: string; inspector_name: string | null;
  received_by: string | null;
  inspection_mode: InspectionMode;
  sample_qty: number; inspected_qty: number; rejected_qty: number;
  unit: string | null; verdict: IqcVerdict;
  decision_reasons: DecisionReason[];
  decided_by: string | null; decided_at: string | null;
  quarantine_id: string | null; scar_id: string | null;
  draft_scar_prompt: boolean; remarks: string | null;
  batch_iqc_status: string | null; version: number;
  created_at: string; updated_at: string;
  results?: IqcResult[]; photos?: IqcPhoto[];
  batch?: MaterialBatch | null; duplicate?: boolean;
}

export const fetchBatches = (params: {
  bucket?: string; iqc_status?: string; search?: string;
  supplier_id?: string; part_id?: string;
} = {}) => api<Page<MaterialBatch>>(
  `/sqm/batches${qs({ ...params, page_size: 200 })}`);

export const fetchIqcList = (params: {
  verdict?: string; search?: string;
} = {}) => api<Page<Iqc>>(
  `/sqm/iqc${qs({ ...params, page_size: 200 })}`);

export const fetchIqc = (id: string) => api<Iqc>(`/sqm/iqc/${id}`);

export const createIqc = (batchId: string, sampleQty?: number) =>
  api<Iqc>('/sqm/iqc', {
    method: 'POST',
    body: { batch_id: batchId, sample_qty: sampleQty },
  });

export const putIqcResults = (id: string, body: {
  results: IqcResult[]; sample_qty: number;
  inspected_qty: number; rejected_qty: number;
}) => api<Iqc>(`/sqm/iqc/${id}/results`, { method: 'PUT', body });

export const submitIqc = (id: string) =>
  api<Iqc>(`/sqm/iqc/${id}/submit`, { method: 'POST', body: {} });

export const uploadIqcPhoto = (id: string, kind: IqcPhotoKind,
                               file: File) => {
  const formData = new FormData();
  formData.append('kind', kind);
  formData.append('file', file);
  return api<IqcPhoto>(`/sqm/iqc/${id}/photos`,
    { method: 'POST', formData });
};

export const fetchIqcPhotoBlob = (iqcId: string, photoId: string) =>
  apiBlob(`/sqm/iqc/${iqcId}/photos/${photoId}`);

export const fetchGrnCoaBlob = (grnId: string) =>
  apiBlob(`/sqm/grn/${grnId}/coa`);

export const releaseBatch = (batchId: string, qty?: number) =>
  api<MaterialBatch>(`/sqm/batches/${batchId}/release`,
    { method: 'POST', body: { qty } });

/* ---------------- SQM Phase 3: scorecard / SCAR / reports ---------------- */

export interface Scorecard {
  supplier_id: string; supplier_code: string; supplier_name: string;
  approval_status: SupplierStatus;
  total_lots: number; decided_lots: number; accepted_lots: number;
  rejected_lots: number; rtv_lots: number; pending_lots: number;
  on_hold_lots: number; expired_lots: number;
  inspected_qty: number; rejected_qty: number;
  acceptance_rate: number | null; rejection_rate: number | null;
  defect_ppm: number | null; due_scars: number; on_time_scars: number;
  on_time_scar_pct: number | null; open_scars: number;
  overdue_scars: number; recent_rejected_lots: number;
  repeat_score: number | null; composite_score: number | null;
  tier: QualityTier; score_label: string; min_lots: number;
  config_version: number; config_is_demo: boolean;
  disclaimer: string; formula: string;
}

export interface ScorecardConfig {
  id: string; version_no: number; is_active: boolean;
  is_demo: boolean; sop_ref: string | null; disclaimer: string;
  acceptance_weight: number; scar_timeliness_weight: number;
  repeat_penalty_weight: number; tier_a_min: number;
  tier_b_min: number; tier_c_min: number; min_lots: number;
  critical_reject_count: number; effectiveness_clean_lots: number;
  scar_response_days: number; repeat_window_days: number;
  repeat_threshold: number; approved_by: string | null;
  approved_at: string | null; created_at: string;
}

export interface ScorecardSummary {
  data: Scorecard[]; total: number;
  tier_distribution: Record<string, number>;
  config: ScorecardConfig;
}

export const fetchScorecardSummary = () =>
  api<ScorecardSummary>('/sqm/suppliers/reports');
export const fetchScorecard = (supplierId: string) =>
  api<Scorecard>(`/sqm/suppliers/${supplierId}/scorecard`);
export const recomputeScorecard = (supplierId: string) =>
  api<Scorecard>(`/sqm/suppliers/${supplierId}/scorecard/recompute`,
    { method: 'POST', body: {} });
export const fetchScorecardConfig = () =>
  api<{ active: ScorecardConfig; data: ScorecardConfig[];
        total: number }>('/sqm/scorecard-config');
export const createScorecardConfig = (
  body: Partial<ScorecardConfig>) =>
  api<ScorecardConfig>('/sqm/scorecard-config',
    { method: 'POST', body });
export const downloadSupplierReport = (supplierId: string) =>
  apiBlob(`/sqm/suppliers/${supplierId}/report-pdf`);

export interface Scar {
  id: string; ncr_number: string; ncr_kind: string;
  scar_discipline: 'QUICK_CAPA' | 'FULL_8D' | null;
  supplier_id: string | null; supplier_code: string | null;
  supplier_name: string | null; material_batch_id: string | null;
  internal_lot_code: string | null; supplier_batch_no: string | null;
  part_number: string | null; severity: string; status: string;
  current_stage: string; problem_statement: string;
  defect_category: string | null;
  supplier_response_due_at: string | null;
  supplier_response_summary: string | null;
  supplier_response_received_at: string | null;
  supplier_response_overdue: boolean;
  effectiveness_status: string;
  effectiveness_clean_lots_required: number | null;
  effectiveness_clean_lots_count: number;
  effectiveness_started_at: string | null;
  reopened_count: number; owner_name: string | null;
  close_blockers?: string[]; can_close?: boolean;
  duplicate?: boolean; created_at: string;
}

export const fetchScars = (params: {
  status?: string; supplier_id?: string; overdue?: boolean;
} = {}) => api<Page<Scar>>(
  `/sqm/scars${qs({ ...params, page_size: 200 })}`);
export const fetchScar = (id: string) => api<Scar>(`/sqm/scars/${id}`);
export const issueScar = (iqcId: string) =>
  api<Scar>('/sqm/scars', {
    method: 'POST',
    body: { iqc_id: iqcId,
            client_event_id: `web-scar-${iqcId}` },
  });
export const logScarResponse = (id: string, summary: string) =>
  api<Scar>(`/sqm/scars/${id}/supplier-response`,
    { method: 'POST', body: { supplier_response_summary: summary } });
export const startScarMonitoring = (id: string) =>
  api<Scar>(`/sqm/scars/${id}/effectiveness/monitoring`,
    { method: 'POST', body: {} });
export const closeScar = (id: string, note?: string) =>
  api<Scar>(`/sqm/scars/${id}/close`,
    { method: 'POST', body: { closure_note: note } });
export const downloadScarPdf = (id: string) =>
  apiBlob(`/sqm/scars/${id}/pdf`);

export type SqmReportCode = 'S1' | 'S2' | 'S3' | 'S4';
export interface SqmReport {
  code: SqmReportCode; title: string; generated_at: string;
  config_version: number; config_is_demo: boolean;
  disclaimer: string; columns: string[];
  rows: Record<string, string | number | boolean | null>[];
  summary: Record<string, unknown>;
}
export const fetchSqmReport = (code: SqmReportCode) =>
  api<SqmReport>(`/sqm/reports/${code}`);
export const downloadSqmReport = (code: SqmReportCode,
                                  format: 'csv' | 'pdf') =>
  apiBlob(`/sqm/reports/${code}/export?format=${format}`);

export interface TraceabilityTree {
  supplier: { id: string; supplier_code: string | null;
              legal_name: string | null;
              approval_status: string | null };
  grn: Grn | null; batch: MaterialBatch; iqc: Iqc[];
  quarantine: { id: string; hold_tag_no: string; status: string;
                qty_remaining: number; qty_unit: string;
                reason: string }[];
  scars: Scar[];
  machines: { id: string; code: string; name: string;
              area: string | null }[];
  fpa_inspections: { id: string; inspection_number: string | null;
                     status: string; machine_code: string | null;
                     batch_lot: string | null;
                     submitted_at: string | null }[];
  impact: { machines_affected: number; fpa_inspections: number;
            open_holds: number; open_scars: number;
            qty_received: number; qty_quarantined: number;
            qty_available: number; qty_consumed: number;
            unit: string };
}
export interface Traceability {
  query: string; matches: number; total: number; limit: number;
  truncated: boolean; trees: TraceabilityTree[];
  impact: { lots: number; total_lots: number; truncated: boolean;
            machines_affected: number;
            fpa_inspections: number; open_holds: number;
            open_scars: number };
}
export const fetchTraceability = (batchNo: string) =>
  api<Traceability>(
    `/sqm/traceability?batch_no=${encodeURIComponent(batchNo)}`);

export interface IncomingDashboard {
  iqc_pending_count: number; iqc_rejected_today: number;
  iqc_on_hold_count: number; open_scars: number;
  overdue_scars: number; decided_lots: number;
  acceptance_rate: number | null;
}
export const fetchIncomingDashboard = () =>
  api<IncomingDashboard>('/sqm/dashboard-summary');
