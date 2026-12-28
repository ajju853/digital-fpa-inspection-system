/**
 * Role visibility (recommended matrix: Inspector / QE / QM / Administrator)
 * — pure logic, unit-tested. Backend RBAC is the source of truth; this only
 * decides what mobile shows.
 *
 * Predicate rules mirror web/src/permissions.ts:
 * - VIEW predicates are permission-based, with a role fallback only where
 *   the matrix grants that role read-only access.
 * - MANAGE predicates are NEVER granted by role alone: permission AND a
 *   matrix role allowed to manage (the role half narrows legacy
 *   over-grants, e.g. a pure Administrator still holding
 *   quality_alerts:manage from the old all-permissions seed).
 * Separation of duties: a pure Administrator never creates or reviews
 * inspections and never acks/configures Quality Intelligence — Admin
 * views the review queue and QI read-only. A user who also holds QE/QM
 * acts through that role's permissions.
 */
import { User } from './types';

const INSPECT_ROLES = ['INSPECTOR', 'QUALITY_ENGINEER', 'QUALITY_MANAGER'];
const QE = 'QUALITY_ENGINEER';
const QM = 'QUALITY_MANAGER';
const ADMIN = 'ADMINISTRATOR';

export const hasRole = (u: User | null | undefined, role: string) =>
  (u?.roles ?? []).some((r) => r.toUpperCase() === role);
export const hasAnyRole = (u: User | null | undefined, roles: string[]) =>
  roles.some((r) => hasRole(u, r));
export const can = (u: User | null | undefined, permission: string) =>
  (u?.permissions ?? []).includes(permission);
export const canAny = (u: User | null | undefined, permissions: string[]) =>
  permissions.some((p) => can(u, p));
export const isAdminOnly = (u: User | null | undefined) =>
  hasRole(u, ADMIN) && !INSPECT_ROLES.some((r) => hasRole(u, r));
export const isInspectorOnly = (u: User | null | undefined) =>
  !!u && (u.roles ?? []).length > 0
  && (u.roles ?? []).every((r) => r.toUpperCase() === 'INSPECTOR');

/** Approve / reject-confirm / request-revision. QE/QM only. */
export function canReview(u: User | null | undefined): boolean {
  return can(u, 'inspections:review') && hasAnyRole(u, [QE, QM]);
}
/** Review queue visibility: reviewers + Administrator read-only
 * (review_queue:read; Admin role fallback is view-only). */
export function canViewReviewQueue(u: User | null | undefined): boolean {
  return canReview(u)
    || (can(u, 'review_queue:read') && !isInspectorOnly(u))
    || isAdminOnly(u);
}
/** Start/submit inspections: Inspector/QE/QM creators, never pure Admin. */
export function canInspect(u: User | null | undefined): boolean {
  if (!u || isAdminOnly(u)) return false;
  return can(u, 'inspections:create');
}

/** Quality Intelligence hub/alerts/health/handover: QE/QM act, Admin
 * view, Inspector No (the repeat-defect warning during inspection
 * creation is a separate operational permission, not the QI hub). */
export function canViewIntelligence(u: User | null | undefined): boolean {
  return !isInspectorOnly(u)
    && (canAny(u, ['quality_alerts:read', 'machine_health:read', 'shift_handover:read'])
      || hasAnyRole(u, [QE, QM, ADMIN]));
}
/** Alert acknowledge. QE/QM only — Admin view-only, no ack button. */
export function canManageAlerts(u: User | null | undefined): boolean {
  return can(u, 'quality_alerts:manage') && hasAnyRole(u, [QE, QM]);
}
/** Handover generate/ack. QE/QM only. */
export function canManageHandover(u: User | null | undefined): boolean {
  return can(u, 'shift_handover:manage') && hasAnyRole(u, [QE, QM]);
}
/** QI threshold/trigger configuration. QE/QM only. */
export function canConfigureIntelligence(u: User | null | undefined): boolean {
  return canAny(u, ['intelligence:configure', 'quality_alerts:manage'])
    && hasAnyRole(u, [QE, QM]);
}
/** Record a production (4M) change: creators, never pure Admin. */
export function canRecordProductionChange(u: User | null | undefined): boolean {
  return can(u, 'inspections:create') && !isAdminOnly(u);
}
/** Confirm/waive an FPA requirement — same gate as inspection review. */
export function canReviewFpaRequirement(u: User | null | undefined): boolean {
  return canReview(u);
}
/** Golden sample reference view (overlay): all roles view. */
export function canViewGoldenSamples(u: User | null | undefined): boolean {
  return canAny(u, ['golden_samples:read', 'golden_samples:manage'])
    || hasAnyRole(u, ['INSPECTOR', QE, QM, ADMIN]);
}
/** Golden sample manage is QM-only (web); never role alone. */
export function canManageGoldenSamples(u: User | null | undefined): boolean {
  return hasRole(u, QM) && canAny(u, ['golden_samples:manage', 'parts:manage']);
}

/** Copy for a user who cannot create inspections. Only a pure
 * Administrator is labelled as one — a QE/QM reviewer (or any other
 * role) without inspections:create must not be told they are Admin. */
export function inspectBlockedCopy(u: User | null | undefined): {
  kind: 'admin' | 'restricted'; title: string; hint: string;
} {
  return isAdminOnly(u)
    ? {
        kind: 'admin',
        title: 'Not available for Administrator',
        hint: 'Inspection creation is for Inspector / QE / QM. Admin user & system management is on the web portal.',
      }
    : {
        kind: 'restricted',
        title: 'Inspection creation not enabled',
        hint: 'Your account does not have inspection-create permission. Inspection creation is for Inspector / QE / QM — ask Admin/QM if you need access.',
      };
}
