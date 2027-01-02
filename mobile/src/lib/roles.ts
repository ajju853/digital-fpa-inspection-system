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

/** Release-gate status view: every role (Admin view-only). */
export function canViewReleaseGate(u: User | null | undefined): boolean {
  return can(u, 'release_gate:read');
}
/** Production release check: QE/QM only — Inspector cannot release,
 * Administrator is view-only even with a stray grant. */
export function canReleaseProduction(u: User | null | undefined): boolean {
  return can(u, 'release_gate:release') && hasAnyRole(u, [QE, QM]);
}
/** FPA validity policy configure: QE/QM only (web). */
export function canManageValidityPolicy(u: User | null | undefined): boolean {
  return can(u, 'fpa_validity:manage') && hasAnyRole(u, [QE, QM]);
}

/** Containment register view: every role (Admin view-only). */
export function canViewContainment(u: User | null | undefined): boolean {
  return can(u, 'containment:read');
}
/** Create a quarantine HOLD: Inspector/QE/QM, never pure Admin. */
export function canCreateHold(u: User | null | undefined): boolean {
  return can(u, 'containment:create') && !isAdminOnly(u);
}
/** Move a hold to the quarantine cage: Inspector/QE/QM, never Admin. */
export function canMoveHold(u: User | null | undefined): boolean {
  return can(u, 'containment:move') && !isAdminOnly(u);
}
/** Release/rework/scrap: QE/QM only — Inspector cannot release or
 * scrap, Administrator is view-only even with a stray grant. */
export function canReleaseHold(u: User | null | undefined): boolean {
  return can(u, 'containment:release') && hasAnyRole(u, [QE, QM]);
}

/** NCR register view: every role (Admin view-only). */
export function canViewNcr(u: User | null | undefined): boolean {
  return can(u, 'ncr:read');
}
/** Module 4 complaints: complaints:read (Inspector assigned-only
 * via backend object scope; Admin view-only; Store no grant). */
export function canViewComplaints(u: User | null | undefined): boolean {
  return can(u, 'complaints:read');
}
/** Containment photo upload: assigned Inspector/QE/QM, never Admin. */
export function canUploadComplaintEvidence(u: User | null | undefined): boolean {
  return can(u, 'complaints:read') && !isAdminOnly(u);
}
/** Raise/advance 8D: QE/QM only (desktop-first; mobile is floor actions). */
export function canManageNcr(u: User | null | undefined): boolean {
  return can(u, 'ncr:manage') && hasAnyRole(u, [QE, QM]);
}
/** Complete own assigned CAPA action: Inspector/QE/QM, never Admin. */
export function canUpdateOwnCapa(u: User | null | undefined): boolean {
  return can(u, 'ncr:update_own') && !isAdminOnly(u);
}
/** Verify CAPA/effectiveness: QE/QM four-eyes; Inspector/Admin never. */
export function canVerifyNcr(u: User | null | undefined): boolean {
  return can(u, 'ncr:verify') && hasAnyRole(u, [QE, QM]);
}
/** Close NCR: QM only. */
export function canCloseNcr(u: User | null | undefined): boolean {
  return can(u, 'ncr:close') && hasRole(u, QM);
}

/** Patrol board view: every role (Admin view-only). */
export function canViewPatrol(u: User | null | undefined): boolean {
  return can(u, 'patrol:read');
}
/** Mark running / start patrol: Inspector/QE/QM, never pure Admin. */
export function canRunPatrol(u: User | null | undefined): boolean {
  return can(u, 'patrol:run') && !isAdminOnly(u);
}
/** Skip patrol window: QE/QM only — Inspector can never skip. */
export function canSkipPatrol(u: User | null | undefined): boolean {
  return can(u, 'patrol:skip') && hasAnyRole(u, [QE, QM]);
}
/** Patrol policy config: QM only. */
export function canConfigPatrol(u: User | null | undefined): boolean {
  return can(u, 'patrol:config') && hasRole(u, QM);
}
/** Skill check (Module 2 ILUO): own verdict + ranked backups +
 * temp sign-off request. Inspector/QE/QM; Admin view-only on web,
 * no mobile check; Store Receiver none. */
export function canCheckSkills(u: User | null | undefined): boolean {
  return can(u, 'skills:check') && !isAdminOnly(u);
}
/** Changeover register view: every role (Admin view-only). */
export function canViewChangeover(u: User | null | undefined): boolean {
  return can(u, 'changeover:read');
}
/** Start/scan/checks/photos: Inspector/QE/QM, never pure Admin. */
export function canCreateChangeover(u: User | null | undefined): boolean {
  return can(u, 'changeover:create') && !isAdminOnly(u);
}
/** Clear/block changeover: QE/QM four-eyes; Inspector/Admin never. */
export function canClearChangeover(u: User | null | undefined): boolean {
  return can(u, 'changeover:clear') && hasAnyRole(u, [QE, QM]);
}

/** SQM Phase 1: supplier/GRN view for every internal role with
 * sqm:read (Admin view-only, Store Receiver view + receive). */
export function canViewSuppliers(u: User | null | undefined): boolean {
  return can(u, 'sqm:read');
}
/** Supplier master + ASL edits: QE/QM only. */
export function canManageSuppliers(u: User | null | undefined): boolean {
  return can(u, 'sqm:manage') && hasAnyRole(u, [QE, QM]);
}
/** Approve/block vendor + GRN waiver: QM only. Inspector/Admin never. */
export function canApproveVendor(u: User | null | undefined): boolean {
  return can(u, 'sqm:approve_vendor') && hasRole(u, QM);
}
/** Create GRN/lots: Store Receiver/QE/QM. Inspector never receives;
 * receiver cannot decide IQC (SQM-2 received_by != inspector). */
export function canReceiveGrn(u: User | null | undefined): boolean {
  return can(u, 'iqc:receive')
    && hasAnyRole(u, ['STORE_RECEIVER', QE, QM]);
}

/** SQM Phase 2 IQC page: sqm:read holders (Admin/Store view). */
export function canViewIqc(u: User | null | undefined): boolean {
  return can(u, 'sqm:read');
}
/** Run IQC: Inspector/QE/QM with iqc:inspect. Store never inspects
 * its own receipts; Admin view-only even with a stray grant.
 * Segregation (received_by != inspector) is backend-enforced. */
export function canInspectIqc(u: User | null | undefined): boolean {
  return can(u, 'iqc:inspect')
    && hasAnyRole(u, ['INSPECTOR', QE, QM]);
}
/** Release ACCEPTED lots: QE/QM + Store (accepted only).
 * Inspector never releases a lot. */
export function canReleaseBatch(u: User | null | undefined): boolean {
  return can(u, 'iqc:release')
    && hasAnyRole(u, ['STORE_RECEIVER', QE, QM]);
}

/** SQM Phase 3: vendor reports/scorecard QE/QM/Admin view only. */
export function canViewSqmReports(u: User | null | undefined): boolean {
  return can(u, 'sqm:reports') && hasAnyRole(u, [QE, QM, ADMIN]);
}
/** Scorecard config: QM only. */
export function canConfigScorecard(u: User | null | undefined): boolean {
  return can(u, 'sqm:scorecard_config') && hasRole(u, QM);
}
/** Issue SCAR / log supplier reply: QE/QM only. */
export function canManageScar(u: User | null | undefined): boolean {
  return can(u, 'sqm:scar_manage') && hasAnyRole(u, [QE, QM]);
}
/** Close SCAR: QM only. Inspector/Admin never close. */
export function canCloseScar(u: User | null | undefined): boolean {
  return can(u, 'sqm:scar_close') && hasRole(u, QM);
}

/** Dispatch Gate (Module 1): read for dispatch:read holders
 * (Admin view-only, Inspector own/view in backend). */
export function canViewDispatch(u: User | null | undefined): boolean {
  return can(u, 'dispatch:read');
}
/** Scan/verify at the dock: Store/QE/QM only — Inspector and pure
 * Administrator never verify, even with a stray grant. */
export function canVerifyDispatch(u: User | null | undefined): boolean {
  return can(u, 'dispatch:verify')
    && hasAnyRole(u, ['STORE_RECEIVER', QE, QM]);
}
/** Waive a BLOCK scan: QM only (four-eyes in backend). */
export function canWaiveDispatch(u: User | null | undefined): boolean {
  return can(u, 'dispatch:waive') && hasRole(u, QM);
}
/** Module 3 COPQ Cockpit: QE/QM/Admin view (Admin view-only
 * financial). Inspector/Store never see costs, even with a stray
 * copq:read grant. Configure is QM web-only. */
export function canViewCopq(u: User | null | undefined): boolean {
  return can(u, 'copq:read') && hasAnyRole(u, [QE, QM, ADMIN]);
}
/** Module 5 mold shots: Inspector/QE/QM log; Admin/Store never. */
export function canLogMoldShots(u: User | null | undefined): boolean {
  return can(u, 'molds:log_shots') && hasAnyRole(u, INSPECT_ROLES);
}
export function canViewMolds(u: User | null | undefined): boolean {
  return can(u, 'molds:read') && hasAnyRole(u, [...INSPECT_ROLES, ADMIN]);
}
