/**
 * Module 2 Skill Check (mobile): verdict tone, expiry flags,
 * backup ranking, role gate, EN/HI/MR fragment completeness.
 */
jest.mock('../src/lib/api', () => ({ api: jest.fn() }));
import {
  isExpired, isExpiringSoon, rankBackups, verdictTone,
  type SkillBackup,
} from '../src/lib/skills';
import { canCheckSkills } from '../src/lib/roles';
import { skillsEn, skillsHi, skillsMr } from '../src/i18n/fragments/skills';
import { LOCALES, translate } from '../src/i18n';

const backup = (over: Partial<SkillBackup>): SkillBackup => ({
  user_id: 'u', full_name: 'Op', username: 'op', level: 'L',
  level_label: 'L', expires_at: null, flags: [], ...over,
});
const user = (roles: string[], permissions: string[]) => ({
  id: '1', username: 'u', full_name: 'U', roles, permissions,
} as any);

describe('skill verdict helpers', () => {
  it('tone: OK/override green, WARN amber, BLOCKED red (never lime)', () => {
    expect(verdictTone('OK')).toBe('ok');
    expect(verdictTone('OK_WITH_OVERRIDE')).toBe('ok');
    expect(verdictTone('WARN')).toBe('warn');
    expect(verdictTone('BLOCKED')).toBe('ng');
  });
  it('expiry flags', () => {
    expect(isExpired({ flags: ['EXPIRED'] })).toBe(true);
    expect(isExpired({ flags: ['NO_DATA'] })).toBe(false);
    expect(isExpiringSoon({ flags: ['EXPIRING_SOON'] })).toBe(true);
    expect(isExpiringSoon({ flags: [] })).toBe(false);
  });
  it('backups ranked O > U > L, name tiebreak, input untouched', () => {
    const input = [
      backup({ user_id: '1', full_name: 'Zed', level: 'L' }),
      backup({ user_id: '2', full_name: 'Asha', level: 'O' }),
      backup({ user_id: '3', full_name: 'Bala', level: 'U' }),
      backup({ user_id: '4', full_name: 'Anil', level: 'L' }),
    ];
    expect(rankBackups(input).map((b) => b.user_id))
      .toEqual(['2', '3', '4', '1']);
    expect(input[0].user_id).toBe('1');
  });
});

describe('canCheckSkills', () => {
  it('inspector/QE/QM with skills:check; admin/store never', () => {
    expect(canCheckSkills(user(['INSPECTOR'], ['skills:check']))).toBe(true);
    expect(canCheckSkills(user(['QUALITY_ENGINEER'], ['skills:check']))).toBe(true);
    expect(canCheckSkills(user(['ADMINISTRATOR'], ['skills:check']))).toBe(false);
    expect(canCheckSkills(user(['STORE_RECEIVER'], []))).toBe(false);
    expect(canCheckSkills(null)).toBe(false);
  });
});

describe('skills i18n fragment', () => {
  it('HI/MR cover every EN key and resolve through LOCALES', () => {
    for (const key of Object.keys(skillsEn)) {
      expect(skillsHi[key as keyof typeof skillsEn]).toBeTruthy();
      expect(skillsMr[key as keyof typeof skillsEn]).toBeTruthy();
      expect(LOCALES.en[key as keyof typeof skillsEn]).toBeTruthy();
      expect(LOCALES.hi[key as keyof typeof skillsEn]).toBeTruthy();
      expect(LOCALES.mr[key as keyof typeof skillsEn]).toBeTruthy();
    }
    expect(translate('en', 'skills.requestSignoff'))
      .toBe('Request QE Temp Sign-off');
    expect(translate('hi', 'skills.expiredWarning')).toContain('EXPIRE');
    expect(translate('mr', 'skills.expiredWarning')).toContain('EXPIRE');
  });
});
