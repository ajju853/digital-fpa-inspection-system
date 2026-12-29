/** SQM Phase 1 mobile: GRN receiving roles/helpers, 5 tabs kept. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { iqcQueue: 'fpa_iqc_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import * as fs from 'fs';
import * as path from 'path';
import {
  canApproveVendor, canManageSuppliers, canReceiveGrn,
  canViewSuppliers,
} from '../src/lib/roles';
import { grnFormValid, receivingBlocked } from '../src/lib/sqm';
import { BOTTOM_TABS } from '../src/lib/tabs';

const user = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);

const store = user(['STORE_RECEIVER'],
  ['sqm:read', 'iqc:receive', 'parts:read']);
const inspector = user(['INSPECTOR'], ['sqm:read']);
const qe = user(['QUALITY_ENGINEER'],
  ['sqm:read', 'sqm:manage', 'iqc:receive']);
const qm = user(['QUALITY_MANAGER'],
  ['sqm:read', 'sqm:manage', 'sqm:approve_vendor', 'iqc:receive']);
const admin = user(['ADMINISTRATOR'], ['sqm:read']);

describe('SQM mobile roles mirror', () => {
  it('store receiver receives only — no manage/approve', () => {
    expect(canViewSuppliers(store)).toBe(true);
    expect(canReceiveGrn(store)).toBe(true);
    expect(canManageSuppliers(store)).toBe(false);
    expect(canApproveVendor(store)).toBe(false);
  });
  it('inspector views, never receives or approves', () => {
    expect(canViewSuppliers(inspector)).toBe(true);
    expect(canReceiveGrn(inspector)).toBe(false);
    expect(canApproveVendor(inspector)).toBe(false);
  });
  it('QE manages+receives, QM alone approves, admin view-only', () => {
    expect(canManageSuppliers(qe)).toBe(true);
    expect(canReceiveGrn(qe)).toBe(true);
    expect(canApproveVendor(qe)).toBe(false);
    expect(canApproveVendor(qm)).toBe(true);
    expect(canViewSuppliers(admin)).toBe(true);
    expect(canReceiveGrn(admin)).toBe(false);
    expect(canManageSuppliers(admin)).toBe(false);
  });
});

describe('GRN form helpers', () => {
  it('blocked/inactive vendors flagged before submit', () => {
    const base = {
      id: '1', supplier_code: 'SUP-0001', legal_name: 'V',
      quality_tier: 'UNRATED', cached_score: null,
    };
    expect(receivingBlocked(
      { ...base, approval_status: 'BLOCKED' })).toBe(true);
    expect(receivingBlocked(
      { ...base, approval_status: 'INACTIVE' })).toBe(true);
    expect(receivingBlocked(
      { ...base, approval_status: 'PROBATION' })).toBe(true);
    expect(receivingBlocked(
      { ...base, approval_status: 'CONDITIONAL' })).toBe(false);
    expect(receivingBlocked(
      { ...base, approval_status: 'APPROVED' })).toBe(false);
    expect(receivingBlocked(null)).toBe(false);
  });
  it('form requires supplier, part, batch and positive qty', () => {
    const ok = {
      supplier_id: 's', part_id: 'p',
      supplier_batch_no: 'B1', qty_received: '10',
    };
    expect(grnFormValid(ok)).toBe(true);
    expect(grnFormValid({ ...ok, qty_received: '0' })).toBe(false);
    expect(grnFormValid({ ...ok, supplier_batch_no: ' ' })).toBe(false);
    expect(grnFormValid({ ...ok, part_id: '' })).toBe(false);
  });
});

describe('GRN receive is a stack route, tabs stay five', () => {
  it('bottom tabs unchanged and route registered', () => {
    expect(BOTTOM_TABS).toHaveLength(5);
    const layout = fs.readFileSync(
      path.join(__dirname, '..', 'app', '_layout.tsx'), 'utf8');
    expect(layout).toContain('name="grn-receive"');
    expect(fs.existsSync(path.join(
      __dirname, '..', 'app', 'grn-receive.tsx'))).toBe(true);
  });
});
