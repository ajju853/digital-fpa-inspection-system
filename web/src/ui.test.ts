import { describe, expect, it } from 'vitest';
import { ageLabel, errText, fmtDate, initials, pct, timeAgo, titleCase } from './ui';
import { ApiError } from './api';

describe('formatters', () => {
  it('pct handles null and fractions', () => {
    expect(pct(null)).toBe('—');
    expect(pct(undefined)).toBe('—');
    expect(pct(0.964)).toBe('96.4%');
    expect(pct(0)).toBe('0.0%');
  });
  it('ageLabel scales minutes/hours/days', () => {
    expect(ageLabel(null)).toBe('—');
    expect(ageLabel(0.5)).toBe('30 min');
    expect(ageLabel(5.25)).toBe('5.3 h');
    expect(ageLabel(72)).toBe('3.0 d');
  });
  it('timeAgo buckets', () => {
    expect(timeAgo(null)).toBe('—');
    expect(timeAgo(new Date().toISOString())).toBe('just now');
    expect(timeAgo(new Date(Date.now() - 5 * 60_000).toISOString())).toBe('5 min ago');
    expect(timeAgo(new Date(Date.now() - 3 * 3600_000).toISOString())).toBe('3 h ago');
    expect(timeAgo(new Date(Date.now() - 2 * 86400_000).toISOString())).toBe('2 d ago');
  });
  it('initials and fmtDate null-safety', () => {
    expect(initials('Quality Manager')).toBe('QM');
    expect(initials('admin')).toBe('A');
    // Avatar edge cases: stray spaces/punctuation must not eat a slot.
    expect(initials('  Quality   Manager  ')).toBe('QM');
    expect(initials('(Demo) Inspector')).toBe('DI');
    expect(initials('Mary-Jane Watson Parker')).toBe('MW');
    expect(initials('')).toBe('?');
    expect(initials('   ')).toBe('?');
    expect(fmtDate(null)).toBe('—');
    expect(fmtDate('2026-12-26T10:00:00Z')).toContain('2026');
  });
  it('titleCase renders backend enums in Title Case, acronyms kept', () => {
    expect(titleCase('UNDER_INSPECTION')).toBe('Under Inspection');
    expect(titleCase('PENDING')).toBe('Pending');
    expect(titleCase('FPA_PENDING')).toBe('FPA Pending');
    expect(titleCase('PASS_FAIL')).toBe('Pass Fail');
    expect(titleCase(null)).toBe('');
    expect(titleCase(undefined)).toBe('');
  });
  it('errText includes short request ref, never raw payloads', () => {
    expect(errText(new ApiError(500, 'X', 'Boom', { stack: 'secret' }, '1234567890abcdef'))).toBe('Boom (ref 12345678)');
    expect(errText(new Error('plain'))).toBe('plain');
    expect(errText('weird')).toContain('Something went wrong');
  });
});
