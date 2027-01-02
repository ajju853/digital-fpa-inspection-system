export interface User {
  id: string; username: string; full_name: string; email: string | null;
  employee_id: string | null; is_active: boolean; must_change_password: boolean;
  roles: string[]; permissions: string[];
}
export interface TokenResponse { access_token: string; refresh_token: string; token_type: string; expires_in: number; user: User; }
export interface Area { id: string; code: string; name: string; is_active: boolean; sort_order: number; machine_count: number; }
export interface Machine { id: string; code: string; name: string; description: string | null; is_active: boolean; version: number; area: Area | null; qr_payload: string | null; }
export interface PartRevision { id: string; revision_code: string; is_current: boolean; }
export interface Part { id: string; part_number: string; name: string; description: string | null; is_active: boolean; version: number; revisions: PartRevision[]; }
export interface CheckpointVersion {
  id: string; checkpoint_id: string; code: string; label: string; instruction: string | null;
  acceptance_criteria: string | null; result_type: string; is_required: boolean; is_enabled: boolean;
  sort_order: number; numeric_min: number | null; numeric_max: number | null; unit: string | null;
  select_options: unknown[] | null; ng_values: unknown[] | null; photo_required: boolean; config: Record<string, unknown>;
}
export interface TemplateVersion { id: string; template_id: string; version_number: number; status: string; rule_set: Record<string, unknown>; rule_set_version: number; change_note: string | null; checkpoints: CheckpointVersion[]; }
export interface Template { id: string; code: string; name: string; description: string | null; area_id: string | null; part_id: string | null; is_active: boolean; published_version: TemplateVersion | null; }
export interface Grade { id: string; code: string; label: string; description: string | null; sort_order: number; is_active: boolean; reference_photos: { id: string; download_url: string; caption: string | null; content_type: string }[]; }
export interface InspectionCheckpoint { id: string; checkpoint_id: string; code: string; label: string | null; result_type: string | null; is_required: boolean | null; is_enabled: boolean | null; sort_order: number | null; photo_required: boolean | null; result_value: string | null; numeric_value: number | null; verdict: string | null; remark: string | null; snapshot: Record<string, unknown>; }
export interface InspectionBarcode { id: string; barcode_type: string; value: string; normalized_value: string | null; scan_source: string; manual_reason: string | null; validation_status: string; scanned_at: string | null; }
export interface InspectionPhoto { id: string; checkpoint_id: string | null; photo_type: string; content_type: string; size_bytes: number; sha256: string | null; upload_status: string; caption: string | null; }
export interface Review { id: string; reviewer_id: string; action: string; from_status: string; to_status: string; reason_code: string | null; comment: string | null; created_at: string; }
export interface Inspection {
  id: string; inspection_number: string | null; status: string; inspection_kind?: string; version: number; revision_number: number;
  machine_id: string; area_id: string; part_revision_id: string; template_version_id: string; inspector_id: string;
  surface_grade_id: string | null; grade_note: string | null; batch_lot: string | null;
  status_reasons: unknown[]; submitted_at: string | null; created_at: string; updated_at: string;
  machine: { id: string; code: string; name: string } | null;
  part: { id: string; part_number: string; name: string; revision_code: string; part_revision_id: string } | null;
  inspector: { id: string; full_name: string; username: string } | null;
  checkpoints: InspectionCheckpoint[]; barcodes: InspectionBarcode[]; photos: InspectionPhoto[]; reviews: Review[];
}
export interface Page<T> { data: T[]; total: number; page: number; page_size: number; }
export interface CursorPage<T> { data: T[]; next_cursor: string | null; has_more: boolean; }
export interface DashboardSummary {
  total: number; by_status: Record<string, number>; approval_rate: number | null;
  first_pass_rate?: number | null; first_pass_approved?: number; submitted_count?: number;
  ok_vs_ng: { OK: number; NG: number };
  by_area: { area_id: string; code: string; name: string; total: number; by_status: Record<string, number> }[];
  by_machine: { machine_code: string; total: number; by_status: Record<string, number> }[];
  by_inspector: { inspector: string; total: number; by_status: Record<string, number> }[];
  trend: { date: string; total: number; by_status: Record<string, number> }[];
  recent: { id: string; inspection_number: string | null; status: string; machine_code: string | null; part_number?: string | null; inspector: string | null; created_at: string }[];
}
export interface ParetoRow { checkpoint_code: string; ng_count: number; share: number; cumulative_share: number; }
export interface AgingRow { id: string; inspection_number: string | null; status: string; machine_code: string | null; part_number?: string | null; submitted_at: string | null; age_hours: number | null; }
export interface ReportCatalogItem { code: string; name: string; params: string[]; }
export interface ReportInspectorOption { id: string; full_name: string; username: string; inspection_count: number; }
export interface ReportExport { id: string; report_code: string; format: string; parameters: Record<string, unknown>; status: string; size_bytes: number | null; row_count: number | null; error_message: string | null; created_at: string; }
export interface Role { id: string; code: string; name: string; permissions: string[]; }
export interface AuditLog { id: string; actor_id: string | null; actor_role: string | null; actor_name?: string | null; actor_username?: string | null; action: string; entity_type: string; entity_id: string | null; before: unknown; after: unknown; created_at: string; }
export interface Setting { key: string; value: unknown; value_type: string; description: string | null; }
export interface NotificationItem { id: string; type: string; title: string; body: string; entity_type: string | null; entity_id: string | null; is_read: boolean; created_at: string; }
