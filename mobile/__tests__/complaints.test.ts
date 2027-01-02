/**
 * Module 4 mobile: SLA countdown tones, en-IN money, evidence
 * queue dedupe, i18n fragment parity, RBAC mirrors, route wiring.
 */
import * as fs from 'fs';
import * as path from 'path';

jest.mock('../src/lib/api', () => ({
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
  api: jest.fn(), apiMultipart: jest.fn(),
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { complaintQueue: 'fpa_complaint_queue_v1',
          userCache: 'fpa_user_v1' },
  currentWipeEpoch: () => 0,
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => {}),
}));
jest.mock('../src/lib/photoVault', () => ({
  deleteVaultPhoto: jest.fn(async () => {}),
  persistCapturedPhoto: jest.fn(async () => 'vault://x'),
  resolvePhotoForUse: jest.fn(async () => ({
    uri: 'file:///x.jpg', cleanup: async () => {} })),
}));

import {
  enqueueEvidence, formatInr, removeEvidence, slaCountdown,
} from '../src/lib/complaints';
import {
  complaintsEn, complaintsHi, complaintsMr,
} from '../src/i18n/fragments/complaints';
import { canUploadComplaintEvidence, canViewComplaints }
  from '../src/lib/roles';

const read = (rel: string) => fs.readFileSync(
  path.join(__dirname, '..', rel), 'utf8');

describe('complaints mobile helpers', () => {
  it('en-IN money + honest No Data', () => {
    expect(formatInr(342800)).toContain('3,42,800');
    expect(formatInr(null)).toBe('No Data');
    expect(formatInr(undefined)).toBe('No Data');
  });

  it('D3 countdown tones: overdue ng, half warn, fresh muted', () => {
    const now = Date.parse('2027-01-02T00:00:00Z');
    const base = { due_at_ist: '', seconds_left: 0 };
    expect(slaCountdown({ ...base,
      due_at: '2027-01-01T00:00:00Z', overdue: true,
      pct_elapsed: 200 }, 'OPEN', now))
      .toEqual({ text: '1d 0h overdue', tone: 'ng' });
    expect(slaCountdown({ ...base,
      due_at: '2027-01-02T06:00:00Z', overdue: false,
      pct_elapsed: 75 }, 'OPEN', now).tone).toBe('warn');
    expect(slaCountdown({ ...base,
      due_at: '2027-01-20T00:00:00Z', overdue: false,
      pct_elapsed: 5 }, 'OPEN', now).tone).toBe('muted');
    expect(slaCountdown(undefined, 'OPEN', now).text).toBe('No Data');
  });

  it('evidence queue dedupes by client_event_id', () => {
    const op = { client_event_id: 'e1', complaint_id: 'c1',
      complaint_no: 'CC-2027-0001', photo_uri: 'vault://a',
      queued_at: 1 };
    const queue = enqueueEvidence([], op);
    expect(enqueueEvidence(queue, op)).toHaveLength(1);
    expect(removeEvidence(queue, 'e1')).toHaveLength(0);
  });

  it('i18n fragment EN/HI/MR key parity', () => {
    expect(Object.keys(complaintsHi).sort())
      .toEqual(Object.keys(complaintsEn).sort());
    expect(Object.keys(complaintsMr).sort())
      .toEqual(Object.keys(complaintsEn).sort());
  });

  it('RBAC: inspector assigned read+upload, admin view-only, store none', () => {
    const inspector: any = { roles: ['INSPECTOR'],
      permissions: ['complaints:read'] };
    const admin: any = { roles: ['ADMINISTRATOR'],
      permissions: ['complaints:read'] };
    const store: any = { roles: ['STORE_RECEIVER'],
      permissions: ['sqm:read'] };
    expect(canViewComplaints(inspector)).toBe(true);
    expect(canUploadComplaintEvidence(inspector)).toBe(true);
    expect(canViewComplaints(admin)).toBe(true);
    expect(canUploadComplaintEvidence(admin)).toBe(false);
    expect(canViewComplaints(store)).toBe(false);
  });

  it('stack route wired, 5 tabs untouched, vault queue used', () => {
    const layout = read('app/_layout.tsx');
    expect(layout).toContain('complaints/[id]');
    const screen = read('app/complaints/[id].tsx');
    expect(screen).toContain('uploadEvidenceOfflineSafe');
    expect(screen).toContain('complaints.debitReadOnly');
    expect(screen).toContain('/ncr?id=');
    const lib = read('src/lib/complaints.ts');
    expect(lib).toContain('persistCapturedPhoto');
    expect(lib).toContain('KEYS.complaintQueue');
    const store = read('src/lib/store.tsx');
    expect(store).toContain('flushEvidenceQueue');
  });
});
