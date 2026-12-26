import type { User } from './types';
import { hasRole } from './permissions';

/**
 * Golden Sample (master reference photo) management.
 * Visual aid only — the reference carries no acceptance limits and no
 * automated comparison result. Backend RBAC is the source of truth:
 * create/edit/approve/supersede are Quality Engineer / Quality Manager
 * only; inspectors only ever receive the approved + effective reference.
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
  return hasRole(user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER');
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
      label: `Part rev ${rows[0].part_revision_code ?? '—'} · ${rows[0].view_label}`,
      rows: [...rows].sort((a, b) => b.revision_number - a.revision_number),
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}
