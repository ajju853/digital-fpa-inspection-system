/**
 * Operator Skill Matrix / ILUO (Module 2) — web logic.
 * Backend is the enforcement point (WARN stamp / BLOCK 409, four-eyes
 * certify/override, QM-only policy); this module mirrors the level
 * ladder and cell semantics for display only. Missing certification
 * = level 0 / Unassigned (No Data) — never an invented level.
 */
export type SkillLevel = '0' | 'I' | 'L' | 'U' | 'O';

export const SKILL_LEVELS: SkillLevel[] = ['0', 'I', 'L', 'U', 'O'];

export const LEVEL_RANK: Record<SkillLevel, number> = {
  '0': 0, I: 1, L: 2, U: 3, O: 4,
};

export const LEVEL_LABEL: Record<SkillLevel, string> = {
  '0': 'Unassigned',
  I: 'I — trainee (supervised)',
  L: 'L — independent',
  U: 'U — can train others',
  O: 'O — expert / assessor',
};

export interface SkillPolicy {
  id: string;
  enforcement_mode: 'WARN' | 'BLOCK';
  min_independent_level: SkillLevel;
  expiry_warn_days: number;
  default_validity_months: number;
  is_demo: boolean;
  version_no: number;
  updated_at: string | null;
}

export interface SkillCell {
  user_id: string;
  machine_id: string;
  level: SkillLevel;
  level_label: string;
  effective_level: SkillLevel;
  has_record: boolean;
  status: 'ACTIVE' | 'REVOKED' | null;
  flags: string[];
  certification_id: string | null;
  certified_at: string | null;
  expires_at: string | null;
  has_evidence: boolean;
}

export interface SkillMatrix {
  policy: SkillPolicy;
  operators: { user_id: string; full_name: string; username: string; roles: string[] }[];
  machines: { machine_id: string; code: string; name: string }[];
  cells: SkillCell[];
  single_point_risk: {
    count: number;
    machines: { machine_id: string; code: string; name: string; qualified_uo_count: number }[];
  };
  generated_at: string;
  generated_at_ist: string;
  timezone: string;
}

/** Cell colour semantics (Obsidian/Daylight tokens): qualified
 * levels green family, trainee amber, unassigned neutral muted,
 * expired/revoked red. Lime is never a cell colour (primary/active
 * only). */
export function cellStyle(cell: SkillCell): { background: string; color: string; border: string } {
  if (cell.flags.includes('EXPIRED') || cell.flags.includes('REVOKED')) {
    return { background: 'var(--ng-bg)', color: 'var(--ng)', border: '1px solid var(--ng)' };
  }
  switch (cell.level) {
    case 'O': return { background: 'var(--ok)', color: '#fff', border: '1px solid var(--ok)' };
    case 'U': return { background: 'var(--ok-bg)', color: 'var(--ok)', border: '1px solid var(--ok)' };
    case 'L': return { background: 'var(--ok-bg)', color: 'var(--text)', border: '1px solid var(--border-strong)' };
    case 'I': return { background: 'var(--warn-bg)', color: 'var(--warn)', border: '1px solid var(--warn)' };
    default: return { background: 'var(--surface2)', color: 'var(--muted)', border: '1px solid var(--border)' };
  }
}

export function cellFlagLabel(cell: SkillCell): string | null {
  if (cell.flags.includes('EXPIRED')) return 'EXPIRED';
  if (cell.flags.includes('REVOKED')) return 'REVOKED';
  if (cell.flags.includes('EXPIRING_SOON')) return 'EXPIRING SOON';
  if (!cell.has_record) return 'No Data';
  return null;
}

/** Evidence is PDF-only; the backend re-validates magic bytes +
 * structure, this is only an early, honest client check. */
export function validateEvidenceFile(file: { name: string; type: string; size: number }): string | null {
  if (file.size === 0) return 'Evidence file is empty.';
  if (file.size > 10 * 1024 * 1024) return 'Evidence file too large (max 10 MB).';
  if (file.type !== 'application/pdf' && !file.name.toLowerCase().endsWith('.pdf')) {
    return 'Only PDF evidence allowed.';
  }
  return null;
}

export function meetsLevel(level: SkillLevel, required: SkillLevel): boolean {
  return LEVEL_RANK[level] >= LEVEL_RANK[required];
}
