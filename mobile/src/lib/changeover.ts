/** Changeover Clearance (Phase 4) — API + pure helpers.
 * Anti-mix barcode guard (from-part / duplicate / unregistered /
 * revision-mismatch all rejected + audited server-side), 5 checks,
 * EMPTY_LINE + NEW_LABEL photos, four-eyes QE/QM clear. */
import { api, apiMultipart } from './api';
import { fetchAllPages } from './pagination';
import { resolvePhotoForUse } from './photoVault';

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

export interface ChangeoverRecord {
  id: string; clearance_number: string;
  machine_id: string; machine_code: string | null;
  from_part_number: string | null;
  from_revision_code: string | null;
  to_part_id: string; to_part_number: string | null;
  to_revision_code: string | null;
  status: ChangeoverStatus; is_open: boolean;
  checks: Record<CheckKey, boolean>; missing_checks: string[];
  scanned_new_barcode: string | null; barcode_match_ok: boolean;
  requested_by: string; fpa_requirement_id: string | null;
  block_reason: string | null; clear_blockers: string[];
  can_clear: boolean;
  photos: { id: string; photo_kind: PhotoKind }[];
  duplicate?: boolean;
}

/** Wizard step derived from server state (1 clear old, 2 barcode,
 * 3 setup checks + photos, 4 four-eyes sign). */
export function wizardStep(
  record: Pick<ChangeoverRecord, 'status' | 'barcode_match_ok'
    | 'missing_checks' | 'photos' | 'can_clear'>,
): 1 | 2 | 3 | 4 {
  if (record.status === 'CLEARED' || record.can_clear) return 4;
  if (!record.barcode_match_ok) return 2;
  const kinds = record.photos.map((p) => p.photo_kind);
  if (record.missing_checks.length > 0
    || !kinds.includes('EMPTY_LINE')
    || !kinds.includes('NEW_LABEL')) return 3;
  return 4;
}

export function blockerLabel(blocker: string): string {
  if (blocker.startsWith('check:')) {
    return CHECK_LABELS[blocker.slice(6) as CheckKey] ?? blocker;
  }
  if (blocker === 'barcode_match_ok') return 'New-part barcode scan';
  if (blocker === 'photo:EMPTY_LINE') return 'Empty-line photo';
  if (blocker === 'photo:NEW_LABEL') return 'New-label photo';
  if (blocker === 'photos:min_2') return 'At least 2 proof photos';
  if (blocker === 'status:BLOCKED') return 'Blocked — resolve first';
  return blocker;
}

/** Page-walked (summary from page 1): open changeovers past row
 * 50 were silently hidden from the register. */
export const fetchChangeovers = async (): Promise<{
  data: ChangeoverRecord[]; total: number;
  summary: { open: number; blocked: number };
}> => {
  let summary = { open: 0, blocked: 0 };
  const data = await fetchAllPages<ChangeoverRecord>(
    async (page, pageSize) => {
      const res = await api<{
        data: ChangeoverRecord[]; total: number;
        summary: { open: number; blocked: number };
      }>(`/changeovers?page=${page}&page_size=${pageSize}`);
      if (page === 1 && res.summary) summary = res.summary;
      return res;
    });
  return { data, total: data.length, summary };
};

export const fetchChangeover = (id: string) =>
  api<ChangeoverRecord>(`/changeovers/${id}`);

export const createChangeover = (body: {
  client_event_id: string; machine_id: string;
  from_part_id?: string | null; from_part_rev_id?: string | null;
  to_part_id: string; to_part_rev_id: string;
}) => api<ChangeoverRecord>('/changeovers',
  { method: 'POST', body });

export const verifyBarcode = (id: string, barcode: string) =>
  api<ChangeoverRecord>(`/changeovers/${id}/verify-barcode`,
    { method: 'POST', body: { barcode } });

export const patchChecks = (
  id: string, checks: Partial<Record<CheckKey, boolean>>,
) => api<ChangeoverRecord>(`/changeovers/${id}/checks`,
  { method: 'PATCH', body: checks });

export const clearChangeover = (id: string) =>
  api<ChangeoverRecord>(`/changeovers/${id}/clear`,
    { method: 'POST', body: {} });

export const unblockChangeover = (id: string) =>
  api<ChangeoverRecord>(`/changeovers/${id}/unblock`,
    { method: 'POST', body: {} });

export const blockChangeover = (id: string, reason: string) =>
  api<ChangeoverRecord>(`/changeovers/${id}/block`,
    { method: 'POST', body: { reason } });

/** Upload a proof photo (multipart; backend magic-byte validates). */
export async function uploadChangeoverPhoto(
  id: string, kind: PhotoKind, photoUri: string,
): Promise<ChangeoverRecord> {
  const resolved = await resolvePhotoForUse(photoUri);
  try {
    return await apiMultipart<ChangeoverRecord>(
      `/changeovers/${id}/photos`, () => {
        const form = new FormData();
        form.append('photo_kind', kind);
        form.append('file', {
          uri: resolved.uri, name: `${kind.toLowerCase()}.jpg`,
          type: 'image/jpeg',
        } as any);
        return form;
      }, { errorMessage: 'Photo upload failed.' });
  } finally {
    await resolved.cleanup();
  }
}
