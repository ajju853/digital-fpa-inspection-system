import { describe, expect, it } from 'vitest';
import appSrc from './App.tsx?raw';
import { NAV, canViewSopVault, homePath, navGroupsFor } from './permissions';
import { notificationIcon, notificationTarget } from './notifications';
import { createdFromFromSearchParams } from './listFilters';
import { ICON_NAMES } from './ui';
import type { User } from './types';

/* Slice C E2E audit: web routes/guards/RBAC UI + TV (code-level; no
 * live browser in this slice). Seeded permission sets mirror
 * backend/app/permissions.py ROLES. */

const mk = (roles: string[], permissions: string[]): User => ({
  id: 'u1', username: 'u', email: 'u@x', full_name: 'U', is_active: true,
  roles, permissions, must_change_password: false,
} as User);

const INSPECTOR = mk(['INSPECTOR'], [
  'machines:read', 'parts:read', 'checkpoints:read', 'grades:read',
  'golden_samples:read', 'gauges:read', 'dashboard:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'photos:upload',
  'release_gate:read', 'containment:read', 'containment:create',
  'containment:move', 'ncr:read', 'ncr:update_own', 'patrol:read',
  'patrol:run', 'changeover:read', 'changeover:create', 'sqm:read',
  'iqc:inspect', 'ai:use',
]);
const QE = mk(['QUALITY_ENGINEER'], [
  'machines:read', 'parts:read', 'templates:read', 'grades:read',
  'golden_samples:read', 'inspections:create', 'inspections:read',
  'inspections:review', 'review_queue:read', 'reports:generate',
  'dashboard:read', 'audit:read', 'quality_alerts:read', 'gauges:read',
  'gauges:manage', 'containment:read', 'ncr:read', 'patrol:read',
  'changeover:read', 'sqm:read', 'sqm:reports', 'ai:use',
]);
const QM = mk(['QUALITY_MANAGER'], [
  ...QE.permissions, 'users:read', 'settings:read', 'qr_labels:read',
  'bulk_import:read', 'templates:manage', 'templates:publish',
  'grades:manage', 'golden_samples:manage', 'ncr:close', 'ai:admin',
]);
const ADMIN = mk(['ADMINISTRATOR'], [
  'users:read', 'users:manage', 'machines:read', 'machines:manage',
  'parts:read', 'parts:manage', 'templates:read', 'grades:read',
  'golden_samples:read', 'qr_labels:read', 'qr_labels:manage',
  'bulk_import:read', 'bulk_import:manage', 'inspections:read',
  'review_queue:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'settings:read', 'settings:manage', 'gauges:read',
  'gauges:manage', 'containment:read', 'ncr:read', 'patrol:read',
  'changeover:read', 'sqm:read', 'sqm:reports', 'ai:use', 'ai:admin',
]);
const STORE = mk(['STORE_RECEIVER'], [
  'sqm:read', 'iqc:receive', 'iqc:release', 'parts:read', 'ai:use',
]);
const ALL = [INSPECTOR, QE, QM, ADMIN, STORE];

describe('SOP Vault reachability (guard admitted roles the nav hid)', () => {
  it('every seeded role can view it and sees it in nav (sidebar + cmdk)', () => {
    for (const u of ALL) {
      expect(canViewSopVault(u), u.roles[0]).toBe(true);
      const visible = navGroupsFor(u).flatMap((g) => g.items.map((i) => i.to));
      expect(visible, u.roles[0]).toContain('/sop-vault');
    }
    expect(canViewSopVault(null)).toBe(false);
    expect(canViewSopVault(mk([], []))).toBe(false);
  });
  it('route guard and nav share the one predicate; no duplicate foot link', () => {
    expect(appSrc).toContain('allow={(u) => canViewSopVault(u)}><SopVault />');
    expect(appSrc.match(/to="\/sop-vault"/g)).toBeNull();
    const item = NAV.find((n) => n.to === '/sop-vault')!;
    expect(item.visible(INSPECTOR)).toBe(true);
    expect(ICON_NAMES).toContain(item.icon);
  });
});

describe('notification deep-links + icons', () => {
  const n = (entity_type: string | null, entity_id: string | null = 'id-1') =>
    ({ entity_type, entity_id });
  it('links each backend entity type to its page for entitled roles', () => {
    expect(notificationTarget(n('inspection'), INSPECTOR)).toBe('/inspections/id-1');
    expect(notificationTarget(n('ncr_record'), QE)).toBe('/ncr?id=id-1');
    expect(notificationTarget(n('quarantine_record'), INSPECTOR)).toBe('/containment');
    expect(notificationTarget(n('changeover_clearance'), QE)).toBe('/changeover');
    expect(notificationTarget(n('patrol_schedule'), INSPECTOR)).toBe('/patrol');
    expect(notificationTarget(n('gauge'), QE)).toBe('/gauges');
    expect(notificationTarget(n('report_export'), QM)).toBe('/reports');
    expect(notificationTarget(n('fpa_requirement'), QE)).toBe('/intelligence');
    expect(notificationTarget(n('user'), ADMIN)).toBe('/users');
    expect(notificationTarget(n('material_batch'), STORE)).toBe('/iqc');
    expect(notificationTarget(n('supplier_scorecard'), QM)).toBe('/suppliers/reports');
    expect(notificationTarget(n('supplier'), STORE)).toBe('/suppliers');
  });
  it('never links a role to a page its guard would refuse', () => {
    expect(notificationTarget(n('gauge'), INSPECTOR)).toBeNull();
    expect(notificationTarget(n('report_export'), INSPECTOR)).toBeNull();
    expect(notificationTarget(n('user'), QE)).toBeNull();
    expect(notificationTarget(n('inspection'), STORE)).toBeNull();
    expect(notificationTarget(n('ncr_record'), STORE)).toBeNull();
    expect(notificationTarget(n(null), QE)).toBeNull();
    expect(notificationTarget(n('unknown_thing'), QE)).toBeNull();
    expect(notificationTarget(n('inspection'), null)).toBeNull();
  });
  it('every notification icon is a registered glyph (no dashboard fallback)', () => {
    const types = [
      'INSPECTION_APPROVED', 'INSPECTION_REJECTED', 'INSPECTION_SUBMITTED',
      'INSPECTION_CLOSED', 'REVIEW_REQUESTED', 'REVIEW_COMMENT',
      'REVIEW_UPDATED', 'CORRECTION_REQUESTED', 'ESCALATION',
      'REVISION_REQUESTED', 'NCR_CREATED', 'NCR_ASSIGNED', 'NCR_CLOSED',
      'NCR_SEVERITY_ESCALATED', 'CAPA_ACTION_ASSIGNED', 'CAPA_ACTION_VERIFIED',
      'QUARANTINE_CREATED', 'CHANGEOVER_CREATED', 'CHANGEOVER_CLEARED',
      'CHANGEOVER_BLOCKED', 'FPA_REQUIREMENT_CREATED',
      'GAUGE_CALIBRATION_EXPIRED', 'GAUGE_CALIBRATION_DUE', 'REPORT_READY',
      'PRIVILEGED_ROLE_GRANTED', 'SCAR_ISSUED', 'SCAR_ASSIGNED',
      'SCAR_OVERDUE', 'SCAR_REOPENED', 'SCAR_EFFECTIVENESS_MONITORING',
      'SCAR_EFFECTIVENESS_VERIFIED', 'PATROL_MISSED', 'SOMETHING_NEW',
    ];
    for (const t of types) expect(ICON_NAMES, t).toContain(notificationIcon(t)[0]);
  });
});

describe('inspections created_from URL window', () => {
  it('keeps a valid ISO window, drops garbage instead of 422-ing', () => {
    expect(createdFromFromSearchParams(
      new URLSearchParams('created_from=2026-12-31T00:00:00%2B05:30')))
      .toBe('2026-12-31T00:00:00+05:30');
    expect(createdFromFromSearchParams(
      new URLSearchParams('created_from=not-a-date'))).toBe('');
    expect(createdFromFromSearchParams(new URLSearchParams(''))).toBe('');
  });
});

describe('route / nav / title consistency + role homes', () => {
  const routes = [...appSrc.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1]);
  it('every nav target is routed and titled (TV is outside the shell)', () => {
    for (const item of NAV) {
      expect(routes, item.to).toContain(item.to);
      if (item.to !== '/tv') expect(appSrc, item.to).toContain(`['${item.to}',`);
    }
  });
  it('every shell route is Guard-wrapped; /tv and /login stay open', () => {
    for (const line of appSrc.split('\n').filter((l) => l.includes('<Route path="/'))) {
      if (/path="\/(login|tv)?"/.test(line) || line.includes('path="*"')) continue;
      expect(line).toContain('<Guard');
    }
    expect(routes).toContain('/tv');
    expect(routes).toContain('*');
  });
  it('homePath lands each seeded role on a page it can open', () => {
    expect(homePath(INSPECTOR)).toBe('/dashboard');
    expect(homePath(QE)).toBe('/dashboard');
    expect(homePath(QM)).toBe('/dashboard');
    expect(homePath(ADMIN)).toBe('/dashboard');
    expect(homePath(STORE)).toBe('/suppliers');
    expect(homePath(mk([], []))).toBe('/notifications');
  });
  it('store receiver nav stays receiving-scoped (+ SOP read)', () => {
    const visible = NAV.filter((i) => i.visible(STORE)).map((i) => i.to);
    expect(visible).toEqual(['/suppliers', '/iqc', '/sop-vault', '/notifications']);
  });
});
