import type { User } from './types';

// UI visibility mirrors the recommended role matrix (Inspector / QE / QM /
// Administrator). Backend RBAC is the source of truth; hiding here is UX
// only — every rule is also enforced by the API.
//
// Predicate rules:
// - VIEW predicates are permission-based, with a role fallback only where
//   the matrix grants that role read-only access (safe: it can only reveal
//   a read-only page, never an action).
// - MANAGE predicates are NEVER granted by role alone: they require the
//   manage permission AND a matrix role allowed to manage. The role half
//   narrows legacy over-grants (e.g. QE/QM still holding parts:manage or
//   templates:manage from the old seed) until the backend's granular
//   grants (grades:read, golden_samples:*, qr_labels:*, bulk_import:*,
//   review_queue:read) are the only ones in circulation. Where a granular
//   permission may not exist yet, the legacy permission it replaces is
//   accepted as a bridge — still permission + matrix role, never role
//   alone.

export const ROLE_LABELS: Record<string, string> = {
  INSPECTOR: 'Inspector',
  QUALITY_ENGINEER: 'Quality Engineer',
  QUALITY_MANAGER: 'Quality Manager',
  ADMINISTRATOR: 'Administrator',
};

const QE = 'QUALITY_ENGINEER';
const QM = 'QUALITY_MANAGER';
const ADMIN = 'ADMINISTRATOR';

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
/** Pure Administrator (no Inspector/QE/QM role): system management only —
 * never creates or reviews inspections, never acks/configures QI. A user
 * who also holds QE/QM acts through that role's permissions. */
export function isAdminOnly(user: User | null): boolean {
  return hasRole(user, ADMIN) && !hasRole(user, 'INSPECTOR', QE, QM);
}
export function primaryRoleLabel(user: User | null): string {
  if (!user || user.roles.length === 0) return '—';
  const order = [ADMIN, QM, QE, 'INSPECTOR'];
  const top = order.find((r) => user.roles.includes(r)) ?? user.roles[0];
  return ROLE_LABELS[top] ?? top;
}

/* ---------------- Review queue: Inspector No, QE/QM decide, Admin view ---------------- */

/** Approve / reject-confirm / request-revision buttons. QE/QM only; a pure
 * Administrator never sees decision actions, even with a stray
 * inspections:review grant. */
export function canReviewInspections(user: User | null): boolean {
  return can(user, 'inspections:review') && hasRole(user, QE, QM);
}
/** Queue page visibility: reviewers, plus Administrator read-only
 * (review_queue:read when the backend grants it; Admin role fallback is
 * view-only and safe). Inspectors never see the queue. */
export function canViewReviewQueue(user: User | null): boolean {
  return canReviewInspections(user)
    || (can(user, 'review_queue:read') && !isInspectorOnly(user))
    || isAdminOnly(user);
}

/* ---------------- Masters: Machines/Parts Admin manage, QE/QM view ---------------- */

export function canManageMachines(user: User | null): boolean {
  return can(user, 'machines:manage') && hasRole(user, ADMIN);
}
export function canManageParts(user: User | null): boolean {
  return can(user, 'parts:manage') && hasRole(user, ADMIN);
}

/* ---------------- QR Labels: Inspector/QE No, QM view, Admin manage ---------------- */

/** Generate / regenerate / single-label PDF actions. Admin only;
 * qr_labels:manage, bridged by legacy machines:manage. QM's legacy
 * machines:manage must NOT surface generate buttons. */
export function canManageQrLabels(user: User | null): boolean {
  return hasRole(user, ADMIN)
    && canAny(user, ['qr_labels:manage', 'machines:manage']);
}
/** Page visibility (nav + route guard): QM read-only + Admin. */
export function canQrLabels(user: User | null): boolean {
  return (canAny(user, ['qr_labels:read', 'qr_labels:manage']) && !isInspectorOnly(user))
    || hasRole(user, QM, ADMIN);
}

/* ---------------- Bulk Import: Inspector/QE No, QM view/history, Admin upload ---------------- */

/** Upload/validate/commit for one entity. Admin only; bulk_import:manage
 * covers every entity, bridged per-entity by the legacy manage grant.
 * QE/QM legacy entity-manage grants must NOT surface upload UI. */
export function canManageBulkEntity(user: User | null, entityPermission: string): boolean {
  return hasRole(user, ADMIN)
    && (can(user, 'bulk_import:manage') || can(user, entityPermission));
}
export function canManageBulkImport(user: User | null): boolean {
  return hasRole(user, ADMIN)
    && canAny(user, ['bulk_import:manage', 'machines:manage', 'parts:manage', 'templates:manage']);
}
/** Page visibility (nav + route guard): QM read-only history + Admin. */
export function canBulkImport(user: User | null): boolean {
  return (canAny(user, ['bulk_import:read', 'bulk_import:manage']) && !isInspectorOnly(user))
    || hasRole(user, QM, ADMIN);
}

/* ---------------- Templates/Grades/Golden: QM manage, QE/Admin view ---------------- */

/** Draft/edit checkpoints + rules. QM only (QE/Admin view-only). */
export function canManageTemplates(user: User | null): boolean {
  return can(user, 'templates:manage') && hasRole(user, QM);
}
/** Publish/retire. QM only — Admin no longer publishes. */
export function canPublishTemplates(user: User | null): boolean {
  return can(user, 'templates:publish') && hasRole(user, QM);
}
/** Grades page visibility — QE view, QM manage, Admin view. Inspector No. */
export function canViewGrades(user: User | null): boolean {
  return (canAny(user, ['grades:read', 'grades:manage']) && !isInspectorOnly(user))
    || hasRole(user, QE, QM, ADMIN);
}
/** Edit grade / add-remove reference photos. QM only. */
export function canManageGrades(user: User | null): boolean {
  return can(user, 'grades:manage') && hasRole(user, QM);
}
/** Golden Samples page: Inspector/QE/Admin view, QM manage. Inspector
 * view arrives with golden_samples:read (no role fallback for Inspector,
 * so draft history is never exposed before the backend grant/filter). */
export function canViewGoldenSamples(user: User | null): boolean {
  return canAny(user, ['golden_samples:read', 'golden_samples:manage'])
    || hasRole(user, QE, QM, ADMIN);
}
/** Upload/edit/approve/supersede master photos. QM only;
 * golden_samples:manage, bridged by legacy parts:manage. */
export function canManageGoldenSamples(user: User | null): boolean {
  return hasRole(user, QM)
    && canAny(user, ['golden_samples:manage', 'parts:manage']);
}

/* ---------------- Gauges: Inspector No (web), QE/QM/Admin manage ---------------- */

export function canViewGauges(user: User | null): boolean {
  return (can(user, 'gauges:read') && !isInspectorOnly(user))
    || hasRole(user, QE, QM, ADMIN);
}
/** Register/edit/renew/certificates. QE manage is allowed by the matrix. */
export function canManageGauges(user: User | null): boolean {
  return can(user, 'gauges:manage') && hasRole(user, QE, QM, ADMIN);
}

/* ---------------- Quality Intelligence: Inspector No, QE/QM act, Admin view ---------------- */

export function canViewIntelligence(user: User | null): boolean {
  return !isInspectorOnly(user)
    && (canAny(user, ['quality_alerts:read', 'machine_health:read', 'shift_handover:read', 'dashboard:read'])
      || hasRole(user, QE, QM, ADMIN));
}
/** Alert acknowledge/escalate/resolve/close + run detection. QE/QM only —
 * Admin sees the page read-only with no ack buttons. */
export function canManageAlerts(user: User | null): boolean {
  return can(user, 'quality_alerts:manage') && hasRole(user, QE, QM);
}
/** Handover generate + outgoing/incoming ack. QE/QM only. */
export function canManageHandover(user: User | null): boolean {
  return can(user, 'shift_handover:manage') && hasRole(user, QE, QM);
}
/** Trigger-rule / threshold configuration. QE/QM only. */
export function canConfigureIntelligence(user: User | null): boolean {
  return canAny(user, ['intelligence:configure', 'quality_alerts:manage'])
    && hasRole(user, QE, QM);
}
/** Record a production (4M) change: inspection creators, never pure Admin. */
export function canRecordProductionChange(user: User | null): boolean {
  return can(user, 'inspections:create') && !isAdminOnly(user);
}

/* ---------------- Reports / Users / Audit / Settings ---------------- */

/** Reports page + generate: QE/QM/Admin. Inspector reports:read (legacy)
 * must not surface the page. */
export function canViewReports(user: User | null): boolean {
  return can(user, 'reports:generate') && hasRole(user, QE, QM, ADMIN);
}
export function canManageUsers(user: User | null): boolean {
  return can(user, 'users:manage') && hasRole(user, ADMIN);
}
export function canManageSettings(user: User | null): boolean {
  return can(user, 'settings:manage') && hasRole(user, ADMIN);
}

/* ---------------- Navigation ---------------- */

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
  { to: '/reviews', label: 'Quality Review', icon: 'review', group: 'Operations', badge: 'review', visible: (u) => canViewReviewQueue(u) },
  { to: '/inspections', label: 'Inspections', icon: 'inspections', group: 'Operations', visible: (u) => can(u, 'inspections:read') },
  { to: '/machines', label: 'Machines', icon: 'machine', group: 'Setup', visible: (u) => can(u, 'machines:read') && !isInspectorOnly(u) },
  { to: '/parts', label: 'Parts', icon: 'part', group: 'Setup', visible: (u) => can(u, 'parts:read') && !isInspectorOnly(u) },
  { to: '/golden-samples', label: 'Golden Samples', icon: 'goldenSample', group: 'Setup', visible: (u) => canViewGoldenSamples(u) },
  { to: '/templates', label: 'Templates & Checkpoints', icon: 'template', group: 'Setup', visible: (u) => can(u, 'templates:read') && !isInspectorOnly(u) },
  { to: '/grades', label: 'Surface Grades', icon: 'grade', group: 'Setup', visible: (u) => canViewGrades(u) },
  { to: '/reports', label: 'Reports', icon: 'report', group: 'Operations', visible: (u) => canViewReports(u) },
  { to: '/bulk-import', label: 'Bulk Import', icon: 'upload', group: 'Setup', visible: (u) => canBulkImport(u) },
  { to: '/qr-labels', label: 'QR Labels', icon: 'qr', group: 'Setup', visible: (u) => canQrLabels(u) },
  { to: '/gauges', label: 'Gauge Calibration', icon: 'gauge', group: 'Setup', visible: (u) => canViewGauges(u) },
  { to: '/intelligence', label: 'Quality Intelligence', icon: 'intelligence', group: 'Operations', visible: (u) => canViewIntelligence(u) },
  { to: '/users', label: 'Users', icon: 'users', group: 'Admin', visible: (u) => can(u, 'users:read') && !isInspectorOnly(u) },
  { to: '/audit', label: 'Audit Logs', icon: 'audit', group: 'Admin', visible: (u) => can(u, 'audit:read') && !isInspectorOnly(u) },
  { to: '/settings', label: 'Settings', icon: 'settings', group: 'Admin', visible: (u) => canAny(u, ['settings:read', 'settings:manage']) && !isInspectorOnly(u) },
  { to: '/notifications', label: 'Notifications', icon: 'alerts', group: 'Operations', badge: 'notifications', visible: (u) => !!u },
];

export function homePath(user: User | null): string {
  if (can(user, 'dashboard:read')) return '/dashboard';
  if (can(user, 'inspections:read')) return '/inspections';
  return '/notifications';
}
