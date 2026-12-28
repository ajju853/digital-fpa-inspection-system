import { describe, expect, it } from 'vitest';
import { NAV, can, canViewIntelligence, hasRole, homePath, isInspectorOnly, navGroupsFor, primaryRoleLabel } from './permissions';
import type { User } from './types';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});
// Real seeded Inspector permissions include quality_alerts:read etc. for
// the repeat-defect warning — that must not surface the QI page/nav.
const inspector = mk(['INSPECTOR'], ['machines:read', 'parts:read', 'inspections:read', 'reports:read', 'quality_alerts:read', 'machine_health:read', 'shift_handover:read', 'gauges:read']);
const qe = mk(['QUALITY_ENGINEER'], ['dashboard:read', 'inspections:review', 'inspections:read', 'machines:read', 'parts:read', 'parts:manage', 'templates:read', 'templates:manage', 'grades:manage', 'reports:read', 'reports:generate']);
const qm = mk(['QUALITY_MANAGER'], [...qe.permissions, 'templates:publish', 'machines:manage', 'users:read', 'audit:read', 'settings:read']);
const admin = mk(['ADMINISTRATOR'], [...qm.permissions, 'users:manage', 'settings:manage']);
const visible = (u: User) => NAV.filter((n) => n.visible(u)).map((n) => n.to);

describe('permission helpers', () => {
  it('can / hasRole / null-safety', () => {
    expect(can(qe, 'dashboard:read')).toBe(true);
    expect(can(inspector, 'dashboard:read')).toBe(false);
    expect(can(null, 'dashboard:read')).toBe(false);
    expect(hasRole(qm, 'QUALITY_MANAGER', 'ADMINISTRATOR')).toBe(true);
    expect(hasRole(null, 'ADMINISTRATOR')).toBe(false);
  });
  it('inspector-only sees own inspections + notifications only', () => {
    expect(isInspectorOnly(inspector)).toBe(true);
    expect(isInspectorOnly(qe)).toBe(false);
    expect(visible(inspector)).toEqual(['/inspections', '/notifications']);
    expect(canViewIntelligence(inspector)).toBe(false);
    expect(homePath(inspector)).toBe('/inspections');
  });
  it('QE: no users/audit/settings, no publish', () => {
    const v = visible(qe);
    expect(v).toContain('/dashboard'); expect(v).toContain('/reviews'); expect(v).toContain('/reports');
    expect(v).not.toContain('/users'); expect(v).not.toContain('/audit'); expect(v).not.toContain('/settings');
    expect(can(qe, 'templates:publish')).toBe(false);
    expect(homePath(qe)).toBe('/dashboard');
  });
  it('QM adds users(read)/audit/settings(read) + publish; Admin sees all', () => {
    expect(visible(qm)).toEqual(expect.arrayContaining(['/users', '/audit', '/settings']));
    expect(can(qm, 'users:manage')).toBe(false);
    expect(visible(admin)).toHaveLength(NAV.length);
    expect(primaryRoleLabel(admin)).toBe('Administrator');
    expect(primaryRoleLabel(mk(['INSPECTOR', 'QUALITY_ENGINEER'], []))).toBe('Quality Engineer');
  });
  it('sidebar groups: ordered, empty groups omitted, Admin = users/audit/settings', () => {
    const adminGroups = navGroupsFor(admin);
    expect(adminGroups.map((g) => g.label)).toEqual(['Operations', 'Setup', 'Admin']);
    expect(adminGroups[2].items.map((n) => n.to)).toEqual(['/users', '/audit', '/settings']);
    // QE has no Admin items — the whole group disappears, no empty heading.
    expect(navGroupsFor(qe).map((g) => g.label)).toEqual(['Operations', 'Setup']);
    // Inspector: single Operations group.
    const insp = navGroupsFor(inspector);
    expect(insp.map((g) => g.label)).toEqual(['Operations']);
    expect(insp[0].items.map((n) => n.to)).toEqual(['/inspections', '/notifications']);
    expect(navGroupsFor(null)).toEqual([]);
    // Grouping never adds/removes items vs the flat visibility list.
    for (const u of [inspector, qe, qm, admin]) {
      expect(navGroupsFor(u).flatMap((g) => g.items.map((n) => n.to)).sort())
        .toEqual([...visible(u)].sort());
    }
  });
});
