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

export interface NavItem { to: string; label: string; icon: string; visible: (u: User | null) => boolean; badge?: 'review' | 'notifications'; }

export const NAV: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', icon: 'grid', visible: (u) => can(u, 'dashboard:read') },
  { to: '/reviews', label: 'Quality Review', icon: 'shield', badge: 'review', visible: (u) => can(u, 'inspections:review') },
  { to: '/inspections', label: 'Inspections', icon: 'clipboard', visible: (u) => can(u, 'inspections:read') },
  { to: '/machines', label: 'Machines', icon: 'factory', visible: (u) => can(u, 'machines:read') && !isInspectorOnly(u) },
  { to: '/parts', label: 'Parts', icon: 'box', visible: (u) => can(u, 'parts:read') && !isInspectorOnly(u) },
  { to: '/templates', label: 'Templates & Checkpoints', icon: 'list', visible: (u) => can(u, 'templates:read') },
  { to: '/grades', label: 'Surface Grades', icon: 'layers', visible: (u) => canViewGrades(u) },
  { to: '/reports', label: 'Reports', icon: 'chart', visible: (u) => can(u, 'reports:generate') },
  { to: '/bulk-import', label: 'Bulk Import', icon: 'upload', visible: (u) => canBulkImport(u) },
  { to: '/qr-labels', label: 'QR Labels', icon: 'qr', visible: (u) => canQrLabels(u) },
  { to: '/intelligence', label: 'Quality Intelligence', icon: 'zap', visible: (u) => canViewIntelligence(u) },
  { to: '/users', label: 'Users', icon: 'users', visible: (u) => can(u, 'users:read') },
  { to: '/audit', label: 'Audit Logs', icon: 'scroll', visible: (u) => can(u, 'audit:read') },
  { to: '/settings', label: 'Settings', icon: 'gear', visible: (u) => canAny(u, ['settings:read', 'settings:manage']) },
  { to: '/notifications', label: 'Notifications', icon: 'bell', badge: 'notifications', visible: (u) => !!u },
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

/** Quality Intelligence visibility — same rule for nav and route guard.
 * Backend requires quality_alerts:read (all roles have it); dashboard:read
 * is accepted too so QE/QM/Admin nav never disappears if permissions lag. */
export function canViewIntelligence(user: User | null): boolean {
  return canAny(user, ['quality_alerts:read', 'machine_health:read', 'shift_handover:read', 'dashboard:read']);
}
