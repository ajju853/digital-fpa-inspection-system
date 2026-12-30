/**
 * Advanced Quality Intelligence — types, pure display/decision helpers and
 * API calls for /api/v1/intelligence/* (repeat-defect alerts, machine health,
 * shift handover, defect history, dashboard).
 *
 * Pure helpers (severity/category mapping, ack-button state) live here so they
 * are unit-tested in __tests__/intelligence.test.ts without an RN runtime.
 * Backend RBAC is the source of truth; permission checks here only decide
 * what the UI offers. Checkpoint/machine identifiers always come from the
 * API — never invent names or limits client-side.
 */
import { api } from './api';
import { formatDateTimeIST } from './dates';
import { C } from '../theme';

/* ---------------- types (mirror backend serializers) ---------------- */

export type Severity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'ESCALATED' | 'RESOLVED' | 'CLOSED';
export type PeriodType = 'DAILY' | 'WEEKLY' | 'MONTHLY';
export type AckRole = 'OUTGOING' | 'INCOMING';

export interface QualityAlert {
  id: string;
  scope: string; // MACHINE | AREA (backend-defined)
  machine_id: string | null;
  machine_code: string | null;
  area_id: string;
  area_code: string | null;
  area_name: string | null;
  checkpoint_id: string;
  checkpoint_code: string | null;
  trigger?: string | null;
  severity: Severity | string;
  status: AlertStatus | string;
  repeat_count: number;
  threshold_count?: number | null;
  window_hours: number;
  window_start?: string | null;
  window_end?: string | null;
  escalation_deadline: string | null;
  escalated_at?: string | null;
  acknowledged_at: string | null;
  resolution_remarks: string | null;
  created_at: string;
}

export interface HealthComponent {
  weight: number;
  score: number;
  [key: string]: number;
}

export interface MachineHealth {
  id: string;
  machine_id: string;
  machine_code: string | null;
  machine_name: string | null;
  area_id: string;
  area_code: string | null;
  period_type: PeriodType | string;
  period_start: string;
  period_end: string;
  score: number | null;
  category: string; // EXCELLENT|GOOD|NEEDS_ATTENTION|POOR|CRITICAL|INSUFFICIENT_DATA
  data_sufficiency: string; // SUFFICIENT | INSUFFICIENT
  inspection_count: number;
  components: Record<string, HealthComponent>;
  explanation: string[];
  config_version?: number;
  computed_at?: string | null;
  disclaimer?: string;
}

export interface MachineHealthRanking {
  period_type: PeriodType | string;
  disclaimer: string;
  ranking: MachineHealth[];
}

export interface HandoverSummary {
  total_inspections: number;
  approved: number;
  rejected: number;
  pending: number;
  under_review: number;
  ng_checkpoint_summary: { checkpoint_code: string; ng_count: number }[];
  repeat_defect_alerts_open: number;
  machines_requiring_attention: { machine_code: string | null; score: number | null; category: string }[];
  unresolved_quality_issues?: number;
  pending_quality_reviews: number;
  open_escalations: number;
}

export interface HandoverAcknowledgement {
  id?: string;
  user_id?: string;
  user_name: string | null;
  ack_role: AckRole | string;
  remarks?: string | null;
  acknowledged_at: string;
}

export interface HandoverItem {
  id: string;
  item_type: string;
  entity_type?: string | null;
  entity_id?: string | null;
  title: string;
  details?: Record<string, unknown>;
  status: string;
}

export interface ShiftHandover {
  id: string;
  shift_id: string;
  shift_name: string | null;
  shift_is_demo: boolean | null;
  area_id: string;
  area_code: string | null;
  area_name: string | null;
  period_start: string;
  period_end: string;
  status: string; // GENERATED | OUTGOING_REVIEWED | COMPLETED
  summary: Partial<HandoverSummary>;
  generated_at?: string | null;
  acknowledgements: HandoverAcknowledgement[];
  items?: HandoverItem[];
}

export interface DefectHistoryRow {
  inspection_id: string;
  inspection_number: string | null;
  status: string;
  machine_code: string | null;
  area_code: string | null;
  checkpoint_code: string | null;
  remark: string | null;
  submitted_at: string | null;
}

export interface IntelligenceDashboard {
  active_alerts: number;
  alerts_by_severity: Partial<Record<Severity, number>>;
  escalated_alerts: number;
  machine_wise_repeated_defects: { machine_code: string; open_alerts: number; repeat_ng_count: number }[];
  most_frequent_ng_checkpoints: { checkpoint_code: string; ng_count: number }[];
  historical_trends: { date: string; inspections_with_ng: number; alerts_raised: number }[];
  window_days: number;
}

/* ---------------- pure helpers ---------------- */

export const HEALTH_DISCLAIMER_FALLBACK =
  'Quality-health indicator based on available inspection records. ' +
  'Proposed bands/weights, not official company quality standards and not a ' +
  'certified predictive-maintenance result.';

export interface Meta { label: string; color: string; textColor: string; bg: string }

/* Built per call, never module-level: C.* values are swapped in
 * place on Appearance change, so a captured Meta would freeze the
 * palette from import time. bg/textColor are theme token pairs
 * (AA in both) — the old hardcoded light bgs (#FFF4E5/#EFF8FF)
 * paired with bright dark-theme text at ~2:1 in Obsidian. */
function severityMetaMap(): Record<string, Meta> {
  return {
    CRITICAL: { label: 'Critical', color: C.ng, textColor: C.ngDark, bg: C.ngBg },
    HIGH: { label: 'High', color: C.orange, textColor: C.orangeDark, bg: C.orangeBg },
    MEDIUM: { label: 'Medium', color: C.amber, textColor: C.amberDark, bg: C.amberBg },
    LOW: { label: 'Low', color: C.sky, textColor: C.sky, bg: C.surfaceMuted },
  };
}

export function severityMeta(severity?: string | null): Meta {
  return severityMetaMap()[(severity || '').toUpperCase()] ??
    { label: prettyEnum(severity) || 'Unknown', color: C.slate, textColor: C.muted, bg: C.surfaceMuted };
}

/** Higher = more urgent; unknown severities sort last. */
export function severityRank(severity?: string | null): number {
  switch ((severity || '').toUpperCase()) {
    case 'CRITICAL': return 4;
    case 'HIGH': return 3;
    case 'MEDIUM': return 2;
    case 'LOW': return 1;
    default: return 0;
  }
}

export function sortAlertsByUrgency<T extends { severity: string; created_at: string }>(alerts: T[]): T[] {
  return [...alerts].sort((a, b) =>
    severityRank(b.severity) - severityRank(a.severity) ||
    String(b.created_at).localeCompare(String(a.created_at)));
}

function categoryMetaMap(): Record<string, Meta> {
  return {
    EXCELLENT: { label: 'Excellent', color: C.ok, textColor: C.okDark, bg: C.okBg },
    GOOD: { label: 'Good', color: C.teal, textColor: C.teal, bg: C.okBg },
    NEEDS_ATTENTION: { label: 'Needs attention', color: C.amber, textColor: C.amberDark, bg: C.amberBg },
    POOR: { label: 'Poor', color: C.orange, textColor: C.orangeDark, bg: C.orangeBg },
    CRITICAL: { label: 'Critical', color: C.ng, textColor: C.ngDark, bg: C.ngBg },
    INSUFFICIENT_DATA: { label: 'Insufficient data', color: C.slate, textColor: C.muted, bg: C.surfaceMuted },
  };
}

export function categoryMeta(category?: string | null): Meta {
  return categoryMetaMap()[(category || '').toUpperCase()] ??
    { label: prettyEnum(category) || 'Unknown', color: C.slate, textColor: C.muted, bg: C.surfaceMuted };
}

export const isInsufficientData = (h: Pick<MachineHealth, 'score' | 'category' | 'data_sufficiency'>) =>
  h.score == null || (h.category || '').toUpperCase() === 'INSUFFICIENT_DATA' ||
  (h.data_sufficiency || '').toUpperCase() === 'INSUFFICIENT';

/** Score for display; null score is never shown as 0 or "healthy". */
export const scoreLabel = (score: number | null | undefined): string =>
  score == null || Number.isNaN(score) ? '—' : String(Math.round(score));

export function prettyEnum(value?: string | null): string {
  if (!value) return '';
  return value.toLowerCase().replace(/_/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase());
}

export const alertStatusLabel = (status?: string | null): string => prettyEnum(status) || 'Unknown';

export const ACTIVE_ALERT_STATUSES: AlertStatus[] = ['OPEN', 'ACKNOWLEDGED', 'ESCALATED'];

/** Backend: ACKNOWLEDGE allowed from OPEN/ESCALATED, quality_alerts:manage only (QE/QM). */
export function canAcknowledgeAlert(
  alert: Pick<QualityAlert, 'status'>,
  permissions: string[] | null | undefined,
): boolean {
  const s = (alert.status || '').toUpperCase();
  return (s === 'OPEN' || s === 'ESCALATED') && (permissions ?? []).includes('quality_alerts:manage');
}

export const isAlertOverdue = (
  alert: Pick<QualityAlert, 'status' | 'escalation_deadline'>,
  now: Date = new Date(),
): boolean =>
  (alert.status || '').toUpperCase() === 'OPEN' && !!alert.escalation_deadline &&
  new Date(alert.escalation_deadline).getTime() < now.getTime();

const COMPONENT_LABELS: Record<string, string> = {
  rejection_rate: 'Rejection rate',
  repeat_defect_frequency: 'Repeat defect frequency',
  ng_checkpoint_severity: 'NG checkpoint severity',
  unresolved_alerts: 'Unresolved alerts',
};
export const componentLabel = (key: string): string => COMPONENT_LABELS[key] ?? prettyEnum(key);

export interface AckSlotState {
  role: AckRole;
  done: boolean;
  by: string | null;
  at: string | null;
  /** Whether the current user may press this ack button now. */
  canAck: boolean;
  /** Why not (shown under the disabled button); null when canAck or done. */
  blockedReason: string | null;
}

/**
 * Handover ack state machine (mirrors backend rules):
 * outgoing first; incoming only after outgoing, and from a different user.
 */
export function handoverAckState(
  handover: Pick<ShiftHandover, 'acknowledgements'>,
  currentUserId?: string | null,
): { outgoing: AckSlotState; incoming: AckSlotState; complete: boolean } {
  const acks = handover.acknowledgements ?? [];
  const out = acks.find((a) => (a.ack_role || '').toUpperCase() === 'OUTGOING');
  const inc = acks.find((a) => (a.ack_role || '').toUpperCase() === 'INCOMING');
  const slot = (role: AckRole, ack?: HandoverAcknowledgement): AckSlotState => ({
    role,
    done: !!ack,
    by: ack?.user_name ?? null,
    at: ack?.acknowledged_at ?? null,
    canAck: false,
    blockedReason: null,
  });
  const outgoing = slot('OUTGOING', out);
  const incoming = slot('INCOMING', inc);
  if (!outgoing.done) outgoing.canAck = true;
  if (!incoming.done) {
    if (!outgoing.done) {
      incoming.blockedReason = 'Waiting for outgoing shift review first.';
    } else if (currentUserId && out?.user_id && out.user_id === currentUserId) {
      incoming.blockedReason = 'Incoming acknowledgement must come from a different user than the outgoing reviewer.';
    } else {
      incoming.canAck = true;
    }
  }
  return { outgoing, incoming, complete: outgoing.done && incoming.done };
}

export function formatDateTime(iso?: string | null): string {
  return formatDateTimeIST(iso);
}

export function formatPeriod(start?: string | null, end?: string | null): string {
  if (!start && !end) return '—';
  return `${formatDateTime(start)} → ${formatDateTime(end)}`;
}

/* ---------------- API calls ---------------- */

export const fetchIntelligenceDashboard = (days = 7) =>
  api<IntelligenceDashboard>(`/intelligence/dashboard?days=${days}`);

export const fetchAlerts = (statuses: string[] = ACTIVE_ALERT_STATUSES) =>
  api<QualityAlert[]>(`/intelligence/alerts?limit=500&status=${encodeURIComponent(statuses.join(','))}`);

export const acknowledgeAlert = (id: string, remarks?: string) =>
  api<QualityAlert>(`/intelligence/alerts/${id}/acknowledge`, {
    method: 'POST',
    body: remarks?.trim() ? { remarks: remarks.trim() } : {},
  });

export const fetchMachineHealth = (periodType: PeriodType) =>
  api<MachineHealthRanking>(`/intelligence/machine-health?period_type=${periodType}`);

export const fetchMachineHealthDetail = (machineId: string, periodType: PeriodType) =>
  api<MachineHealth>(`/intelligence/machine-health/${machineId}?period_type=${periodType}`);

export const fetchHandovers = () => api<ShiftHandover[]>('/intelligence/handovers?limit=200');

export const fetchHandover = (id: string) => api<ShiftHandover>(`/intelligence/handovers/${id}`);

export const acknowledgeHandover = (id: string, ackRole: AckRole, remarks?: string) =>
  api<ShiftHandover>(`/intelligence/handovers/${id}/acknowledge`, {
    method: 'POST',
    body: { ack_role: ackRole, ...(remarks?.trim() ? { remarks: remarks.trim() } : {}) },
  });

export function fetchDefectHistory(opts: { machineId?: string; checkpointCode?: string; limit?: number } = {}) {
  const q = new URLSearchParams();
  if (opts.machineId) q.set('machine_id', opts.machineId);
  if (opts.checkpointCode?.trim()) q.set('checkpoint_code', opts.checkpointCode.trim());
  q.set('limit', String(opts.limit ?? 50));
  return api<DefectHistoryRow[]>(`/intelligence/defect-history?${q.toString()}`);
}
