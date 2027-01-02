import {
  can, canViewChangeover, canViewContainment, canViewGauges,
  canViewIntelligence, canViewIqc, canViewNcr, canViewPatrol,
  canViewReports, canViewSqmReports, canViewSuppliers, isInspectorOnly,
} from './permissions';
import type { NotificationItem, User } from './types';

/* Notification deep-links + icons.
 *
 * The backend emits notifications for many entity types (inspection,
 * ncr_record, quarantine_record, changeover_clearance, patrol_schedule,
 * gauge, report_export, fpa_requirement, user, … — see notify() call
 * sites). Only inspections used to be openable; every other row was a
 * dead click that merely marked itself read, and several icon names
 * ('bell', 'alert', 'refresh') are not registered in ui.tsx PATHS, so
 * they silently rendered the dashboard-grid fallback glyph.
 *
 * A row links only when the signed-in user's role can actually open
 * the target page (same predicates as the route guards) — never send
 * someone to a "No access" wall from their inbox. */

export function notificationTarget(
  n: Pick<NotificationItem, 'entity_type' | 'entity_id'>,
  user: User | null,
): string | null {
  if (!user || !n.entity_type) return null;
  const id = n.entity_id ? encodeURIComponent(n.entity_id) : null;
  switch (n.entity_type) {
    case 'inspection':
      return id && can(user, 'inspections:read') ? `/inspections/${id}` : null;
    case 'ncr_record':
      // NcrCapa honours ?id= as a deep link to the record.
      return canViewNcr(user) ? (id ? `/ncr?id=${id}` : '/ncr') : null;
    case 'quarantine_record':
      return canViewContainment(user) ? '/containment' : null;
    case 'changeover_clearance':
      return canViewChangeover(user) ? '/changeover' : null;
    case 'patrol_schedule':
      return canViewPatrol(user) ? '/patrol' : null;
    case 'gauge':
      return canViewGauges(user) ? '/gauges' : null;
    case 'report_export':
      return canViewReports(user) ? '/reports' : null;
    case 'fpa_requirement':
      return canViewIntelligence(user) ? '/intelligence' : null;
    case 'repeat_defect_alert':
      return canViewIntelligence(user) ? '/intelligence' : null;
    case 'shift_handover_record':
      return can(user, 'dashboard:read') ? '/dashboard' : null;
    case 'user':
      return can(user, 'users:read') && !isInspectorOnly(user) ? '/users' : null;
    case 'grn_receipt':
    case 'material_batch':
    case 'iqc_inspection':
      return canViewIqc(user) ? '/iqc' : null;
    case 'supplier':
    case 'supplier_material':
    case 'supplier_scorecard':
    case 'supplier_scorecard_config':
    case 'sqm_report':
      if (canViewSqmReports(user)) return '/suppliers/reports';
      return canViewSuppliers(user) ? '/suppliers' : null;
    default:
      return null;
  }
}

/** Icon + tone per backend notification type. Every icon name must be
 * a registered key in ui.tsx PATHS (asserted in tests). */
const TYPE_ICON: Record<string, [string, string]> = {
  INSPECTION_APPROVED: ['check', 'ok'],
  INSPECTION_REJECTED: ['x', 'ng'],
  INSPECTION_SUBMITTED: ['inspections', 'info'],
  INSPECTION_CLOSED: ['checkCircle', 'ok'],
  REVIEW_REQUESTED: ['eye', 'warn'],
  REVIEW_COMMENT: ['eye', 'info'],
  REVIEW_UPDATED: ['sync', 'info'],
  CORRECTION_REQUESTED: ['sync', 'warn'],
  ESCALATION: ['alertTriangle', 'ng'],
  REVISION_REQUESTED: ['sync', 'warn'],
  NCR_CREATED: ['clipboardList', 'warn'],
  NCR_ASSIGNED: ['clipboardList', 'warn'],
  NCR_CLOSED: ['checkCircle', 'ok'],
  NCR_SEVERITY_ESCALATED: ['alertTriangle', 'ng'],
  CAPA_ACTION_ASSIGNED: ['clipboardList', 'warn'],
  QUARANTINE_CREATED: ['shield', 'ng'],
  CHANGEOVER_CREATED: ['change4m', 'warn'],
  CHANGEOVER_CLEARED: ['checkCircle', 'ok'],
  CHANGEOVER_BLOCKED: ['alertTriangle', 'ng'],
  FPA_REQUIREMENT_CREATED: ['intelligence', 'warn'],
  GAUGE_CALIBRATION_EXPIRED: ['gauge', 'ng'],
  GAUGE_CALIBRATION_DUE: ['gauge', 'warn'],
  REPORT_READY: ['report', 'ok'],
  PRIVILEGED_ROLE_GRANTED: ['lock', 'warn'],
  SCAR_ISSUED: ['clipboardList', 'warn'],
  SCAR_ASSIGNED: ['clipboardList', 'warn'],
  SCAR_OVERDUE: ['alertTriangle', 'ng'],
  SCAR_REOPENED: ['sync', 'warn'],
  SCAR_EFFECTIVENESS_MONITORING: ['eye', 'info'],
  SCAR_EFFECTIVENESS_VERIFIED: ['checkCircle', 'ok'],
  REPEAT_DEFECT_ALERT: ['alertTriangle', 'warn'],
  SHIFT_HANDOVER: ['handover', 'info'],
};

export function notificationIcon(type: string): [string, string] {
  if (TYPE_ICON[type]) return TYPE_ICON[type];
  // Patrol kinds arrive as PATROL_<kind>; CAPA outcomes as
  // CAPA_ACTION_<outcome> — family fallbacks keep them meaningful.
  if (type.startsWith('PATROL_')) return ['clock', 'warn'];
  if (type.startsWith('CAPA_ACTION_')) return ['clipboardList', 'info'];
  if (type.startsWith('SCAR_')) return ['clipboardList', 'warn'];
  if (type.startsWith('GAUGE_')) return ['gauge', 'warn'];
  return ['alerts', 'info'];
}
