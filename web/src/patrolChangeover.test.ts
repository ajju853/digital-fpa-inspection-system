import { describe, expect, it } from 'vitest';
import {
  complianceLabel, patrolCsv, slotForWindow, slotPillClass,
  type PatrolBoard,
} from './patrol';
import { blockerLabel, statusPillClass } from './changeover';
import {
  canClearChangeover, canConfigPatrol, canCreateChangeover,
  canRunPatrol, canSkipPatrol, canViewChangeover, canViewPatrol,
} from './permissions';
import type { User } from './types';

function user(roles: string[], permissions: string[]): User {
  return {
    id: 'u1', username: 'u', full_name: 'U', email: null,
    roles, permissions, must_change_password: false,
  } as User;
}

const inspector = user(['INSPECTOR'],
  ['patrol:read', 'patrol:run', 'changeover:read',
   'changeover:create']);
const qe = user(['QUALITY_ENGINEER'],
  ['patrol:read', 'patrol:run', 'patrol:skip', 'changeover:read',
   'changeover:create', 'changeover:clear']);
const qm = user(['QUALITY_MANAGER'],
  ['patrol:read', 'patrol:run', 'patrol:skip', 'patrol:config',
   'changeover:read', 'changeover:create', 'changeover:clear']);
const admin = user(['ADMINISTRATOR'],
  ['patrol:read', 'changeover:read']);

describe('patrol + changeover permissions mirror', () => {
  it('inspector runs patrol and starts changeover, never skips/clears', () => {
    expect(canViewPatrol(inspector)).toBe(true);
    expect(canRunPatrol(inspector)).toBe(true);
    expect(canSkipPatrol(inspector)).toBe(false);
    expect(canConfigPatrol(inspector)).toBe(false);
    expect(canCreateChangeover(inspector)).toBe(true);
    expect(canClearChangeover(inspector)).toBe(false);
  });
  it('QE skips and clears, QM also configures', () => {
    expect(canSkipPatrol(qe)).toBe(true);
    expect(canConfigPatrol(qe)).toBe(false);
    expect(canClearChangeover(qe)).toBe(true);
    expect(canConfigPatrol(qm)).toBe(true);
    expect(canClearChangeover(qm)).toBe(true);
  });
  it('admin is view-only for both', () => {
    expect(canViewPatrol(admin)).toBe(true);
    expect(canViewChangeover(admin)).toBe(true);
    expect(canRunPatrol(admin)).toBe(false);
    expect(canSkipPatrol(admin)).toBe(false);
    expect(canCreateChangeover(admin)).toBe(false);
    expect(canClearChangeover(admin)).toBe(false);
  });
});

const board = {
  config: { version: 1, is_demo: true, interval_minutes: 120,
    grace_minutes: 20, reminder_before_minutes: 15, shifts: [],
    enabled_area_ids: [], excluded_machine_ids: [], note: null,
    disclaimer: 'DEMO' },
  active_shift: { name: 'Shift A', start: '', end: '' },
  columns: [{ window_start: 'w1', window_end: 'w2',
              label_ist: '06:00-08:00' }],
  machines: [{
    machine_id: 'm1', machine_code: '=MLD-01', machine_name: 'M',
    area_id: 'a1', area_code: 'MOULDING', is_active: true,
    running_status: 'RUNNING',
    slots: [{ id: 's1', window_start: 'w1', status: 'DUE' }],
  }, {
    machine_id: 'm2', machine_code: 'MLD-02', machine_name: 'M2',
    area_id: 'a1', area_code: 'MOULDING', is_active: true,
    running_status: 'IDLE', slots: [],
  }],
  summary: {}, due_count: 1, missed_count: 0,
  compliance_rate: 0.75, disclaimer: 'DEMO', generated_at: '',
} as unknown as PatrolBoard;

describe('patrol board helpers', () => {
  it('idle machine has no slot in the window', () => {
    expect(slotForWindow(board.machines[0], 'w1')?.status).toBe('DUE');
    expect(slotForWindow(board.machines[1], 'w1')).toBeNull();
  });
  it('pill classes and compliance label', () => {
    expect(slotPillClass('COMPLETED_OK')).toContain('pill-ok');
    expect(slotPillClass('MISSED')).toContain('pill-ng');
    expect(slotPillClass('DUE')).toContain('pill-warn');
    expect(complianceLabel(board)).toBe('75%');
    expect(complianceLabel({ ...board, compliance_rate: null }))
      .toBe('—');
  });
  it('CSV is formula-safe', () => {
    const csv = patrolCsv(board);
    expect(csv).toContain('"\'=MLD-01"');
    expect(csv).toContain('Due now');
  });
});

describe('changeover helpers', () => {
  it('blocker labels are human', () => {
    expect(blockerLabel('photo:EMPTY_LINE')).toBe('Empty-line photo');
    expect(blockerLabel('barcode_match_ok'))
      .toBe('New-part barcode scan');
    expect(blockerLabel('check:poka_yoke_checked'))
      .toBe('Poka-yoke checked');
  });
  it('status pills', () => {
    expect(statusPillClass('CLEARED')).toContain('pill-ok');
    expect(statusPillClass('BLOCKED')).toContain('pill-ng');
  });
});
