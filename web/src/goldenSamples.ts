import type { PartRevision, User } from './types';
import { canManageGoldenSamples as canManageGolden } from './permissions';
import { formatRevisionLabel } from './displayLabels';

/**
 * Golden Sample (master reference photo) management.
 * Visual aid only — the reference carries no acceptance limits and no
 * automated comparison result. Backend RBAC is the source of truth:
 * create/edit/approve/supersede are Quality Manager only (matrix);
 * Inspector/QE/Administrator view only, and inspectors only ever receive
 * the approved + effective reference.
 */
export interface GoldenSample {
  id: string;
  part_id: string;
  part_number: string | null;
  part_revision_id: string;
  part_revision_code: string | null;
  view_label: string;
  revision_number: number;
  reference_description: string | null;
  status: 'DRAFT' | 'APPROVED' | 'SUPERSEDED';
  is_effective: boolean;
  effective_date: string | null;
  content_type: string;
  size_bytes: number;
  sha256: string | null;
  content_url: string;
  created_by: string;
  created_by_name: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  superseded_by_id: string | null;
  superseded_at: string | null;
  supersede_reason: string | null;
  created_at: string;
  visual_aid_only: boolean;
}

export function canManageGoldenSamples(user: User | null): boolean {
  return canManageGolden(user);
}

export function goldenStatusLabel(s: Pick<GoldenSample, 'status' | 'is_effective'>): string {
  if (s.status === 'APPROVED') return s.is_effective ? 'Approved · effective' : 'Approved';
  if (s.status === 'SUPERSEDED') return 'Superseded';
  return 'Draft';
}

export function goldenStatusPill(s: Pick<GoldenSample, 'status' | 'is_effective'>): string {
  if (s.status === 'APPROVED' && s.is_effective) return 'pill pill-ok';
  if (s.status === 'APPROVED') return 'pill pill-info';
  if (s.status === 'SUPERSEDED') return 'pill pill-muted';
  return 'pill pill-warn';
}

/** Revision history grouped by part revision + view, newest revision first. */
export function groupGoldenHistory(samples: GoldenSample[]): { key: string; label: string; rows: GoldenSample[] }[] {
  const groups = new Map<string, GoldenSample[]>();
  for (const s of samples) {
    const key = `${s.part_revision_id}|${s.view_label}`;
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  return [...groups.entries()]
    .map(([key, rows]) => ({
      key,
      label: `Part ${formatRevisionLabel(rows[0].part_revision_code)} · ${rows[0].view_label}`,
      rows: [...rows].sort((a, b) => b.revision_number - a.revision_number),
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** Backend approval compares effective_date with its (UTC) today. */
export function utcToday(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

/**
 * Revision to pre-select for an upload: the part's CURRENT revision.
 * The API returns revisions unordered, so revisions[0] can be an old rev.
 */
export function defaultRevisionId(revisions: PartRevision[]): string {
  return (revisions.find((r) => r.is_current) ?? revisions[0])?.id ?? '';
}

/** Selected revision if it still belongs to this part, else the default.
 *  Guards a stale id left over after switching parts in the picker. */
export function resolveRevisionId(revisions: PartRevision[], selected: string): string {
  return revisions.some((r) => r.id === selected) ? selected : defaultRevisionId(revisions);
}

/**
 * Approval supersedes the previous revision atomically, so the backend
 * rejects approving a future-dated draft (422) — surface that up front
 * instead of letting the approver hit the error after confirming.
 */
export function approveBlockReason(
  s: Pick<GoldenSample, 'status' | 'effective_date'> & { created_by?: string },
  today: string = utcToday(),
  currentUserId?: string,
): string | null {
  if (s.status !== 'DRAFT') return 'Only a draft can be approved.';
  // Four-eyes (backend 403): the uploader can never approve their own
  // master reference — say so before the confirm dialog, not after.
  if (currentUserId && s.created_by && s.created_by === currentUserId)
    return 'Four-eyes rule: you uploaded this draft, so a different '
      + 'Quality Manager must approve it.';
  if (s.effective_date && s.effective_date > today)
    return `Effective ${s.effective_date} is in the future — approve on that date `
      + 'so superseding the previous revision stays atomic, or edit the draft date.';
  return null;
}

export const GOLDEN_MAX_BYTES = 10 * 1024 * 1024;
const GOLDEN_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

/** Mirror of the backend master-photo rules (type/size/empty). */
export function validateGoldenFile(f: { type: string; size: number }): string | null {
  if (!GOLDEN_TYPES.includes(f.type)) return 'Only JPEG/PNG/WebP images allowed.';
  if (f.size === 0) return 'Photo file is empty.';
  if (f.size > GOLDEN_MAX_BYTES) return 'Photo too large (max 10 MB).';
  return null;
}
