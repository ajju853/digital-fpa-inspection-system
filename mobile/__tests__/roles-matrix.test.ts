/**
 * Recommended matrix (Inspector / QE / QM / Administrator) — mobile gates.
 * Fixtures are the verbatim backend grants (backend/app/permissions.py
 * ROLES); legacy over-grants must be narrowed by matrix role, and role
 * alone must never grant a manage/action UI.
 */
import {
  canConfigureIntelligence, canInspect, canManageAlerts, canManageGoldenSamples,
  canManageHandover, canRecordProductionChange, canReview, canReviewFpaRequirement,
  canViewGoldenSamples, canViewIntelligence, canViewReviewQueue, isAdminOnly,
  isInspectorOnly,
} from '../src/lib/roles';

const user = (roles: string[], permissions: string[]): any =>
  ({ id: 'u1', username: 'u', roles, permissions });

const INSPECTOR = user(['INSPECTOR'], [
  'machines:read', 'parts:read', 'checkpoints:read', 'grades:read',
  'golden_samples:read', 'gauges:read', 'dashboard:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'photos:upload',
  'repeat_defect_warning:read',
]);
const QE = user(['QUALITY_ENGINEER'], [
  'machines:read', 'parts:read', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'inspections:review', 'review_queue:read',
  'photos:upload', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'quality_alerts:read', 'quality_alerts:manage',
  'machine_health:read', 'machine_health:manage', 'shift_handover:read',
  'shift_handover:manage', 'intelligence:configure',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
]);
const QM = user(['QUALITY_MANAGER'], [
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
]);
const ADMIN = user(['ADMINISTRATOR'], [
  'users:read', 'users:manage', 'machines:read', 'machines:manage',
  'parts:read', 'parts:manage', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'qr_labels:read', 'qr_labels:manage',
  'bulk_import:read', 'bulk_import:manage', 'inspections:read',
  'review_queue:read', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'settings:read', 'settings:manage', 'notifications:read_all',
  'quality_alerts:read', 'machine_health:read', 'shift_handover:read',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
]);
const ALL = [INSPECTOR, QE, QM, ADMIN];
const row = (fn: (u: any) => boolean) => ALL.map(fn);

describe('mobile matrix gates', () => {
  it('create Inspector/QE/QM, never pure Admin; review decide QE/QM, queue view +Admin', () => {
    expect(row(canInspect)).toEqual([true, true, true, false]);
    expect(row(canReview)).toEqual([false, true, true, false]);
    expect(row(canViewReviewQueue)).toEqual([false, true, true, true]);
    expect(row(canReviewFpaRequirement)).toEqual([false, true, true, false]);
    expect(row(isAdminOnly)).toEqual([false, false, false, true]);
    expect(row(isInspectorOnly)).toEqual([true, false, false, false]);
  });
  it('QI: Inspector none, QE/QM act, Admin view-only (no ack/configure/record)', () => {
    expect(row(canViewIntelligence)).toEqual([false, true, true, true]);
    expect(row(canManageAlerts)).toEqual([false, true, true, false]);
    expect(row(canManageHandover)).toEqual([false, true, true, false]);
    expect(row(canConfigureIntelligence)).toEqual([false, true, true, false]);
    expect(row(canRecordProductionChange)).toEqual([true, true, true, false]);
  });
  it('golden: all view (overlay), QM-only manage', () => {
    expect(row(canViewGoldenSamples)).toEqual([true, true, true, true]);
    expect(row(canManageGoldenSamples)).toEqual([false, false, true, false]);
  });
  it('role alone never grants action UI; null-safe', () => {
    for (const role of ['INSPECTOR', 'QUALITY_ENGINEER', 'QUALITY_MANAGER', 'ADMINISTRATOR']) {
      const bare = user([role], []);
      expect(canReview(bare)).toBe(false);
      expect(canManageAlerts(bare)).toBe(false);
      expect(canManageHandover(bare)).toBe(false);
      expect(canConfigureIntelligence(bare)).toBe(false);
      expect(canManageGoldenSamples(bare)).toBe(false);
      expect(canInspect(bare)).toBe(false);
    }
    for (const u of [null, undefined]) {
      expect(canReview(u as any)).toBe(false);
      expect(canViewIntelligence(u as any)).toBe(false);
      expect(canViewReviewQueue(u as any)).toBe(false);
    }
  });
  it('legacy over-grants narrowed: stray Admin perms unlock nothing', () => {
    const legacyAdmin = user(['ADMINISTRATOR'], [
      'inspections:create', 'inspections:review', 'quality_alerts:manage',
      'shift_handover:manage', 'intelligence:configure', 'parts:manage',
      'quality_alerts:read', 'shift_handover:read', 'machine_health:read',
    ]);
    expect(canInspect(legacyAdmin)).toBe(false);
    expect(canReview(legacyAdmin)).toBe(false);
    expect(canViewReviewQueue(legacyAdmin)).toBe(true); // read-only
    expect(canViewIntelligence(legacyAdmin)).toBe(true); // read-only
    expect(canManageAlerts(legacyAdmin)).toBe(false);
    expect(canManageHandover(legacyAdmin)).toBe(false);
    expect(canConfigureIntelligence(legacyAdmin)).toBe(false);
    expect(canRecordProductionChange(legacyAdmin)).toBe(false);
    expect(canManageGoldenSamples(legacyAdmin)).toBe(false);
    // Inspector legacy QI reads never open the hub.
    const legacyInspector = user(['INSPECTOR'], [
      'quality_alerts:read', 'machine_health:read', 'shift_handover:read',
      'inspections:create',
    ]);
    expect(canViewIntelligence(legacyInspector)).toBe(false);
    expect(canInspect(legacyInspector)).toBe(true);
  });
  it('multi-role QE+Admin acts through QE permissions', () => {
    const both = user(['ADMINISTRATOR', 'QUALITY_ENGINEER'],
      ['inspections:review', 'inspections:create', 'quality_alerts:manage']);
    expect(isAdminOnly(both)).toBe(false);
    expect(canReview(both)).toBe(true);
    expect(canInspect(both)).toBe(true);
    expect(canManageAlerts(both)).toBe(true);
  });
});
