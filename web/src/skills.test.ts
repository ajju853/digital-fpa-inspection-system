import { describe, expect, it } from 'vitest';
import {
  cellFlagLabel, cellStyle, meetsLevel, validateEvidenceFile,
  type SkillCell,
} from './skills';
import {
  canManageSkillPolicy, canManageSkills, canViewSkillMatrix,
} from './permissions';
import type { User } from './types';

const cell = (over: Partial<SkillCell>): SkillCell => ({
  user_id: 'u1', machine_id: 'm1', level: '0',
  level_label: 'Unassigned', effective_level: '0', has_record: false,
  status: null, flags: ['NO_DATA'], certification_id: null,
  certified_at: null, expires_at: null, has_evidence: false, ...over,
});
const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

describe('skill cell semantics', () => {
  it('missing row is level 0 / No Data, neutral colour (never lime)', () => {
    expect(cellFlagLabel(cell({}))).toBe('No Data');
    expect(cellStyle(cell({})).background).toBe('var(--surface2)');
  });
  it('expired/revoked are red, expiring soon is flagged', () => {
    const expired = cell({ level: 'U', has_record: true, flags: ['EXPIRED'] });
    expect(cellFlagLabel(expired)).toBe('EXPIRED');
    expect(cellStyle(expired).color).toBe('var(--ng)');
    expect(cellFlagLabel(cell({ level: 'L', has_record: true, flags: ['EXPIRING_SOON'] })))
      .toBe('EXPIRING SOON');
    expect(cellFlagLabel(cell({ level: 'O', has_record: true, flags: [] }))).toBeNull();
  });
  it('level ladder meetsLevel', () => {
    expect(meetsLevel('L', 'L')).toBe(true);
    expect(meetsLevel('I', 'L')).toBe(false);
    expect(meetsLevel('O', 'U')).toBe(true);
    expect(meetsLevel('0', 'I')).toBe(false);
  });
  it('evidence file validation is PDF-only with size cap', () => {
    expect(validateEvidenceFile({ name: 'a.pdf', type: 'application/pdf', size: 100 })).toBeNull();
    expect(validateEvidenceFile({ name: 'a.png', type: 'image/png', size: 100 }))
      .toContain('PDF');
    expect(validateEvidenceFile({ name: 'a.pdf', type: 'application/pdf', size: 0 }))
      .toContain('empty');
    expect(validateEvidenceFile({ name: 'a.pdf', type: 'application/pdf', size: 11 * 1024 * 1024 }))
      .toContain('10 MB');
  });
});

describe('skill matrix permissions (web mirror; backend enforces)', () => {
  it('QE/QM/Admin view; inspector-only and store do not', () => {
    expect(canViewSkillMatrix(mk(['QUALITY_ENGINEER'], ['skills:read']))).toBe(true);
    expect(canViewSkillMatrix(mk(['ADMINISTRATOR'], ['skills:read']))).toBe(true);
    expect(canViewSkillMatrix(mk(['INSPECTOR'], ['skills:read', 'skills:check']))).toBe(false);
    expect(canViewSkillMatrix(mk(['STORE_RECEIVER'], []))).toBe(false);
  });
  it('manage is QE/QM only — Admin view-only even with stray grant', () => {
    expect(canManageSkills(mk(['QUALITY_ENGINEER'], ['skills:manage']))).toBe(true);
    expect(canManageSkills(mk(['ADMINISTRATOR'], ['skills:manage']))).toBe(false);
    expect(canManageSkills(mk(['INSPECTOR'], ['skills:manage']))).toBe(false);
  });
  it('policy toggle is QM only', () => {
    expect(canManageSkillPolicy(mk(['QUALITY_MANAGER'], ['skills:manage']))).toBe(true);
    expect(canManageSkillPolicy(mk(['QUALITY_ENGINEER'], ['skills:manage']))).toBe(false);
  });
});
