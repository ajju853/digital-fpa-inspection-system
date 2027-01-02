// Shop-floor TV display: types + pure live-update logic (unit-tested).
// Transport is polling with exponential-backoff reconnect — see
// docs/SHOP-FLOOR-TV.md (no WS/SSE infra; Bearer auth can't ride
// EventSource without leaking the token into the URL).

export type DisplayStatus =
  | 'APPROVED' | 'REJECTED' | 'PENDING' | 'UNDER_REVIEW'
  | 'UNDER_INSPECTION' | 'CLOSED' | 'NONE' | 'INACTIVE';

export interface TvMachine {
  machine_code: string;
  machine_name: string;
  area_code: string;
  is_active: boolean;
  display_status: DisplayStatus;
  latest_inspection: {
    // Present only on the authenticated feed; the public no-login
    // wallboard payload strips it (allowlist in shop_floor.py).
    inspection_number?: string | null;
    status: string;
    submitted_at: string | null;
    created_at: string | null;
    updated_at: string | null;
  } | null;
  open_repeat_defect_alerts: number;
  quarantine_holds_count?: number;
  patrol_missed_count?: number;
}

/** Inspection-level first-pass (dashboard formula): approved without
 *  review / submitted. NOT latest-machine approved/decided. */
export interface FirstPass {
  first_pass_approved: number;
  submitted_count: number;
  first_pass_rate: number | null;
}

export interface TvArea {
  area_code: string;
  area_name: string;
  machine_total: number;
  machine_status_counts: Record<string, number>;
  first_pass?: FirstPass;
  machines: TvMachine[];
}

export interface PendingSection<T = Record<string, unknown>> {
  available: boolean;
  count: number;
  items: T[];
  source_tables: string[];
}

export interface ExpiredGaugeItem {
  // gauge_name is stripped from the public wallboard payload.
  gauge_code: string; gauge_name?: string; gauge_type: string;
  calibration_due_date: string; days_overdue: number;
}

export interface PendingChangeItem {
  machine_code: string; area_code: string; status: string;
  reasons: string[]; created_at: string | null;
}

export interface ShopFloorPayload {
  server_timestamp: string;
  machine_total: number;
  machine_status_counts: Record<string, number>;
  inspection_status_counts: Record<string, number>;
  inspection_total: number;
  first_pass?: FirstPass;
  areas: TvArea[];
  machines_under_inspection: {
    machine_code: string; area_code: string;
    inspection_number?: string | null; started_at: string | null;
  }[];
  recent_ng_checkpoints: {
    checkpoint_code: string; machine_code: string; area_code: string;
    inspection_number?: string | null; inspection_status: string;
    submitted_at: string | null; recorded_at: string | null;
  }[];
  repeat_defect_machines: {
    machine_code: string; area_code: string; open_alerts: number;
    repeat_ng_count: number; last_alert_at: string | null;
  }[];
  expired_gauge_alerts: PendingSection<ExpiredGaugeItem>;
  pending_change_triggered_fpa: PendingSection<PendingChangeItem>;
  quarantine_holds_count?: number;
  patrol_missed_count?: number;
  iqc_pending_count?: number;
  iqc_rejected_today?: number;
}

/** Colour bucket: green approved, red rejected, amber pending/review/
 *  under-inspection, grey none/closed/inactive. */
export function statusTone(status: string): 'ok' | 'ng' | 'warn' | 'info' | 'muted' {
  switch (status) {
    case 'APPROVED': return 'ok';
    case 'REJECTED': return 'ng';
    case 'PENDING':
    case 'UNDER_REVIEW': return 'warn';
    // Distinct from Under Review (amber, awaiting a decision):
    // Under Inspection is work in progress, shown lime/info.
    case 'UNDER_INSPECTION': return 'info';
    default: return 'muted';
  }
}

/** Tile tone for a machine: an active quarantine HOLD overrides the
 *  latest-inspection tone — a held machine must read red (NG/hold),
 *  never green just because its latest FPA was APPROVED. */
export function machineTone(
  m: Pick<TvMachine, 'display_status' | 'quarantine_holds_count'>,
): ReturnType<typeof statusTone> {
  return (m.quarantine_holds_count ?? 0) > 0 ? 'ng' : statusTone(m.display_status);
}

export function statusLabel(status: string): string {
  switch (status) {
    case 'APPROVED': return 'Approved';
    case 'REJECTED': return 'Rejected';
    case 'PENDING': return 'Pending';
    case 'UNDER_REVIEW': return 'Under Review';
    case 'UNDER_INSPECTION': return 'Under Inspection';
    case 'CLOSED': return 'Closed';
    case 'INACTIVE': return 'Inactive';
    case 'NONE': return 'No Inspection';
    default: return status;
  }
}

export const DEFAULT_REFRESH_SECONDS = 15;
export const MIN_REFRESH_SECONDS = 5;
export const MAX_REFRESH_SECONDS = 300;

/** Parse ?refresh=<seconds> (clamped); invalid/absent → default. */
export function parseRefreshSeconds(raw: string | null): number {
  const n = raw === null ? NaN : Number(raw);
  if (!Number.isFinite(n) || n <= 0) return DEFAULT_REFRESH_SECONDS;
  return Math.min(MAX_REFRESH_SECONDS,
    Math.max(MIN_REFRESH_SECONDS, Math.round(n)));
}

/** Parse ?rotate=<seconds>; 0/absent/invalid → rotation off. */
export function parseRotateSeconds(raw: string | null): number {
  const n = raw === null ? NaN : Number(raw);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return Math.min(600, Math.max(5, Math.round(n)));
}

/** Delay before the next poll: refresh interval on success; exponential
 *  backoff (interval × 2^failures, capped at 8× / 120s) on failure, so a
 *  dropped connection auto-reconnects without hammering the API. */
export function nextPollDelayMs(refreshSeconds: number,
                                consecutiveFailures: number): number {
  const base = refreshSeconds * 1000;
  if (consecutiveFailures <= 0) return base;
  return Math.min(base * 2 ** consecutiveFailures, 8 * base, 120_000);
}

/** Data is stale when no successful fetch landed within 2.5 refresh
 *  intervals (or ever). The TV banner must show this visibly. */
export function isStale(lastSuccessMs: number | null, nowMs: number,
                        refreshSeconds: number): boolean {
  if (lastSuccessMs === null) return true;
  return nowMs - lastSuccessMs > refreshSeconds * 1000 * 2.5;
}

export type ConnectionState = 'connecting' | 'live' | 'reconnecting' | 'stale';

export function connectionState(hasData: boolean, failures: number,
                                lastSuccessMs: number | null, nowMs: number,
                                refreshSeconds: number): ConnectionState {
  if (!hasData) return failures > 0 ? 'reconnecting' : 'connecting';
  if (isStale(lastSuccessMs, nowMs, refreshSeconds)) return 'stale';
  return failures > 0 ? 'reconnecting' : 'live';
}

/** Rotation cycles ALL → each area → ALL … Unknown current → ALL. */
export function nextRotationView(current: string, areaCodes: string[]): string {
  const views = ['ALL', ...areaCodes];
  const idx = views.indexOf(current);
  return views[(idx + 1) % views.length] ?? 'ALL';
}

export function visibleAreas(payload: ShopFloorPayload,
                             view: string): TvArea[] {
  if (view === 'ALL') return payload.areas;
  const filtered = payload.areas.filter((a) => a.area_code === view);
  return filtered.length ? filtered : payload.areas;
}

/** View actually shown: an unknown ?area= code falls back to ALL (and the
 *  chip highlight must agree with what is on screen). */
export function effectiveView(payload: ShopFloorPayload, view: string): string {
  return view === 'ALL' || payload.areas.some((a) => a.area_code === view)
    ? view : 'ALL';
}

/**
 * Per-area header counts. Every bucket is named so the figures reconcile
 * with the area machine total (approved+rejected+pending/under-review+
 * under-inspection+no/closed/inactive = total), same buckets as the
 * top count cards.
 */
export function areaCountSummary(counts: Record<string, number>,
                                 total: number): string {
  const n = (k: string) => counts[k] ?? 0;
  return `${n('APPROVED')} approved · ${n('REJECTED')} rejected · `
    + `${n('PENDING') + n('UNDER_REVIEW')} pending/under review · `
    + `${n('UNDER_INSPECTION')} under inspection · `
    + `${n('NONE') + n('CLOSED') + n('INACTIVE')} no/closed/inactive · `
    + `${total} machines`;
}
