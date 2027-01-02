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
  STORE_RECEIVER: 'Store Receiver',
};

const QE = 'QUALITY_ENGINEER';
const QM = 'QUALITY_MANAGER';
const ADMIN = 'ADMINISTRATOR';
const STORE = 'STORE_RECEIVER';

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
/** Store-Receiver-only accounts get the SQM receiving view only.
 * parts:read exists for the GRN form part select, not the Parts
 * master page; the shop-floor TV is not a store surface either. */
export function isStoreReceiverOnly(user: User | null): boolean {
  return !!user && user.roles.length > 0 && user.roles.every((r) => r === STORE);
}
/** Pure Administrator (no Inspector/QE/QM role): system management only —
 * never creates or reviews inspections, never acks/configures QI. A user
 * who also holds QE/QM acts through that role's permissions. */
export function isAdminOnly(user: User | null): boolean {
  return hasRole(user, ADMIN) && !hasRole(user, 'INSPECTOR', QE, QM);
}
export function primaryRoleLabel(user: User | null): string {
  if (!user || user.roles.length === 0) return '—';
  const order = [ADMIN, QM, QE, 'INSPECTOR', STORE];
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

/* ---- Module 5 Mold Life & PM: read QE/QM/Admin web, master QM/Admin,
   lock mode QM-only (backend), PM work/verify QE/QM 4-eyes ---- */
export function canViewMolds(user: User | null): boolean {
  return (can(user, 'molds:read') && !isInspectorOnly(user))
    || hasRole(user, QE, QM, ADMIN);
}
export function canManageMolds(user: User | null): boolean {
  return can(user, 'molds:manage') && hasRole(user, QE, QM, ADMIN);
}
export function canMoldMaster(user: User | null): boolean {
  return can(user, 'molds:manage') && hasRole(user, QM, ADMIN);
}
export function canMoldPm(user: User | null): boolean {
  return can(user, 'molds:manage') && hasRole(user, QE, QM);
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
/** Release-gate status view: every role (Admin view-only). */
export function canViewReleaseGate(user: User | null): boolean {
  return can(user, 'release_gate:read');
}
/** Production release check: QE/QM only — Inspector cannot release,
 * Administrator is view-only even with a stray grant. */
export function canReleaseProduction(user: User | null): boolean {
  return can(user, 'release_gate:release') && hasRole(user, QE, QM);
}
/** FPA validity policy configure: QE/QM only. */
export function canManageValidityPolicy(user: User | null): boolean {
  return can(user, 'fpa_validity:manage') && hasRole(user, QE, QM);
}

/* ---------------- Containment / Quarantine (Phase 2) ---------------- */

/** Hold register visibility: every role with containment:read
 * (Administrator view-only). */
export function canViewContainment(user: User | null): boolean {
  return can(user, 'containment:read');
}
/** Create a HOLD: Inspector/QE/QM, never pure Administrator. */
export function canCreateHold(user: User | null): boolean {
  return can(user, 'containment:create') && !isAdminOnly(user);
}
/** Move a hold to the quarantine cage: Inspector/QE/QM, never Admin. */
export function canMoveHold(user: User | null): boolean {
  return can(user, 'containment:move') && !isAdminOnly(user);
}
/** Release / partial-release / rework / scrap: QE/QM only.
 * Inspector cannot release or scrap; Administrator is view-only
 * even with a stray grant. Four-eyes is enforced by the backend. */
export function canReleaseHold(user: User | null): boolean {
  return can(user, 'containment:release') && hasRole(user, QE, QM);
}

/* ---------------- NCR + 8D/CAPA (Phase 3, severity-based) ---------------- */

/** NCR register visibility: every role with ncr:read (Admin view-only). */
export function canViewNcr(user: User | null): boolean {
  return can(user, 'ncr:read');
}
/** Raise/advance/5-Why/CAPA actions/escalate: QE/QM, never Admin. */
export function canManageNcr(user: User | null): boolean {
  return can(user, 'ncr:manage') && hasRole(user, QE, QM);
}
/** Complete own assigned CAPA action: Inspector/QE/QM, never Admin. */
export function canUpdateOwnCapa(user: User | null): boolean {
  return can(user, 'ncr:update_own') && !isAdminOnly(user);
}
/** Verify CAPA + effectiveness: QE/QM only, four-eyes in backend.
 * Inspector cannot verify; Administrator is view-only. */
export function canVerifyNcr(user: User | null): boolean {
  return can(user, 'ncr:verify') && hasRole(user, QE, QM);
}
/** Close NCR: QM only. Inspector/Admin never close. */
export function canCloseNcr(user: User | null): boolean {
  return can(user, 'ncr:close') && hasRole(user, QM);
}

/* ---------------- Patrol + Changeover (Phase 4) ---------------- */

/** Patrol board visibility: every role with patrol:read (Admin view-only). */
export function canViewPatrol(user: User | null): boolean {
  return can(user, 'patrol:read');
}
/** Mark running / start slot: Inspector/QE/QM, never pure Admin. */
export function canRunPatrol(user: User | null): boolean {
  return can(user, 'patrol:run') && !isAdminOnly(user);
}
/** Skip a patrol window: QE/QM only. Inspector can never skip. */
export function canSkipPatrol(user: User | null): boolean {
  return can(user, 'patrol:skip') && hasRole(user, QE, QM);
}
/** Patrol policy config: QM only. */
export function canConfigPatrol(user: User | null): boolean {
  return can(user, 'patrol:config') && hasRole(user, QM);
}
/** Changeover register: every role with changeover:read (Admin view). */
export function canViewChangeover(user: User | null): boolean {
  return can(user, 'changeover:read');
}
/** Start/scan/checks/photos: Inspector/QE/QM, never pure Admin. */
export function canCreateChangeover(user: User | null): boolean {
  return can(user, 'changeover:create') && !isAdminOnly(user);
}
/** Clear/block: QE/QM only, four-eyes in backend. Inspector/Admin never. */
export function canClearChangeover(user: User | null): boolean {
  return can(user, 'changeover:clear') && hasRole(user, QE, QM);
}

/* ---------------- SQM Phase 1: suppliers / ASL / GRN ---------------- */

/** Supplier directory visibility: every internal role with sqm:read
 * (Administrator view-only, Store Receiver view + receive). */
export function canViewSuppliers(user: User | null): boolean {
  return can(user, 'sqm:read');
}
/** Supplier master + ASL mapping edits: QE/QM only. Admin is
 * view-only on quality even with a stray grant; Inspector/Store
 * never manage vendors. */
export function canManageSuppliers(user: User | null): boolean {
  return can(user, 'sqm:manage') && hasRole(user, QE, QM);
}
/** Approve/block vendor status + GRN waiver: QM only. */
export function canApproveVendor(user: User | null): boolean {
  return can(user, 'sqm:approve_vendor') && hasRole(user, QM);
}
/** Create GRN/lots: Store Receiver/QE/QM. Inspector views GRNs but
 * never receives; Admin view-only. Receiver != IQC inspector. */
export function canReceiveGrn(user: User | null): boolean {
  return can(user, 'iqc:receive') && hasRole(user, STORE, QE, QM);
}
/** IQC page visibility: every internal role with sqm:read
 * (Admin/Store view; backend enforces segregation). */
export function canViewIqc(user: User | null): boolean {
  return can(user, 'sqm:read');
}
/** Run IQC: Inspector/QE/QM with iqc:inspect. Store never inspects
 * its own receipts; Admin view-only even with a stray grant. */
export function canInspectIqc(user: User | null): boolean {
  return can(user, 'iqc:inspect')
    && hasRole(user, 'INSPECTOR', QE, QM);
}
/** Release ACCEPTED lots: QE/QM + Store (accepted only, backend
 * 409s anything else). Inspector never releases. */
export function canReleaseBatch(user: User | null): boolean {
  return can(user, 'iqc:release') && hasRole(user, STORE, QE, QM);
}

/* ---------------- SQM Phase 3: scorecard / SCAR / reports ---------------- */

/** Vendor reports + scorecard: QE/QM/Admin view. Inspector/Store never. */
export function canViewSqmReports(user: User | null): boolean {
  return can(user, 'sqm:reports') && hasRole(user, QE, QM, ADMIN);
}
/** Scorecard weights/tiers config: QM only. */
export function canConfigScorecard(user: User | null): boolean {
  return can(user, 'sqm:scorecard_config') && hasRole(user, QM);
}
/** Issue SCAR + log supplier reply + monitoring: QE/QM only. */
export function canManageScar(user: User | null): boolean {
  return can(user, 'sqm:scar_manage') && hasRole(user, QE, QM);
}
/** Close SCAR: QM only. Inspector/Admin never close. */
export function canCloseScar(user: User | null): boolean {
  return can(user, 'sqm:scar_close') && hasRole(user, QM);
}

/* ---------------- Dispatch Gate (Module 1) ---------------- */

/** Dock register visibility: dispatch:read holders (Admin view-only,
 * Inspector own/view enforced by backend). */
export function canViewDispatch(user: User | null): boolean {
  return can(user, 'dispatch:read');
}
/** Create session / scan / close: Store/QE/QM only — Inspector and
 * pure Administrator never verify, even with a stray grant. */
export function canVerifyDispatch(user: User | null): boolean {
  return can(user, 'dispatch:verify')
    && hasRole(user, STORE, QE, QM);
}
/** Waive a BLOCK scan: QM only (four-eyes in backend). */
export function canWaiveDispatch(user: User | null): boolean {
  return can(user, 'dispatch:waive') && hasRole(user, QM);
}

/* ---------------- Skill Matrix / ILUO (Module 2) ---------------- */

/** Matrix page visibility: QE/QM/Admin view (Admin view-only).
 * Inspector holds skills:read/check for the mobile skill-check,
 * not the web management grid. */
export function canViewSkillMatrix(user: User | null): boolean {
  return can(user, 'skills:read') && hasRole(user, QE, QM, ADMIN);
}
/** Certify/revoke/evidence/override: QE/QM with skills:manage.
 * Administrator is view-only even with a stray grant. */
export function canManageSkills(user: User | null): boolean {
  return can(user, 'skills:manage') && hasRole(user, QE, QM);
}
/** WARN/BLOCK policy toggle: QM only. */
export function canManageSkillPolicy(user: User | null): boolean {
  return can(user, 'skills:manage') && hasRole(user, QM);
}

/* ---------------- Module 4 Complaints & Debit Notes ---------------- */

/** Complaints desk: complaints:read (Inspector assigned-only via
 * backend object scope; Admin view-only; Store has no grant). */
export function canViewComplaints(user: User | null): boolean {
  return can(user, 'complaints:read');
}
/** Log complaint / status / close / debit draft: QE/QM, never Admin. */
export function canManageComplaints(user: User | null): boolean {
  return can(user, 'complaints:manage') && hasRole(user, QE, QM);
}
/** Debit-note approval: QM only (four-eyes also in backend). */
export function canApproveDebitNote(user: User | null): boolean {
  return can(user, 'debit_note:approve') && hasRole(user, QM);
}

/* ---------------- SOP Vault ---------------- */

/** SOP Vault page visibility: every internal role may read the
 * controlled SOP list (upload QE/QM, approve QM — gated in the page).
 * One predicate for nav + route guard so a role the guard admits can
 * always reach the page from the sidebar / command search. */
export function canViewSopVault(user: User | null): boolean {
  return hasRole(user, 'INSPECTOR', QE, QM, ADMIN, STORE);
}

/* ---------------- COPQ Cockpit (Module 3, financial) ---------------- */

/** COPQ page: QE/QM/Admin view (Admin view-only financial).
 * Inspector/Store never see costs — permission AND matrix role, so a
 * stray copq:read grant on those roles still hides the page. */
export function canViewCopq(user: User | null): boolean {
  return can(user, 'copq:read') && hasRole(user, QE, QM, ADMIN);
}
/** Cost Master / rates configure: QM only. QE/Admin view-only. */
export function canConfigureCopq(user: User | null): boolean {
  return can(user, 'copq:configure') && hasRole(user, QM);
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
  { to: '/tv', label: 'Shop Floor TV', icon: 'tv', group: 'Operations', visible: (u) => !!u && !isInspectorOnly(u) && !isStoreReceiverOnly(u) },
  { to: '/reviews', label: 'Quality Review', icon: 'review', group: 'Operations', badge: 'review', visible: (u) => canViewReviewQueue(u) },
  { to: '/inspections', label: 'Inspections', icon: 'inspections', group: 'Operations', visible: (u) => can(u, 'inspections:read') },
  { to: '/containment', label: 'Containment', icon: 'shield', group: 'Operations', visible: (u) => canViewContainment(u) },
  { to: '/ncr', label: 'NCR / 8D CAPA', icon: 'clipboardList', group: 'Operations', visible: (u) => canViewNcr(u) },
  { to: '/complaints', label: 'Complaints & Debit Notes', icon: 'alertTriangle', group: 'Operations', visible: (u) => canViewComplaints(u) },
  { to: '/patrol', label: 'Patrol', icon: 'clock', group: 'Operations', visible: (u) => canViewPatrol(u) },
  { to: '/changeover', label: 'Changeover', icon: 'change4m', group: 'Operations', visible: (u) => canViewChangeover(u) },
  { to: '/suppliers', label: 'Suppliers / GRN', icon: 'barcode', group: 'Operations', visible: (u) => canViewSuppliers(u) },
  { to: '/iqc', label: 'Incoming IQC', icon: 'checkCircle', group: 'Operations', visible: (u) => canViewIqc(u) },
  { to: '/suppliers/reports', label: 'Supplier Reports', icon: 'analytics', group: 'Operations', visible: (u) => canViewSqmReports(u) },
  { to: '/dispatch-gate', label: 'Dispatch Gate', icon: 'barcode', group: 'Operations', visible: (u) => canViewDispatch(u) },
  { to: '/machines', label: 'Machines', icon: 'machine', group: 'Setup', visible: (u) => can(u, 'machines:read') && !isInspectorOnly(u) },
  { to: '/parts', label: 'Parts', icon: 'part', group: 'Setup', visible: (u) => can(u, 'parts:read') && !isInspectorOnly(u) && !isStoreReceiverOnly(u) },
  { to: '/golden-samples', label: 'Golden Samples', icon: 'goldenSample', group: 'Setup', visible: (u) => canViewGoldenSamples(u) },
  { to: '/templates', label: 'Templates & Checkpoints', icon: 'template', group: 'Setup', visible: (u) => can(u, 'templates:read') && !isInspectorOnly(u) },
  { to: '/grades', label: 'Surface Grades', icon: 'grade', group: 'Setup', visible: (u) => canViewGrades(u) },
  { to: '/reports', label: 'Reports', icon: 'report', group: 'Operations', visible: (u) => canViewReports(u) },
  { to: '/copq', label: 'COPQ Cockpit', icon: 'copq', group: 'Operations', visible: (u) => canViewCopq(u) },
  { to: '/bulk-import', label: 'Bulk Import', icon: 'upload', group: 'Setup', visible: (u) => canBulkImport(u) },
  { to: '/qr-labels', label: 'QR Labels', icon: 'qr', group: 'Setup', visible: (u) => canQrLabels(u) },
  { to: '/gauges', label: 'Gauge Calibration', icon: 'gauge', group: 'Setup', visible: (u) => canViewGauges(u) },
  { to: '/molds', label: 'Mold Life & PM', icon: 'machine', group: 'Setup', visible: (u) => canViewMolds(u) },
  { to: '/sop-vault', label: 'SOP Vault', icon: 'file', group: 'Setup', visible: (u) => canViewSopVault(u) },
  { to: '/skill-matrix', label: 'Skill Matrix', icon: 'users', group: 'Setup', visible: (u) => canViewSkillMatrix(u) },
  { to: '/intelligence', label: 'Quality Intelligence', icon: 'intelligence', group: 'Operations', visible: (u) => canViewIntelligence(u) },
  { to: '/users', label: 'Users', icon: 'users', group: 'Admin', visible: (u) => can(u, 'users:read') && !isInspectorOnly(u) },
  { to: '/audit', label: 'Audit Logs', icon: 'audit', group: 'Admin', visible: (u) => can(u, 'audit:read') && !isInspectorOnly(u) },
  { to: '/settings', label: 'Settings', icon: 'settings', group: 'Admin', visible: (u) => canAny(u, ['settings:read', 'settings:manage']) && !isInspectorOnly(u) },
  { to: '/notifications', label: 'Notifications', icon: 'alerts', group: 'Operations', badge: 'notifications', visible: (u) => !!u },
];

export function homePath(user: User | null): string {
  if (can(user, 'dashboard:read')) return '/dashboard';
  if (can(user, 'inspections:read')) return '/inspections';
  if (can(user, 'sqm:read')) return '/suppliers';
  return '/notifications';
}
