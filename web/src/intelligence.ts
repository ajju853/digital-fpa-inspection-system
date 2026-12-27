import { api, apiBlob, downloadBlob, qs } from './api';
import { fmtDateIST } from './dates';

// Advanced Quality Intelligence API (backend: /api/v1/intelligence/*).
// Thresholds, health bands/weights and shift timings are backend-configured
// DEMO/proposed values — never official factory standards. The UI labels
// them as such wherever they surface (see HEALTH_DISCLAIMER).

export const HEALTH_DISCLAIMER =
  'Quality-health indicator based on available inspection records. Proposed bands/weights, ' +
  'not official company quality standards and not a certified predictive-maintenance result.';

/* ---------------- types ---------------- */

export type AlertSeverity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'ESCALATED' | 'RESOLVED' | 'CLOSED';
export type AlertAction = 'acknowledge' | 'escalate' | 'resolve' | 'close';
export type HealthPeriod = 'DAILY' | 'WEEKLY' | 'MONTHLY';

export interface IntelligenceDashboard {
  active_alerts: number;
  alerts_by_severity: Partial<Record<AlertSeverity, number>>;
  escalated_alerts: number;
  machine_wise_repeated_defects: { machine_code: string; open_alerts: number; repeat_ng_count: number }[];
  most_frequent_ng_checkpoints: { checkpoint_code: string; ng_count: number }[];
  unresolved_patterns: {
    id: string; scope: string; machine_code: string | null; area_code: string | null;
    area_name?: string | null; checkpoint_code: string | null; total_ng_count: number; last_seen_at: string | null;
  }[];
  historical_trends: { date: string; inspections_with_ng: number; alerts_raised: number }[];
  window_days: number;
}

export interface QualityAlert {
  id: string; scope: string; machine_code: string | null; area_name: string | null;
  area_code: string | null; checkpoint_code: string | null; trigger: string;
  severity: AlertSeverity; status: AlertStatus; repeat_count: number;
  threshold_count: number; window_hours: number;
  escalation_deadline: string | null; escalated_at: string | null;
  responsible_role: string | null; acknowledged_at: string | null;
  resolution_remarks: string | null; created_at: string;
}

export interface MachineHealth {
  machine_id: string; machine_code: string | null; machine_name: string | null;
  area_code: string | null; area_name?: string | null; period_type: HealthPeriod;
  score: number | null; category: string; data_sufficiency: 'SUFFICIENT' | 'INSUFFICIENT';
  inspection_count: number; components: Record<string, unknown>; explanation: string[];
  computed_at: string | null; disclaimer: string;
}

export interface MachineHealthRanking {
  period_type: HealthPeriod; disclaimer: string; ranking: MachineHealth[];
}

export interface HealthHistoryPoint {
  period_type: HealthPeriod; score: number | null; category: string;
  recorded_at: string | null;
}

export interface AreaComparison {
  period_type: HealthPeriod; disclaimer: string;
  areas: {
    area_code: string; area_name: string | null; machines: number; scored: number;
    average_score: number | null; insufficient_data: number;
    categories: Record<string, number>;
  }[];
}

export interface ProductionShift {
  id: string; area_name: string | null; area_code: string | null; name: string;
  start_time: string; end_time: string; timezone: string; is_demo: boolean;
}

export interface HandoverItem {
  id: string; item_type: string; title: string; status: string;
  details: Record<string, unknown>;
}

export interface Handover {
  id: string; shift_id: string; shift_name: string | null; shift_is_demo: boolean | null;
  area_name: string | null; area_code: string | null;
  period_start: string; period_end: string; status: string;
  summary: Record<string, unknown>; generation: string; generated_at: string;
  acknowledgements: {
    id: string; user_id?: string; user_name: string | null; ack_role: 'OUTGOING' | 'INCOMING';
    remarks: string | null; acknowledged_at: string;
  }[];
  items?: HandoverItem[];
  created?: boolean;
}

/* ---------------- API ---------------- */

export const intelligenceApi = {
  dashboard: (days: number) =>
    api<IntelligenceDashboard>(`/intelligence/dashboard${qs({ days })}`),
  alerts: (status?: string, severity?: string) =>
    api<QualityAlert[]>(`/intelligence/alerts${qs({ status, severity, limit: 200 })}`),
  alertAction: (id: string, action: AlertAction, remarks: string) =>
    api<QualityAlert>(`/intelligence/alerts/${id}/${action}`, {
      method: 'POST', body: { remarks: remarks.trim() || null },
    }),
  runDetection: () =>
    api<{ alerts_created: QualityAlert[]; alerts_updated: QualityAlert[]; auto_escalated: number }>(
      '/intelligence/alerts/run-detection', { method: 'POST', body: {} }),
  machineHealth: (period: HealthPeriod) =>
    api<MachineHealthRanking>(`/intelligence/machine-health${qs({ period_type: period })}`),
  machineHealthHistory: (machineId: string) =>
    api<HealthHistoryPoint[]>(`/intelligence/machine-health/${machineId}/history${qs({ limit: 50 })}`),
  areaComparison: (period: HealthPeriod) =>
    api<AreaComparison>(`/intelligence/machine-health/areas/comparison${qs({ period_type: period })}`),
  shifts: () => api<ProductionShift[]>('/intelligence/shifts'),
  handovers: () => api<Handover[]>('/intelligence/handovers'),
  handover: (id: string) => api<Handover>(`/intelligence/handovers/${id}`),
  generateHandover: (shiftId: string) =>
    api<Handover>('/intelligence/handovers/generate', { method: 'POST', body: { shift_id: shiftId } }),
  generateDueHandovers: () =>
    api<{ generated: { shift_name: string; created: boolean }[] }>(
      '/intelligence/handovers/generate-due', { method: 'POST', body: {} }),
  acknowledgeHandover: (id: string, ackRole: 'OUTGOING' | 'INCOMING', remarks: string) =>
    api<Handover>(`/intelligence/handovers/${id}/acknowledge`, {
      method: 'POST', body: { ack_role: ackRole, remarks: remarks.trim() || null },
    }),
  downloadHandoverPdf: async (id: string) => {
    const { blob, filename } = await apiBlob(`/intelligence/handovers/${id}/pdf`);
    downloadBlob(blob, filename ?? `shift-handover-${id}.pdf`);
  },
};

/* ---------------- pure helpers (unit-tested) ---------------- */

export const SEVERITIES: AlertSeverity[] = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
export const ALERT_STATUSES: AlertStatus[] = ['OPEN', 'ACKNOWLEDGED', 'ESCALATED', 'RESOLVED', 'CLOSED'];
export const OPEN_ALERT_STATUSES: AlertStatus[] = ['OPEN', 'ACKNOWLEDGED', 'ESCALATED'];

/** Pill class (styles.css: pill-ok/ng/warn/info/muted) for an alert severity. */
export function severityPill(severity: string): string {
  switch (severity) {
    case 'CRITICAL': return 'pill-ng';
    case 'HIGH': return 'pill-ng';
    case 'MEDIUM': return 'pill-warn';
    case 'LOW': return 'pill-info';
    default: return 'pill-muted';
  }
}

export function alertStatusPill(status: string): string {
  switch (status) {
    case 'OPEN': return 'pill-warn';
    case 'ACKNOWLEDGED': return 'pill-info';
    case 'ESCALATED': return 'pill-ng';
    case 'RESOLVED': return 'pill-ok';
    case 'CLOSED': return 'pill-muted';
    default: return 'pill-muted';
  }
}

/**
 * Actions the backend lifecycle allows from a given status (UI mirror of
 * quality_alerts.TRANSITIONS — CLOSE is only allowed from RESOLVED, so
 * offering it earlier would just 409 on submit).
 */
export function alertActions(status: string): AlertAction[] {
  switch (status) {
    case 'OPEN': return ['acknowledge', 'escalate', 'resolve'];
    case 'ACKNOWLEDGED': return ['escalate', 'resolve'];
    case 'ESCALATED': return ['acknowledge', 'resolve'];
    case 'RESOLVED': return ['close'];
    default: return [];
  }
}

/** Resolve/close require remarks on the backend; enforce before submit. */
export function remarksRequired(action: AlertAction): boolean {
  return action === 'resolve' || action === 'close';
}

export const HEALTH_CATEGORIES = [
  'EXCELLENT', 'GOOD', 'NEEDS_ATTENTION', 'POOR', 'CRITICAL', 'INSUFFICIENT_DATA',
] as const;

export function healthCategoryPill(category: string): string {
  switch (category) {
    case 'EXCELLENT': case 'GOOD': return 'pill-ok';
    case 'NEEDS_ATTENTION': return 'pill-warn';
    case 'POOR': case 'CRITICAL': return 'pill-ng';
    case 'INSUFFICIENT_DATA': return 'pill-muted';
    default: return 'pill-muted';
  }
}

export function healthCategoryLabel(category: string): string {
  if (category === 'INSUFFICIENT_DATA') return 'Insufficient data';
  return category.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

/** Bar colour for a 0–100 health score; null (insufficient data) is neutral. */
export function scoreColor(score: number | null, daylight = false): string {
  // Daylight darkens amber/red/green so score text + bars stay AA on
  // white cards; dark values are unchanged.
  if (score === null || Number.isNaN(score)) return daylight ? '#5B605B' : '#8A8F8A';
  if (score >= 75) return daylight ? '#15803D' : '#16A34A';
  if (score >= 60) return daylight ? '#B45309' : '#FBBF24';
  return daylight ? '#D92D20' : '#FF3B30';
}

/** Clamped 0–100 bar width %. Null score → 0 (never shown as healthy). */
export function scoreBarWidth(score: number | null): number {
  if (score === null || Number.isNaN(score)) return 0;
  return Math.min(100, Math.max(0, score));
}

export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return '—';
  return score.toFixed(1);
}

export function isInsufficient(h: Pick<MachineHealth, 'score' | 'category' | 'data_sufficiency'>): boolean {
  return h.score === null || h.category === 'INSUFFICIENT_DATA' || h.data_sufficiency === 'INSUFFICIENT';
}

/** History arrives newest-first; chart wants oldest-first, scored points only. */
export function trendPoints(history: HealthHistoryPoint[]): { label: string; score: number }[] {
  return [...history]
    .filter((p) => p.score !== null && p.recorded_at)
    .reverse()
    .map((p) => ({
      label: fmtDateIST(p.recorded_at as string),
      score: p.score as number,
    }));
}

export function handoverStatusPill(status: string): string {
  switch (status) {
    case 'GENERATED': return 'pill-warn';
    case 'OUTGOING_REVIEWED': return 'pill-info';
    case 'ACKNOWLEDGED': return 'pill-info';
    case 'COMPLETED': return 'pill-ok';
    default: return 'pill-muted';
  }
}

export function summaryNumber(summary: Record<string, unknown>, key: string): number {
  const v = summary?.[key];
  return typeof v === 'number' && Number.isFinite(v) ? v : 0;
}

/**
 * Whether the signed-in user may record this handover acknowledgement.
 * Order is outgoing → incoming, and the backend rejects an incoming ack
 * from the same user who acked outgoing (four-eyes) — mirror that here
 * so the button is disabled with a reason instead of erroring on submit.
 * Unknown current user id → allow; the backend still enforces.
 */
export function canAckHandover(
  h: Pick<Handover, 'acknowledgements'>,
  role: 'OUTGOING' | 'INCOMING',
  meId: string | undefined,
): boolean {
  const outgoing = h.acknowledgements.find((a) => a.ack_role === 'OUTGOING');
  const incoming = h.acknowledgements.find((a) => a.ack_role === 'INCOMING');
  if (role === 'OUTGOING') return !outgoing;
  if (!outgoing || incoming) return false;
  return !(meId && outgoing.user_id && outgoing.user_id === meId);
}
