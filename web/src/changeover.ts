import { api, qs } from './api';

// Changeover Clearance (Phase 4, backend /changeovers). Anti-mix
// barcode guard + 5 mandatory checks + EMPTY_LINE/NEW_LABEL proof
// photos + four-eyes clear; clearing raises an FpaRequirement.
// Backend RBAC/gates are authoritative; helpers mirror for tests.

export type ChangeoverStatus = 'DRAFT' | 'LINE_CLEARED'
  | 'SETUP_VERIFIED' | 'CLEARED' | 'BLOCKED' | 'CANCELLED';
export type PhotoKind = 'EMPTY_LINE' | 'NEW_LABEL' | 'TOOL_SETUP';

export const MANDATORY_CHECKS = [
  'old_stock_removed', 'bins_labels_purged', 'mould_tool_verified',
  'material_verified', 'poka_yoke_checked',
] as const;
export type CheckKey = typeof MANDATORY_CHECKS[number];

export const CHECK_LABELS: Record<CheckKey, string> = {
  old_stock_removed: 'Old stock removed from line',
  bins_labels_purged: 'Old bins & labels purged',
  mould_tool_verified: 'Mould / tool verified for new part',
  material_verified: 'Material verified for new part',
  poka_yoke_checked: 'Poka-yoke checked',
};

export interface ChangeoverPhoto {
  id: string; photo_kind: PhotoKind; object_key: string;
  content_type: string; size_bytes: number; sha256: string | null;
  uploaded_by: string | null; created_at: string;
}

export interface ChangeoverRecord {
  id: string; clearance_number: string;
  machine_id: string; machine_code: string | null;
  machine_name: string | null; area_id: string;
  area_code: string | null;
  from_part_id: string | null; from_part_number: string | null;
  from_revision_code: string | null;
  to_part_id: string; to_part_number: string | null;
  to_part_rev_id: string; to_revision_code: string | null;
  change_event_id: string | null; fpa_requirement_id: string | null;
  linked_fpa_id: string | null;
  status: ChangeoverStatus; is_open: boolean;
  checks: Record<CheckKey, boolean>;
  missing_checks: string[]; checks_remarks: string | null;
  scanned_new_barcode: string | null; barcode_match_ok: boolean;
  requested_by: string; verified_by: string | null;
  verified_at: string | null; block_reason: string | null;
  clear_blockers: string[]; can_clear: boolean;
  photos: ChangeoverPhoto[]; version: number;
  created_at: string; updated_at: string; duplicate?: boolean;
}

export interface ChangeoverList {
  data: ChangeoverRecord[]; total: number; page: number;
  page_size: number; summary: { open: number; blocked: number };
}

export function statusPillClass(status: ChangeoverStatus): string {
  switch (status) {
    case 'CLEARED': return 'pill pill-ok';
    case 'BLOCKED': return 'pill pill-ng';
    case 'SETUP_VERIFIED': case 'LINE_CLEARED': return 'pill pill-warn';
    case 'DRAFT': return 'pill pill-info';
    default: return 'pill pill-muted';
  }
}

export function blockerLabel(blocker: string): string {
  if (blocker.startsWith('check:')) {
    const key = blocker.slice(6) as CheckKey;
    return CHECK_LABELS[key] ?? blocker;
  }
  if (blocker === 'barcode_match_ok') return 'New-part barcode scan';
  if (blocker === 'photo:EMPTY_LINE') return 'Empty-line photo';
  if (blocker === 'photo:NEW_LABEL') return 'New-label photo';
  if (blocker === 'photos:min_2') return 'At least 2 proof photos';
  if (blocker === 'status:BLOCKED') return 'Blocked — resolve first';
  return blocker;
}

export function fetchChangeovers(params: {
  status?: string; machine_id?: string;
} = {}): Promise<ChangeoverList> {
  return api<ChangeoverList>(`/changeovers${qs(params)}`);
}

export function createChangeover(body: {
  client_event_id: string; machine_id: string;
  from_part_id?: string | null; from_part_rev_id?: string | null;
  to_part_id: string; to_part_rev_id: string;
}): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>('/changeovers',
    { method: 'POST', body });
}

export function verifyBarcode(
  id: string, barcode: string,
): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>(`/changeovers/${id}/verify-barcode`,
    { method: 'POST', body: { barcode } });
}

export function patchChecks(
  id: string, checks: Partial<Record<CheckKey, boolean>>,
): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>(`/changeovers/${id}/checks`,
    { method: 'PATCH', body: checks });
}

export function uploadChangeoverPhoto(
  id: string, kind: PhotoKind, file: File,
): Promise<ChangeoverRecord> {
  const form = new FormData();
  form.append('photo_kind', kind);
  form.append('file', file);
  return api<ChangeoverRecord>(`/changeovers/${id}/photos`,
    { method: 'POST', formData: form });
}

export function clearChangeover(
  id: string, remarks?: string,
): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>(`/changeovers/${id}/clear`,
    { method: 'POST', body: { remarks: remarks ?? null } });
}

export function blockChangeover(
  id: string, reason: string,
): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>(`/changeovers/${id}/block`,
    { method: 'POST', body: { reason } });
}

export function unblockChangeover(
  id: string,
): Promise<ChangeoverRecord> {
  return api<ChangeoverRecord>(`/changeovers/${id}/unblock`,
    { method: 'POST', body: {} });
}
