/**
 * Notification deep-links (PDF Ch12: "Alert tap karte hi seedha usi
 * record par jaoge").
 *
 * Mirrors web/src/notifications.ts entity mapping, translated to the
 * mobile routes that actually exist. A row links only when the
 * signed-in user's role can open the target screen (same predicates
 * the screens themselves gate on) — never send someone to a
 * "not enabled" wall from their inbox, e.g. a Store Receiver must
 * land on GRN receiving, not the IQC inspection screen they are
 * barred from. Unknown / unmapped entity types (gauge, report_export
 * — no mobile screen) return null: tap then only marks read.
 */
import {
  can, canInspectIqc, canReceiveGrn, canViewChangeover,
  canViewComplaints, canViewContainment, canViewIntelligence,
  canViewNcr, canViewPatrol,
  canViewSqmReports,
} from './roles';
import type { AppNotification, User } from './types';

export interface NotificationTarget {
  pathname: string;
  params?: Record<string, string>;
}

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Entity ids are backend UUIDs; anything else is dropped rather
 * than interpolated into a route (same rule as deeplink.ts). */
const validId = (v: unknown): string | null =>
  (typeof v === 'string' && UUID_RE.test(v) ? v : null);

const withId = (pathname: string, id: string | null): NotificationTarget =>
  (id ? { pathname, params: { id } } : { pathname });

export function notificationTarget(
  n: Pick<AppNotification, 'entity_type' | 'entity_id'>,
  user: User | null | undefined,
): NotificationTarget | null {
  if (!user || !n.entity_type) return null;
  const id = validId(n.entity_id);
  switch (n.entity_type) {
    case 'inspection':
      // The one true record screen; needs a real id + read access
      // (Store Receiver has no inspections:read -> mark-read only).
      return id && can(user, 'inspections:read')
        ? { pathname: '/detail/[id]', params: { id } }
        : null;
    case 'ncr_record':
      return canViewNcr(user) ? withId('/ncr', id) : null;
    case 'customer_complaint':
      return id && canViewComplaints(user)
        ? { pathname: '/complaints/[id]', params: { id } }
        : null;
    case 'debit_note':
      // Read-only on mobile; approval stays QM-only on web. No
      // complaint id on the notification, so mark-read only.
      return null;
    case 'quarantine_record':
      return canViewContainment(user) ? withId('/containment', id) : null;
    case 'changeover_clearance':
      return canViewChangeover(user) ? withId('/changeover', id) : null;
    case 'patrol_schedule':
      return canViewPatrol(user) ? withId('/patrol', id) : null;
    case 'grn_receipt':
    case 'material_batch':
      // Store's workspace is GRN receiving; IQC inspectors go to IQC.
      if (canReceiveGrn(user)) return withId('/grn-receive', id);
      return canInspectIqc(user) ? withId('/iqc', id) : null;
    case 'iqc_inspection':
      if (canInspectIqc(user)) return withId('/iqc', id);
      // Receiver != inspector: Store never opens the IQC screen.
      return canReceiveGrn(user) ? withId('/grn-receive', id) : null;
    case 'supplier':
    case 'supplier_material':
    case 'supplier_scorecard':
    case 'supplier_scorecard_config':
    case 'sqm_report':
      return canViewSqmReports(user)
        ? withId('/supplier-scorecard', id)
        : null;
    case 'repeat_defect_alert':
      return canViewIntelligence(user) ? withId('/alerts', id) : null;
    case 'fpa_requirement':
      return canViewIntelligence(user) ? withId('/intelligence', id) : null;
    case 'shift_handover_record':
      return canViewIntelligence(user)
        ? withId('/shift-handover', id)
        : null;
    case 'user':
      // e.g. privileged-role grant about yourself -> your profile.
      return id && id === user.id ? { pathname: '/(tabs)/profile' } : null;
    default:
      // gauge / report_export / anything new: no mobile screen.
      return null;
  }
}
