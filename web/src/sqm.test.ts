import { describe, expect, it } from 'vitest';
import suppliersSrc from './pages/Suppliers.tsx?raw';
import {
  STATUS_LABELS, aslInspectionModes, aslStatuses, iqcPillClass,
  statusPillClass, tierLabel,
} from './sqm';
import {
  canApproveVendor, canInspectIqc, canManageSuppliers,
  canReceiveGrn, canReleaseBatch, canViewIqc, canViewSuppliers,
  homePath, navGroupsFor, primaryRoleLabel,
} from './permissions';
import type { User } from './types';

function user(roles: string[], permissions: string[]): User {
  return {
    id: 'u1', username: 'u', full_name: 'U', email: null,
    roles, permissions, must_change_password: false,
  } as User;
}

const store = user(['STORE_RECEIVER'],
  ['sqm:read', 'iqc:receive', 'iqc:release', 'parts:read']);
const inspector = user(['INSPECTOR'], ['sqm:read', 'iqc:inspect']);
const qe = user(['QUALITY_ENGINEER'],
  ['sqm:read', 'sqm:manage', 'iqc:receive', 'iqc:inspect',
   'iqc:release']);
const qm = user(['QUALITY_MANAGER'],
  ['sqm:read', 'sqm:manage', 'sqm:approve_vendor', 'iqc:receive',
   'iqc:inspect', 'iqc:release']);
const admin = user(['ADMINISTRATOR'], ['sqm:read']);

describe('SQM permissions mirror (internal-only V1)', () => {
  it('store receiver receives and views, never manages/approves', () => {
    expect(canViewSuppliers(store)).toBe(true);
    expect(canReceiveGrn(store)).toBe(true);
    expect(canManageSuppliers(store)).toBe(false);
    expect(canApproveVendor(store)).toBe(false);
    expect(homePath(store)).toBe('/suppliers');
    expect(primaryRoleLabel(store)).toBe('Store Receiver');
  });
  it('inspector views only — never receives or approves', () => {
    expect(canViewSuppliers(inspector)).toBe(true);
    expect(canReceiveGrn(inspector)).toBe(false);
    expect(canManageSuppliers(inspector)).toBe(false);
    expect(canApproveVendor(inspector)).toBe(false);
  });
  it('QE manages + receives, QM alone approves vendors', () => {
    expect(canManageSuppliers(qe)).toBe(true);
    expect(canReceiveGrn(qe)).toBe(true);
    expect(canApproveVendor(qe)).toBe(false);
    expect(canApproveVendor(qm)).toBe(true);
  });
  it('admin is view-only on quality, even with stray grants', () => {
    expect(canViewSuppliers(admin)).toBe(true);
    expect(canManageSuppliers(admin)).toBe(false);
    expect(canReceiveGrn(admin)).toBe(false);
    expect(canApproveVendor(admin)).toBe(false);
    const stray = user(['ADMINISTRATOR'],
      ['sqm:read', 'sqm:manage', 'sqm:approve_vendor', 'iqc:receive']);
    expect(canManageSuppliers(stray)).toBe(false);
    expect(canApproveVendor(stray)).toBe(false);
    expect(canReceiveGrn(stray)).toBe(false);
  });
  it('nav shows Suppliers / GRN to sqm:read holders only', () => {
    const labels = (u: User) => navGroupsFor(u)
      .flatMap((g) => g.items.map((i) => i.label));
    expect(labels(store)).toContain('Suppliers / GRN');
    expect(labels(user(['INSPECTOR'], [])))
      .not.toContain('Suppliers / GRN');
  });
});

describe('ASL APPROVED/SKIP_LOT options are QM approve_vendor only', () => {
  it('QE (no approve_vendor) never sees APPROVED or SKIP_LOT', () => {
    expect(canApproveVendor(qe)).toBe(false);
    expect(aslStatuses(canApproveVendor(qe)))
      .toEqual(['PROBATION']);
    expect(aslInspectionModes(canApproveVendor(qe)))
      .toEqual(['NORMAL', 'TIGHTENED']);
    expect(aslInspectionModes(canApproveVendor(qe)))
      .not.toContain('SKIP_LOT');
  });
  it('QM with approve_vendor sees both', () => {
    expect(canApproveVendor(qm)).toBe(true);
    expect(aslStatuses(canApproveVendor(qm)))
      .toEqual(['PROBATION', 'APPROVED']);
    expect(aslInspectionModes(canApproveVendor(qm)))
      .toEqual(['NORMAL', 'TIGHTENED', 'SKIP_LOT']);
  });
  it('stray approve_vendor on Admin still hides them', () => {
    const stray = user(['ADMINISTRATOR'],
      ['sqm:read', 'sqm:manage', 'sqm:approve_vendor']);
    expect(aslStatuses(canApproveVendor(stray)))
      .toEqual(['PROBATION']);
    expect(aslInspectionModes(canApproveVendor(stray)))
      .not.toContain('SKIP_LOT');
  });
  it('Suppliers page wires options + send-coercion to the gate', () => {
    expect(suppliersSrc)
      .toContain('aslInspectionModes(canApproveVendor(user))');
    expect(suppliersSrc)
      .toContain('aslStatuses(canApproveVendor(user))');
    expect(suppliersSrc).not.toContain('INSPECTION_MODES.map');
    expect(suppliersSrc)
      .not.toContain('<option value="APPROVED">');
    expect(suppliersSrc).toContain('QM-only');
  });
});

describe('SQM status presentation', () => {
  it('safety semantics: approved green, blocked red, probation amber', () => {
    expect(statusPillClass('APPROVED')).toContain('pill-ok');
    expect(statusPillClass('BLOCKED')).toContain('pill-ng');
    expect(statusPillClass('PROBATION')).toContain('pill-warn');
    expect(statusPillClass('CONDITIONAL')).toContain('pill-warn');
    expect(statusPillClass('INACTIVE')).toContain('pill-muted');
  });
  it('labels + unrated tier are honest', () => {
    expect(STATUS_LABELS.BLOCKED).toBe('Blocked');
    expect(tierLabel('UNRATED')).toBe('Unrated');
    expect(tierLabel('A')).toBe('Tier A');
  });
});


describe('SQM Phase 2 IQC permissions mirror', () => {
  it('store cannot inspect, releases accepted only; inspector '
    + 'inspects, never releases; admin view-only', () => {
    expect(canViewIqc(store)).toBe(true);
    expect(canInspectIqc(store)).toBe(false);
    expect(canReleaseBatch(store)).toBe(true);
    expect(canInspectIqc(inspector)).toBe(true);
    expect(canReleaseBatch(inspector)).toBe(false);
    expect(canInspectIqc(qe)).toBe(true);
    expect(canReleaseBatch(qe)).toBe(true);
    expect(canInspectIqc(qm)).toBe(true);
    expect(canReleaseBatch(qm)).toBe(true);
    expect(canViewIqc(admin)).toBe(true);
    expect(canInspectIqc(admin)).toBe(false);
    expect(canReleaseBatch(admin)).toBe(false);
    const stray = user(['ADMINISTRATOR'],
      ['sqm:read', 'iqc:inspect', 'iqc:release']);
    expect(canInspectIqc(stray)).toBe(false);
    expect(canReleaseBatch(stray)).toBe(false);
  });
  it('iqc pill safety semantics', () => {
    expect(iqcPillClass('ACCEPTED')).toContain('pill-ok');
    expect(iqcPillClass('RELEASED')).toContain('pill-ok');
    expect(iqcPillClass('REJECTED')).toContain('pill-ng');
    expect(iqcPillClass('ON_HOLD')).toContain('pill-warn');
    expect(iqcPillClass('PENDING_IQC')).toContain('pill-muted');
    expect(iqcPillClass('DRAFT')).toContain('pill-muted');
  });
});

describe('SQM Phase 3 scorecard/SCAR/reports mirror', () => {
  it('reports QE/QM/Admin, config QM only, SCAR close QM only', async () => {
    const { canViewSqmReports, canConfigScorecard, canManageScar,
      canCloseScar } = await import('./permissions');
    const { fmtMetric, tierPillClass } = await import('./sqm');
    const qe3 = user(['QUALITY_ENGINEER'],
      ['sqm:read', 'sqm:reports', 'sqm:scar_manage']);
    const qm3 = user(['QUALITY_MANAGER'],
      ['sqm:read', 'sqm:reports', 'sqm:scorecard_config',
       'sqm:scar_manage', 'sqm:scar_close']);
    const admin3 = user(['ADMINISTRATOR'], ['sqm:read', 'sqm:reports']);
    expect(canViewSqmReports(qe3)).toBe(true);
    expect(canViewSqmReports(admin3)).toBe(true);
    expect(canViewSqmReports(inspector)).toBe(false);
    expect(canViewSqmReports(store)).toBe(false);
    expect(canConfigScorecard(qm3)).toBe(true);
    expect(canConfigScorecard(qe3)).toBe(false);
    expect(canConfigScorecard(admin3)).toBe(false);
    expect(canManageScar(qe3)).toBe(true);
    expect(canManageScar(admin3)).toBe(false);
    expect(canCloseScar(qm3)).toBe(true);
    expect(canCloseScar(qe3)).toBe(false);
    expect(canCloseScar(inspector)).toBe(false);
    // Null metrics are No Data, never fake 0/100.
    expect(fmtMetric(null)).toBe('No Data');
    expect(fmtMetric(92)).toBe('92%');
    expect(tierLabel('CRITICAL')).toBe('Critical');
    expect(tierPillClass('CRITICAL')).toContain('pill-ng');
    expect(tierPillClass('A')).toContain('pill-ok');
    expect(tierPillClass('UNRATED')).toContain('pill-muted');
  });
  it('nav shows Supplier Reports only to reports holders', async () => {
    const { navGroupsFor: groups } = await import('./permissions');
    const labels = (u: User) => groups(u)
      .flatMap((g) => g.items.map((i) => i.label));
    const qe3 = user(['QUALITY_ENGINEER'],
      ['sqm:read', 'sqm:reports']);
    expect(labels(qe3)).toContain('Supplier Reports');
    expect(labels(inspector)).not.toContain('Supplier Reports');
    expect(labels(store)).not.toContain('Supplier Reports');
  });
});

describe('Slice 5 UAT guards (web)', () => {
  it('IQC: no Start on own-received lot, no release when expired', async () => {
    const src = (await import('./pages/IncomingInspection.tsx?raw'))
      .default as string;
    expect(src).toContain('b.received_by !== user?.id');
    expect(src).toContain('Received by you');
    expect(src).toContain("b.iqc_status === 'ACCEPTED' && !b.expired");
  });
  it('GRN form captures expiry; SCAR close gated on PASS + CAPA link', async () => {
    expect(suppliersSrc).toContain('grn-expiry');
    expect(suppliersSrc).toContain(
      'expiry_date: grnForm.expiry_date || undefined');
    const reports = (await import('./pages/SupplierReports.tsx?raw'))
      .default as string;
    expect(reports).toContain(
      "s.effectiveness_status === 'PASS'");
    expect(reports).toContain('CAPA / 8D');
    const ncr = (await import('./pages/NcrCapa.tsx?raw'))
      .default as string;
    expect(ncr).toContain("searchParams.get('id')");
  });
});
