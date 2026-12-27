/**
 * Role visibility (docs/UI-ROLE-MATRIX.md) — pure logic, unit-tested.
 * Backend RBAC is the source of truth; this only decides what mobile shows.
 * Separation of duties: ADMINISTRATOR never reviews, even if a stray
 * inspections:review permission were present. Inspection creation flow is
 * Inspector/QE/QM — a pure Administrator (no inspector/QE/QM role) does not
 * get the start-inspection flow on mobile (Admin work is web user/settings).
 */
import { User } from './types';

const INSPECT_ROLES = ['INSPECTOR', 'QUALITY_ENGINEER', 'QUALITY_MANAGER'];
export const hasRole = (u: User | null | undefined, role: string) =>
  (u?.roles ?? []).some((r) => r.toUpperCase() === role);
export const isAdminOnly = (u: User | null | undefined) =>
  hasRole(u, 'ADMINISTRATOR') && !INSPECT_ROLES.some((r) => hasRole(u, r));
export function canReview(u: User | null | undefined): boolean {
  if (!u || hasRole(u, 'ADMINISTRATOR')) return false;
  return (u.permissions ?? []).includes('inspections:review');
}
export function canInspect(u: User | null | undefined): boolean {
  if (!u || isAdminOnly(u)) return false;
  return (u.permissions ?? []).includes('inspections:create');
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
