import { describe, expect, it, vi } from 'vitest';
import pageSrc from './pages/Complaints.tsx?raw';
import appSrc from './App.tsx?raw';

vi.mock('./api', () => ({
  api: vi.fn(), apiBlob: vi.fn(), qs: () => '',
}));

import {
  canApproveDebitNote, formatInr, previewTotal, slaBadge,
  validateDebitLines,
} from './complaints';
import {
  canApproveDebitNote as canApprovePerm, canManageComplaints,
  canViewComplaints,
} from './permissions';
import type { User } from './types';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null,
  employee_id: null, is_active: true, must_change_password: false,
  roles, permissions,
});

describe('complaints money + SLA helpers', () => {
  it('formats en-IN grouping and honest No Data', () => {
    expect(formatInr(342800)).toContain('3,42,800');
    expect(formatInr(null)).toBe('No Data');
    expect(formatInr(undefined)).toBe('No Data');
  });

  it('SLA badge: overdue red, 50% amber, fresh muted', () => {
    const now = Date.parse('2027-01-02T00:00:00Z');
    const base = { due_at_ist: '', seconds_left: 0 };
    expect(slaBadge('D3', { ...base,
      due_at: '2027-01-01T00:00:00Z', overdue: true,
      pct_elapsed: 200 }, 'OPEN', now).pill).toBe('pill-ng');
    expect(slaBadge('D3', { ...base,
      due_at: '2027-01-02T06:00:00Z', overdue: false,
      pct_elapsed: 75 }, 'OPEN', now).label).toContain('6h');
    expect(slaBadge('D3', { ...base,
      due_at: '2027-01-02T06:00:00Z', overdue: false,
      pct_elapsed: 75 }, 'OPEN', now).pill).toBe('pill-warn');
    expect(slaBadge('D8', { ...base,
      due_at: '2027-02-01T00:00:00Z', overdue: false,
      pct_elapsed: 3 }, 'OPEN', now).pill).toBe('pill-muted');
    expect(slaBadge('D3', undefined, 'OPEN', now).label)
      .toContain('No Data');
  });

  it('debit line validation + preview total (server recomputes)', () => {
    const lines = [
      { charge_type: 'SORTING' as const, description: 'sort',
        qty: 2.5, rate_inr: 1000 },
      { charge_type: 'FREIGHT' as const, description: 'ship',
        qty: 1, rate_inr: 499.99 }];
    expect(validateDebitLines(lines)).toBeNull();
    expect(previewTotal(lines)).toBe(2999.99);
    expect(validateDebitLines([])).toContain('At least one');
    expect(validateDebitLines([{ ...lines[0], qty: 0 }]))
      .toContain('Qty');
  });

  it('four-eyes UI mirror: creator never approves own note', () => {
    const note = { created_by: 'qe1', status: 'REVIEW' as const };
    expect(canApproveDebitNote('qm1', true, note)).toBe(true);
    expect(canApproveDebitNote('qe1', true, note)).toBe(false);
    expect(canApproveDebitNote('qm1', false, note)).toBe(false);
    expect(canApproveDebitNote('qm1', true,
      { ...note, status: 'APPROVED' as const })).toBe(false);
  });
});

describe('complaints RBAC mirrors', () => {
  it('Admin view-only, QM approves, Store nothing', () => {
    const admin = mk(['ADMINISTRATOR'], ['complaints:read']);
    expect(canViewComplaints(admin)).toBe(true);
    expect(canManageComplaints(admin)).toBe(false);
    expect(canApprovePerm(admin)).toBe(false);
    const qm = mk(['QUALITY_MANAGER'],
      ['complaints:read', 'complaints:manage',
       'debit_note:approve']);
    expect(canManageComplaints(qm)).toBe(true);
    expect(canApprovePerm(qm)).toBe(true);
    const store = mk(['STORE_RECEIVER'], ['sqm:read']);
    expect(canViewComplaints(store)).toBe(false);
  });

  it('route + desk surfaces are wired', () => {
    expect(appSrc).toContain('path="/complaints"');
    expect(pageSrc).toContain('Debit Note line builder');
    expect(pageSrc).toContain('slaBadge');
    expect(pageSrc).toContain('/ncr?id=');
    expect(pageSrc).toContain('Download signed PDF');
    expect(pageSrc).toContain('erp_ref_no');
  });
});
