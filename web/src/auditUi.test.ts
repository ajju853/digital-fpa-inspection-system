import { describe, expect, it } from 'vitest';
import {
  AUDIT_ENTITY_OPTIONS, auditActionLabel, auditActorDisplay,
  auditDateRangeInvalid, auditEntityLabel,
} from './auditUi';
import auditSrc from './pages/Audit.tsx?raw';

describe('audit entity filter values match backend entity_types', () => {
  it('uses real backend values, not guessed ones that match nothing', () => {
    const values = AUDIT_ENTITY_OPTIONS.map((o) => o.value);
    // Backend writes these (services.audit call sites):
    expect(values).toEqual(expect.arrayContaining([
      'inspection', 'machine', 'part', 'inspection_template', 'user',
      'report_export', 'application_setting', 'gauge', 'golden_sample',
      'surface_grade', 'repeat_defect_alert', 'shift_handover_record',
    ]));
    // Previously offered — never written by the backend, always 0 rows:
    expect(values).not.toContain('template');
    expect(values).not.toContain('quality_alert');
    expect(values).not.toContain('shift_handover');
    expect(new Set(values).size).toBe(values.length);
  });
  it('Audit page renders the shared options', () => {
    expect(auditSrc).toContain('AUDIT_ENTITY_OPTIONS');
    expect(auditSrc).not.toContain("'quality_alert', 'shift_handover'");
  });
  it('labels are human, unknown types title-cased', () => {
    expect(auditEntityLabel('inspection_template')).toBe('Inspection template');
    expect(auditEntityLabel('shift_handover_record')).toBe('Shift handover');
    expect(auditEntityLabel('future_thing')).toBe('Future Thing');
  });
});

describe('audit action / actor display', () => {
  it('humanizes action codes', () => {
    expect(auditActionLabel('USER_ROLES_CHANGED')).toBe('User roles changed');
    expect(auditActionLabel('AUTH_LOGIN')).toBe('Auth login');
  });
  it('prefers API actor name + username, trims, drops empty role pill', () => {
    expect(auditActorDisplay(
      { actor_name: ' Quality Manager ', actor_username: 'qm01' },
      { name: 'fallback', role: 'Quality Manager' },
    )).toEqual({ name: 'Quality Manager', username: 'qm01', role: 'Quality Manager' });
    expect(auditActorDisplay(
      { actor_name: null, actor_username: null },
      { name: 'System', role: '' },
    )).toEqual({ name: 'System', username: null, role: null });
    expect(auditActorDisplay(
      { actor_name: '  ', actor_username: 'x' },
      { name: 'Unknown user (abcd…)', role: 'Inspector' },
    ).name).toBe('Unknown user (abcd…)');
  });
  it('inverted date range is detected', () => {
    expect(auditDateRangeInvalid('2026-12-27', '2026-12-26')).toBe(true);
    expect(auditDateRangeInvalid('2026-12-26', '2026-12-26')).toBe(false);
    expect(auditDateRangeInvalid('', '2026-12-26')).toBe(false);
  });
});
