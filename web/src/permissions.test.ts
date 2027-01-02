import { describe, expect, it } from 'vitest';
import {
  NAV, can, canBulkImport, canConfigureIntelligence, canManageAlerts,
  canManageBulkImport, canManageGauges, canManageGoldenSamples, canManageGrades,
  canManageHandover, canManageMachines, canManageParts, canManageQrLabels,
  canManageSettings, canManageTemplates, canManageUsers, canPublishTemplates,
  canQrLabels, canRecordProductionChange, canReviewInspections, canViewGrades,
  canViewGoldenSamples, canViewIntelligence, canViewReports, canViewReviewQueue,
  hasRole, homePath, isAdminOnly, isInspectorOnly, navGroupsFor, primaryRoleLabel,
} from './permissions';
import type { User } from './types';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

// Verbatim grants from backend/app/permissions.py ROLES (recommended matrix).
const inspector = mk(['INSPECTOR'], [
  'machines:read', 'parts:read', 'checkpoints:read', 'grades:read',
  'golden_samples:read', 'gauges:read', 'dashboard:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'photos:upload',
  'repeat_defect_warning:read', 'release_gate:read',
  'containment:read', 'containment:create', 'containment:move',
  'ncr:read', 'ncr:update_own',
  'patrol:read', 'patrol:run', 'changeover:read', 'changeover:create',
  'sqm:read', 'iqc:inspect', 'dispatch:read',
  'sqm:read', 'iqc:inspect', 'skills:read', 'skills:check',
]);
const qe = mk(['QUALITY_ENGINEER'], [
  'machines:read', 'parts:read', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'inspections:review', 'review_queue:read',
  'photos:upload', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'quality_alerts:read', 'quality_alerts:manage',
  'machine_health:read', 'machine_health:manage', 'shift_handover:read',
  'shift_handover:manage', 'intelligence:configure',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'release_gate:release', 'fpa_validity:manage',
  'containment:read', 'containment:create', 'containment:move',
  'containment:release',
  'ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify',
  'patrol:read', 'patrol:run', 'patrol:skip',
  'changeover:read', 'changeover:create', 'changeover:clear',
  'sqm:read', 'sqm:manage', 'iqc:receive', 'iqc:inspect',
  'iqc:release', 'sqm:reports', 'sqm:scar_manage',
  'dispatch:read', 'dispatch:verify',
  'skills:read', 'skills:check', 'skills:manage',
  'iqc:release', 'sqm:reports', 'sqm:scar_manage', 'copq:read',
]);
const qm = mk(['QUALITY_MANAGER'], [
  'users:read', 'machines:read', 'parts:read', 'templates:read',
  'templates:manage', 'templates:publish', 'checkpoints:read',
  'grades:read', 'grades:manage', 'golden_samples:read',
  'golden_samples:manage', 'qr_labels:read', 'bulk_import:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'inspections:review',
  'review_queue:read', 'photos:upload', 'reports:read', 'reports:generate',
  'dashboard:read', 'audit:read', 'settings:read', 'quality_alerts:read',
  'quality_alerts:manage', 'machine_health:read', 'machine_health:manage',
  'shift_handover:read', 'shift_handover:manage', 'intelligence:configure',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'release_gate:release', 'fpa_validity:manage',
  'containment:read', 'containment:create', 'containment:move',
  'containment:release',
  'ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify', 'ncr:close',
  'patrol:read', 'patrol:run', 'patrol:skip', 'patrol:config',
  'changeover:read', 'changeover:create', 'changeover:clear',
  'sqm:read', 'sqm:manage', 'sqm:approve_vendor', 'iqc:receive',
  'iqc:inspect', 'iqc:release', 'sqm:reports',
  'sqm:scorecard_config', 'sqm:scar_manage', 'sqm:scar_close',
  'dispatch:read', 'dispatch:verify', 'dispatch:waive',
  'skills:read', 'skills:check', 'skills:manage',
  'copq:read', 'copq:configure',
  'complaints:read', 'complaints:manage', 'debit_note:approve',
]);
const admin = mk(['ADMINISTRATOR'], [
  'users:read', 'users:manage', 'machines:read', 'machines:manage',
  'parts:read', 'parts:manage', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'qr_labels:read', 'qr_labels:manage',
  'bulk_import:read', 'bulk_import:manage', 'inspections:read',
  'review_queue:read', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'settings:read', 'settings:manage', 'notifications:read_all',
  'quality_alerts:read', 'machine_health:read', 'shift_handover:read',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'containment:read', 'ncr:read',
  'patrol:read', 'changeover:read', 'sqm:read', 'sqm:reports',
  'dispatch:read',
  'skills:read',
  'copq:read',
  'complaints:read',
]);
const visible = (u: User) => NAV.filter((n) => n.visible(u)).map((n) => n.to);

describe('permission helpers', () => {
  it('can / hasRole / null-safety', () => {
    expect(can(qe, 'dashboard:read')).toBe(true);
    expect(can(inspector, 'inspections:review')).toBe(false);
    expect(can(null, 'dashboard:read')).toBe(false);
    expect(hasRole(qm, 'QUALITY_MANAGER', 'ADMINISTRATOR')).toBe(true);
    expect(hasRole(null, 'ADMINISTRATOR')).toBe(false);
    expect(isAdminOnly(admin)).toBe(true);
    expect(isAdminOnly(mk(['ADMINISTRATOR', 'QUALITY_MANAGER'], []))).toBe(false);
  });
  it('inspector: dashboard view + own inspections + golden/SOP view + notifications only', () => {
    expect(isInspectorOnly(inspector)).toBe(true);
    expect(isInspectorOnly(qe)).toBe(false);
    expect(visible(inspector)).toEqual(
      ['/dashboard', '/inspections', '/containment', '/ncr', '/patrol', '/changeover', '/suppliers', '/iqc', '/dispatch-gate', '/golden-samples', '/sop-vault', '/notifications']);
    expect(canViewIntelligence(inspector)).toBe(false);
    expect(canViewGrades(inspector)).toBe(false); // grades:read is operational only
    expect(canViewGoldenSamples(inspector)).toBe(true);
    expect(canViewReports(inspector)).toBe(false);
    expect(canViewReviewQueue(inspector)).toBe(false);
    expect(homePath(inspector)).toBe('/dashboard');
  });
  it('QE: view masters/standards, audit view, no users/settings/QR/bulk', () => {
    const v = visible(qe);
    expect(v).toContain('/dashboard'); expect(v).toContain('/reviews');
    expect(v).toContain('/reports'); expect(v).toContain('/audit');
    expect(v).not.toContain('/users'); expect(v).not.toContain('/settings');
    expect(v).not.toContain('/qr-labels'); expect(v).not.toContain('/bulk-import');
    expect(homePath(qe)).toBe('/dashboard');
  });
  it('QM + Admin see every page (Admin review/QI/standards are view-only)', () => {
    expect(visible(qm)).toHaveLength(NAV.length);
    expect(visible(admin)).toHaveLength(NAV.length);
    expect(primaryRoleLabel(admin)).toBe('Administrator');
    expect(primaryRoleLabel(mk(['INSPECTOR', 'QUALITY_ENGINEER'], []))).toBe('Quality Engineer');
  });
  it('sidebar groups: ordered, empty groups omitted, Admin = users/audit/settings', () => {
    const adminGroups = navGroupsFor(admin);
    expect(adminGroups.map((g) => g.label)).toEqual(['Operations', 'Setup', 'Admin']);
    expect(adminGroups[2].items.map((n) => n.to)).toEqual(['/users', '/audit', '/settings']);
    // QE audit view lands in the Admin group; no users/settings there.
    const qeGroups = navGroupsFor(qe);
    expect(qeGroups.map((g) => g.label)).toEqual(['Operations', 'Setup', 'Admin']);
    expect(qeGroups[2].items.map((n) => n.to)).toEqual(['/audit']);
    const insp = navGroupsFor(inspector);
    expect(insp.map((g) => g.label)).toEqual(['Operations', 'Setup']);
    expect(navGroupsFor(null)).toEqual([]);
    for (const u of [inspector, qe, qm, admin]) {
      expect(navGroupsFor(u).flatMap((g) => g.items.map((n) => n.to)).sort())
        .toEqual([...visible(u)].sort());
    }
  });
});

describe('recommended matrix — manage predicates (permission + matrix role)', () => {
  const all = [inspector, qe, qm, admin];
  const row = (fn: (u: User) => boolean) => all.map(fn);
  it('review decide QE/QM only; queue view adds Admin', () => {
    expect(row(canReviewInspections)).toEqual([false, true, true, false]);
    expect(row(canViewReviewQueue)).toEqual([false, true, true, true]);
  });
  it('machines/parts/QR/bulk/users/settings manage Admin only', () => {
    expect(row(canManageMachines)).toEqual([false, false, false, true]);
    expect(row(canManageParts)).toEqual([false, false, false, true]);
    expect(row(canManageQrLabels)).toEqual([false, false, false, true]);
    expect(row(canManageBulkImport)).toEqual([false, false, false, true]);
    expect(row(canManageUsers)).toEqual([false, false, false, true]);
    expect(row(canManageSettings)).toEqual([false, false, false, true]);
    // QM view-only pages for QR/bulk; QE/inspector none.
    expect(row(canQrLabels)).toEqual([false, false, true, true]);
    expect(row(canBulkImport)).toEqual([false, false, true, true]);
  });
  it('templates/grades/golden manage QM only; QE/Admin view', () => {
    expect(row(canManageTemplates)).toEqual([false, false, true, false]);
    expect(row(canPublishTemplates)).toEqual([false, false, true, false]);
    expect(row(canManageGrades)).toEqual([false, false, true, false]);
    expect(row(canManageGoldenSamples)).toEqual([false, false, true, false]);
    expect(row(canViewGrades)).toEqual([false, true, true, true]);
    expect(row(canViewGoldenSamples)).toEqual([true, true, true, true]);
  });
  it('QI act QE/QM only; Admin view; inspector none', () => {
    expect(row(canViewIntelligence)).toEqual([false, true, true, true]);
    expect(row(canManageAlerts)).toEqual([false, true, true, false]);
    expect(row(canManageHandover)).toEqual([false, true, true, false]);
    expect(row(canConfigureIntelligence)).toEqual([false, true, true, false]);
    expect(row(canRecordProductionChange)).toEqual([true, true, true, false]);
  });
  it('gauges manage QE/QM/Admin; reports QE/QM/Admin', () => {
    expect(row(canManageGauges)).toEqual([false, true, true, true]);
    expect(row(canViewReports)).toEqual([false, true, true, true]);
  });
  it('role alone never grants manage UI', () => {
    for (const role of ['INSPECTOR', 'QUALITY_ENGINEER', 'QUALITY_MANAGER', 'ADMINISTRATOR']) {
      const bare = mk([role], []);
      expect(canManageMachines(bare)).toBe(false);
      expect(canManageTemplates(bare)).toBe(false);
      expect(canManageGoldenSamples(bare)).toBe(false);
      expect(canManageQrLabels(bare)).toBe(false);
      expect(canManageBulkImport(bare)).toBe(false);
      expect(canReviewInspections(bare)).toBe(false);
      expect(canManageAlerts(bare)).toBe(false);
    }
  });
  it('legacy over-grants are narrowed by matrix role', () => {
    // Old seed: QE/QM held parts/templates/grades manage, QM machines
    // manage, Admin everything except review. None may surface manage UI
    // outside the matrix cell.
    const legacyQe = mk(['QUALITY_ENGINEER'],
      ['parts:manage', 'templates:manage', 'grades:manage', 'inspections:review']);
    expect(canManageParts(legacyQe)).toBe(false);
    expect(canManageTemplates(legacyQe)).toBe(false);
    expect(canManageGrades(legacyQe)).toBe(false);
    expect(canManageGoldenSamples(legacyQe)).toBe(false);
    expect(canReviewInspections(legacyQe)).toBe(true);
    const legacyQm = mk(['QUALITY_MANAGER'],
      ['machines:manage', 'parts:manage', 'templates:manage', 'templates:publish']);
    expect(canManageMachines(legacyQm)).toBe(false);
    expect(canManageQrLabels(legacyQm)).toBe(false);
    expect(canManageBulkImport(legacyQm)).toBe(false);
    expect(canManageTemplates(legacyQm)).toBe(true);
    expect(canPublishTemplates(legacyQm)).toBe(true);
    const legacyAdmin = mk(['ADMINISTRATOR'], [
      'machines:manage', 'parts:manage', 'templates:manage', 'templates:publish',
      'grades:manage', 'quality_alerts:manage', 'shift_handover:manage',
      'intelligence:configure', 'inspections:create', 'inspections:review',
    ]);
    expect(canManageMachines(legacyAdmin)).toBe(true);
    expect(canManageQrLabels(legacyAdmin)).toBe(true); // legacy bridge
    expect(canManageBulkImport(legacyAdmin)).toBe(true); // legacy bridge
    expect(canManageTemplates(legacyAdmin)).toBe(false);
    expect(canPublishTemplates(legacyAdmin)).toBe(false);
    expect(canManageGrades(legacyAdmin)).toBe(false);
    expect(canManageGoldenSamples(legacyAdmin)).toBe(false);
    expect(canManageAlerts(legacyAdmin)).toBe(false);
    expect(canManageHandover(legacyAdmin)).toBe(false);
    expect(canConfigureIntelligence(legacyAdmin)).toBe(false);
    expect(canRecordProductionChange(legacyAdmin)).toBe(false);
    expect(canReviewInspections(legacyAdmin)).toBe(false); // stray review grant
    expect(canViewReviewQueue(legacyAdmin)).toBe(true); // read-only queue
  });
});
