/* COPQ Cockpit (Module 3) shared types + honest-money formatting.
 * Backend sends money as decimal strings or null. Null means the
 * event/period is UNPRICED — render "No Data (N events)", never ₹0.
 * ₹ grouping is en-IN (₹3,42,800), numerals tabular via CSS. */

export type CopqPeriod = '7d' | '30d' | 'quarter' | 'fy';
export const COPQ_PERIODS: { value: CopqPeriod; label: string }[] = [
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: 'quarter', label: 'FY quarter' },
  { value: 'fy', label: 'Financial year' },
];

export interface CopqCategoryTotal {
  total_inr: string | null;
  event_count: number;
  priced_count: number;
  unpriced_count: number;
}
export interface CopqParetoRow {
  key: string;
  label: string;
  total_inr: string | null;
  event_count: number;
  priced_count: number;
  unpriced_count: number;
  share_pct: number | null;
  cumulative_pct: number | null;
}
export interface CopqSummary {
  period: CopqPeriod;
  date_from: string;
  date_to: string;
  fy_label: string;
  timezone: string;
  total_inr: string | null;
  event_count: number;
  priced_count: number;
  unpriced_count: number;
  demo_costs: boolean;
  by_category: Record<string, CopqCategoryTotal>;
  by_bucket: Record<string, { total_inr: string | null; event_count: number; unpriced_count: number }>;
  top_driver: CopqParetoRow | null;
}
export interface CopqPareto {
  period: CopqPeriod;
  group_by: string;
  total_inr: string | null;
  priced_count: number;
  unpriced_count: number;
  demo_costs: boolean;
  rows: CopqParetoRow[];
}
export interface CopqLedgerEntry {
  id: string;
  failure_bucket: string;
  cost_category: string;
  part_number: string | null;
  machine_code: string | null;
  defect_label: string | null;
  qty: string;
  hours: string | null;
  unit_cost_snapshot: string | null;
  total_inr: string | null;
  cost_status: 'PRICED' | 'UNPRICED';
  is_demo: boolean;
  event_date: string;
}
export interface PartCostMaster {
  id: string;
  part_id: string;
  part_number: string | null;
  part_name: string | null;
  standard_cost_inr: string;
  salvage_value_inr: string;
  effective_from: string;
  is_demo: boolean;
}
export interface CopqRate {
  id: string;
  rate_type: string;
  area_id: string | null;
  area_name: string | null;
  rate_inr_per_hr: string;
  effective_from: string;
  is_demo: boolean;
}

/** ₹ with Indian digit grouping; null/NaN stays honest No Data. */
export function fmtINR(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return 'No Data';
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return 'No Data';
  const formatted = new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: Number.isInteger(n) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(n);
  return `₹${formatted}`;
}

/** Period/category total label: priced total, else No Data (N events). */
export function totalLabel(
  totalInr: string | null | undefined,
  eventCount: number,
): string {
  if (totalInr === null || totalInr === undefined) {
    return `No Data (${eventCount} event${eventCount === 1 ? '' : 's'})`;
  }
  return fmtINR(totalInr);
}

export function unpricedLabel(count: number): string {
  return count === 1 ? '1 UNPRICED event' : `${count} UNPRICED events`;
}

/** Pareto bar width % relative to the largest priced row (0 if none). */
export function paretoBarPct(
  row: CopqParetoRow,
  rows: CopqParetoRow[],
): number {
  const totals = rows
    .map((r) => (r.total_inr === null ? 0 : Number(r.total_inr)))
    .filter((n) => Number.isFinite(n) && n > 0);
  if (!totals.length || row.total_inr === null) return 0;
  const max = Math.max(...totals);
  const value = Number(row.total_inr);
  if (!Number.isFinite(value) || max <= 0) return 0;
  return Math.max(2, Math.min(100, (value / max) * 100));
}

export const CATEGORY_LABELS: Record<string, string> = {
  SCRAP: 'Scrap',
  REWORK: 'Rework',
  DOWNTIME: 'Downtime',
  RTV: 'Return to vendor',
  DEBIT_NOTE: 'Debit note',
  SORTING: 'Sorting',
};
