import { describe, expect, it } from 'vitest';
import {
  fmtQty, gatePill, parseCustomerLabel, sessionsToCsv,
  statusPillClass, validateSession, validateWaiver,
  verdictPillClass, type DispatchSession,
} from './dispatch';
import {
  canVerifyDispatch, canViewDispatch, canWaiveDispatch,
} from './permissions';
import type { User } from './types';

const user = (roles: string[], permissions: string[]): User => ({
  id: 'u1', username: 'u', full_name: 'U', email: null,
  employee_id: null, is_active: true,
  roles, permissions, must_change_password: false,
});

describe('dispatch label parser (mirror of backend)', () => {
  it('parses pipe, kv and JSON labels', () => {
    expect(parseCustomerLabel('PN-1|Rev B|500'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
    expect(parseCustomerLabel('PART=pn-1;REV=b;QTY=500 PCS'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
    expect(parseCustomerLabel(
      '{"part_no":"PN-1","rev":"B","qty":500}'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
  });
  it('unparseable / bad qty stays null (fail-closed preview)', () => {
    expect(parseCustomerLabel('garbage'))
      .toEqual({ part_no: null, rev: null, qty: null });
    expect(parseCustomerLabel('PN-1|B|0').qty).toBeNull();
    expect(parseCustomerLabel('').part_no).toBeNull();
  });
});

describe('dispatch pills and formatting', () => {
  it('null pill is No Data, never a fake pass', () => {
    expect(gatePill('FPA', null))
      .toEqual({ text: 'FPA No Data', cls: 'pill-muted' });
    expect(gatePill('HOLD', false).cls).toBe('pill-ng');
    expect(gatePill('LABEL', true).cls).toBe('pill-ok');
  });
  it('blocked is red, verified green, open amber', () => {
    expect(statusPillClass('BLOCKED')).toBe('pill-ng');
    expect(statusPillClass('VERIFIED')).toBe('pill-ok');
    expect(statusPillClass('OPEN')).toBe('pill-warn');
    expect(verdictPillClass('BLOCK')).toBe('pill-ng');
    expect(verdictPillClass('WAIVED')).toBe('pill-warn');
  });
  it('en-IN grouping and honest No Data', () => {
    expect(fmtQty(123456)).toBe('1,23,456');
    expect(fmtQty(null)).toBe('No Data');
    expect(fmtQty(0)).toBe('0');
  });
});

describe('dispatch validation', () => {
  it('waiver needs 15+ char reason and future expiry', () => {
    const now = new Date('2027-01-02T10:00:00Z');
    expect(validateWaiver('short', '2027-01-03T10:00:00Z', now)
      .reason).toBeTruthy();
    expect(validateWaiver('a long enough waiver reason',
      '2027-01-01T10:00:00Z', now).expires_at).toBeTruthy();
    expect(validateWaiver('a long enough waiver reason',
      '2027-01-03T10:00:00Z', now)).toEqual({});
  });
  it('session needs customer/dock/part/rev/positive qty', () => {
    const errors = validateSession({
      customer_name: '', dock_code: '', expected_part_id: '',
      expected_revision_id: '', expected_qty: '0',
    });
    expect(Object.keys(errors)).toHaveLength(5);
  });
});

describe('dispatch RBAC visibility', () => {
  it('verify is Store/QE/QM only; waiver QM only', () => {
    const store = user(['STORE_RECEIVER'],
      ['dispatch:read', 'dispatch:verify']);
    const qm = user(['QUALITY_MANAGER'],
      ['dispatch:read', 'dispatch:verify', 'dispatch:waive']);
    const admin = user(['ADMINISTRATOR'], ['dispatch:read']);
    const inspector = user(['INSPECTOR'], ['dispatch:read']);
    expect(canVerifyDispatch(store)).toBe(true);
    expect(canVerifyDispatch(admin)).toBe(false);
    expect(canVerifyDispatch(inspector)).toBe(false);
    expect(canWaiveDispatch(qm)).toBe(true);
    expect(canWaiveDispatch(store)).toBe(false);
    expect(canViewDispatch(admin)).toBe(true);
  });
});

describe('dispatch CSV export', () => {
  it('escapes quotes and marks demo rows', () => {
    const row = {
      dispatch_no: 'DSP-2027-0001', customer_name: 'OEM "Alpha"',
      dock_code: 'DOCK-1', expected_part_number: 'PN-1',
      expected_revision_code: 'Rev A', expected_qty: 100,
      cleared_qty: 60, status: 'OPEN', ok_count: 1,
      blocked_count: 0, waived_count: 0, is_demo: true,
      created_at: '2027-01-02T10:00:00Z',
    } as DispatchSession;
    const csv = sessionsToCsv([row]);
    expect(csv).toContain('"OEM ""Alpha"""');
    expect(csv).toContain('DEMO');
    expect(csv.split('\n')).toHaveLength(2);
  });
});
