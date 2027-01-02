/**
 * COPQ Cockpit (Module 3) mobile read model — pure logic, unit-tested.
 * Backend money is a decimal string or null; null = UNPRICED, rendered
 * "No Data (N events)", never ₹0. ₹ grouping is en-IN (₹3,42,800).
 */
import { api } from './api';

export interface CopqCategoryTotal {
  total_inr: string | null;
  event_count: number;
  priced_count: number;
  unpriced_count: number;
}
export interface CopqTopDriver {
  key: string;
  label: string;
  total_inr: string | null;
  event_count: number;
  unpriced_count: number;
  share_pct: number | null;
}
export interface CopqSummary {
  period: string;
  date_from: string;
  date_to: string;
  fy_label: string;
  total_inr: string | null;
  event_count: number;
  priced_count: number;
  unpriced_count: number;
  demo_costs: boolean;
  by_category: Record<string, CopqCategoryTotal>;
  top_driver: CopqTopDriver | null;
}

export async function fetchCopqSummary(
  period: '7d' | '30d' | 'quarter' | 'fy' = '30d',
): Promise<CopqSummary> {
  return api<CopqSummary>(`/copq/summary?period=${period}`);
}

/** ₹ with Indian digit grouping; null stays honest No Data. */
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

/** Total label via the caller's No Data template ({count} events). */
export function totalLabel(
  totalInr: string | null | undefined,
  eventCount: number,
  noDataTemplate: (count: number) => string,
): string {
  if (totalInr === null || totalInr === undefined) {
    return noDataTemplate(eventCount);
  }
  return fmtINR(totalInr);
}

/** Top-driver bar width % of priced total (share), clamped 0-100. */
export function topDriverBarPct(driver: CopqTopDriver | null): number {
  if (!driver || driver.share_pct === null
      || !Number.isFinite(driver.share_pct)) return 0;
  return Math.max(0, Math.min(100, driver.share_pct));
}
