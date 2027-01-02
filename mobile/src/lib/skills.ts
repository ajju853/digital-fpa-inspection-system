/**
 * Operator Skill Matrix / ILUO (Module 2) — mobile logic.
 * Backend is the enforcement point (WARN stamp / BLOCK 409 on
 * inspection create); this mirrors the verdict for display only.
 * Missing certification = level 0 / Unassigned (No Data).
 */
import { api } from './api';

export type SkillLevel = '0' | 'I' | 'L' | 'U' | 'O';
export type SkillVerdict = 'OK' | 'OK_WITH_OVERRIDE' | 'WARN' | 'BLOCKED';

export interface SkillBackup {
  user_id: string;
  full_name: string;
  username: string;
  level: SkillLevel;
  level_label: string;
  expires_at: string | null;
  flags: string[];
}

export interface SkillCheck {
  allowed: boolean;
  verdict: SkillVerdict;
  enforcement_mode: 'WARN' | 'BLOCK';
  policy_is_demo: boolean;
  level: SkillLevel;
  stored_level: SkillLevel;
  required_level: SkillLevel;
  flags: string[];
  certification: {
    id: string; level: SkillLevel; status: string;
    flags: string[]; expires_at: string | null;
  } | null;
  backups: SkillBackup[];
  machine_code: string;
  machine_name: string;
}

export const LEVEL_RANK: Record<SkillLevel, number> = {
  '0': 0, I: 1, L: 2, U: 3, O: 4,
};

export function isExpired(check: Pick<SkillCheck, 'flags'>): boolean {
  return check.flags.includes('EXPIRED');
}
export function isExpiringSoon(check: Pick<SkillCheck, 'flags'>): boolean {
  return check.flags.includes('EXPIRING_SOON');
}

/** Display tone: ok / warn (amber) / ng (red) / muted. Lime is
 * primary/active only, never a verdict colour. */
export function verdictTone(
  verdict: SkillVerdict,
): 'ok' | 'warn' | 'ng' {
  if (verdict === 'BLOCKED') return 'ng';
  if (verdict === 'WARN') return 'warn';
  return 'ok';
}

/** Ranked backups are server-ordered O > U > L; this stable
 * re-sort guards against a stale payload without inventing rows. */
export function rankBackups(backups: SkillBackup[]): SkillBackup[] {
  return [...backups].sort((a, b) =>
    LEVEL_RANK[b.level] - LEVEL_RANK[a.level]
    || a.full_name.localeCompare(b.full_name, 'en-IN'));
}

export async function fetchSkillCheck(
  userId: string, machineId: string,
): Promise<SkillCheck> {
  return api<SkillCheck>(
    `/skills/check?user_id=${encodeURIComponent(userId)}`
    + `&machine_id=${encodeURIComponent(machineId)}`);
}

export async function requestTempSignoff(
  machineId: string, reason: string,
): Promise<{ requested: boolean; message: string }> {
  return api('/skills/overrides/request', {
    method: 'POST',
    body: { machine_id: machineId, reason: reason.trim() },
  });
}
