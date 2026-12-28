import type { User } from './types';

// UI visibility mirrors docs/UI-ROLE-MATRIX.md. Backend RBAC is the source of
// truth; hiding here is UX only — every rule is also enforced by the API.

export const ROLE_LABELS: Record<string, string> = {
  INSPECTOR: 'Inspector',
  QUALITY_ENGINEER: 'Quality Engineer',
  QUALITY_MANAGER: 'Quality Manager',
  ADMINISTRATOR: 'Administrator',
};

export function hasRole(user: User | null, ...roles: string[]): boolean {
  return !!user && roles.some((r) => user.roles.includes(r));
}
export function can(user: User | null, permission: string): boolean {
  return !!user && user.permissions.includes(permission);
}
export function canAny(user: User | null, permissions: string[]): boolean {
  return !!user && permissions.some((p) => user.permissions.includes(p));
}
/** Inspector-only accounts get the restricted web view (own inspections + notifications). */
export function isInspectorOnly(user: User | null): boolean {
  return !!user && user.roles.length > 0 && user.roles.every((r) => r === 'INSPECTOR');
}
export function primaryRoleLabel(user: User | null): string {
  if (!user || user.roles.length === 0) return '—';
  const order = ['ADMINISTRATOR', 'QUALITY_MANAGER', 'QUALITY_ENGINEER', 'INSPECTOR'];
  const top = order.find((r) => user.roles.includes(r)) ?? user.roles[0];
  return ROLE_LABELS[top] ?? top;
}

export type NavGroup = 'Operations' | 'Setup' | 'Admin';
export const NAV_GROUPS: NavGroup[] = ['Operations', 'Setup', 'Admin'];

export interface NavItem { to: string; label: string; icon: string; group: NavGroup; visible: (u: User | null) => boolean; badge?: 'review' | 'notifications'; }

/**
 * Sidebar sections in display order. Visibility rules are exactly the
 * per-item `visible` predicates — grouping changes presentation only, and
 * empty groups (e.g. Admin for a Quality Engineer) are omitted.
 */
export function navGroupsFor(user: User | null): { label: NavGroup; items: NavItem[] }[] {
  return NAV_GROUPS
    .map((label) => ({ label, items: NAV.filter((n) => n.group === label && n.visible(user)) }))
    .filter((g) => g.items.length > 0);
}

export const NAV: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', icon: 'dashboard', group: 'Operations', visible: (u) => can(u, 'dashboard:read') },
  { to: '/tv', label: 'Shop Floor TV', icon: 'tv', group: 'Operations', visible: (u) => !!u && !isInspectorOnly(u) },
  { to: '/reviews', label: 'Quality Review', icon: 'review', group: 'Operations', badge: 'review', visible: (u) => can(u, 'inspections:review') },
  { to: '/inspections', label: 'Inspections', icon: 'inspections', group: 'Operations', visible: (u) => can(u, 'inspections:read') },
  { to: '/machines', label: 'Machines', icon: 'machine', group: 'Setup', visible: (u) => can(u, 'machines:read') && !isInspectorOnly(u) },
  { to: '/parts', label: 'Parts', icon: 'part', group: 'Setup', visible: (u) => can(u, 'parts:read') && !isInspectorOnly(u) },
  { to: '/golden-samples', label: 'Golden Samples', icon: 'goldenSample', group: 'Setup', visible: (u) => canViewGoldenSamples(u) },
  { to: '/templates', label: 'Templates & Checkpoints', icon: 'template', group: 'Setup', visible: (u) => can(u, 'templates:read') },
  { to: '/grades', label: 'Surface Grades', icon: 'grade', group: 'Setup', visible: (u) => canViewGrades(u) },
  { to: '/reports', label: 'Reports', icon: 'report', group: 'Operations', visible: (u) => can(u, 'reports:generate') },
  { to: '/bulk-import', label: 'Bulk Import', icon: 'upload', group: 'Setup', visible: (u) => canBulkImport(u) },
  { to: '/qr-labels', label: 'QR Labels', icon: 'qr', group: 'Setup', visible: (u) => canQrLabels(u) },
  { to: '/gauges', label: 'Gauge Calibration', icon: 'gauge', group: 'Setup', visible: (u) => canViewGauges(u) },
  { to: '/intelligence', label: 'Quality Intelligence', icon: 'intelligence', group: 'Operations', visible: (u) => canViewIntelligence(u) },
  { to: '/users', label: 'Users', icon: 'users', group: 'Admin', visible: (u) => can(u, 'users:read') },
  { to: '/audit', label: 'Audit Logs', icon: 'audit', group: 'Admin', visible: (u) => can(u, 'audit:read') },
  { to: '/settings', label: 'Settings', icon: 'settings', group: 'Admin', visible: (u) => canAny(u, ['settings:read', 'settings:manage']) },
  { to: '/notifications', label: 'Notifications', icon: 'alerts', group: 'Operations', badge: 'notifications', visible: (u) => !!u },
];

export function homePath(user: User | null): string {
  if (can(user, 'dashboard:read')) return '/dashboard';
  if (can(user, 'inspections:read')) return '/inspections';
  return '/notifications';
}

/** Grades page visibility — same rule for nav and route guard. */
export function canViewGrades(user: User | null): boolean {
  return can(user, 'grades:manage')
    || hasRole(user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER', 'ADMINISTRATOR');
}

/** Bulk Import visibility — any per-entity manage permission; the page then
 * only offers the entities that permission covers. Same rule nav + guard. */
export function canBulkImport(user: User | null): boolean {
  return canAny(user, ['machines:manage', 'parts:manage', 'templates:manage']);
}

/** QR Labels visibility — printing/regenerating machine QR labels. */
export function canQrLabels(user: User | null): boolean {
  return can(user, 'machines:manage');
}

/** Gauge Calibration visibility — gauges:read (all roles) but the web
 * portal page is for QE/QM/Admin; inspectors select gauges in mobile.
 * Role fallback mirrors canViewGrades so nav never disappears if a
 * permission grant lags; the backend enforces gauges:read/manage. */
export function canViewGauges(user: User | null): boolean {
  return (can(user, 'gauges:read') && !isInspectorOnly(user))
    || hasRole(user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER', 'ADMINISTRATOR');
}

/** Quality Intelligence visibility — same rule for nav and route guard.
 * Inspector-only accounts are excluded (role matrix: QI is QE/QM/Admin;
 * inspectors keep quality_alerts:read on the API only for the
 * repeat-defect warning during inspection creation, like Machines/Parts
 * read). dashboard:read is accepted too so QE/QM/Admin nav never
 * disappears if permissions lag. */
export function canViewIntelligence(user: User | null): boolean {
  return !isInspectorOnly(user)
    && canAny(user, ['quality_alerts:read', 'machine_health:read', 'shift_handover:read', 'dashboard:read']);
}

/** Golden Samples visibility — QE/QM manage master photos (backend enforces
 * that role gate for create/edit/approve/supersede); Administrator may view
 * the effective reference read-only, like Grades. Inspectors use the mobile
 * overlay, not this management page. */
export function canViewGoldenSamples(user: User | null): boolean {
  return hasRole(user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER', 'ADMINISTRATOR');
}
