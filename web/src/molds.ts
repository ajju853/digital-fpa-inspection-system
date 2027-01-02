/**
 * Mold Life & Shot-Count PM (Module 5) — web types + pure helpers.
 * Honest data: total_shots null = UNINITIALIZED / No Data, never 0.
 * Numbers are en-IN grouped; dates are IST (backend shift_date).
 */
export type MoldStatus = 'ACTIVE' | 'PM_DUE' | 'IN_PM' | 'RETIRED';
export type PmLockMode = 'WARN' | 'BLOCK';

export interface Mold {
  id: string;
  mold_code: string;
  name: string | null;
  part_id: string | null;
  part_number: string | null;
  cavity_count: number;
  pm_interval_shots: number | null;
  rated_life_shots: number | null;
  total_shots: number | null;
  total_shots_state: 'UNINITIALIZED' | 'INITIALIZED';
  shots_since_pm: number | null;
  pm_percent: number | null;
  life_percent: number | null;
  pm_lock_mode: PmLockMode;
  status: MoldStatus;
  is_demo: boolean;
  notes: string | null;
  mounted_machine_id: string | null;
  mounted_machine_code: string | null;
  version: number;
}

export interface CsvImportResult {
  imported: number;
  duplicates: number;
  errors: { line: number; error: string }[];
}

/** en-IN grouping (1,00,000), null = No Data. */
export function fmtShots(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'No Data';
  return value.toLocaleString('en-IN');
}

export function totalShotsLabel(mold: Pick<Mold, 'total_shots' | 'total_shots_state'>): string {
  if (mold.total_shots === null || mold.total_shots_state === 'UNINITIALIZED') {
    return 'UNINITIALIZED — No Data';
  }
  return fmtShots(mold.total_shots);
}

/** Bar width clamped 0–100; null percent = no bar (No Data). */
export function barWidth(percent: number | null | undefined): number | null {
  if (percent === null || percent === undefined || Number.isNaN(percent)) return null;
  return Math.max(0, Math.min(100, percent));
}

/** Semantic PM band: >=100 overdue (red), >=80 warn (amber), else ok. */
export function pmBand(percent: number | null | undefined): 'ok' | 'warn' | 'ng' | 'muted' {
  if (percent === null || percent === undefined) return 'muted';
  if (percent >= 100) return 'ng';
  if (percent >= 80) return 'warn';
  return 'ok';
}

export function pmAlertLabel(percent: number | null | undefined): string | null {
  if (percent === null || percent === undefined) return null;
  if (percent >= 100) return 'PM OVERDUE';
  if (percent >= 95) return 'PLAN PM';
  if (percent >= 80) return 'WARN — 80% of PM interval';
  return null;
}

export function statusPillClass(status: MoldStatus): string {
  return status === 'ACTIVE' ? 'pill-ok'
    : status === 'PM_DUE' ? 'pill-ng'
    : status === 'IN_PM' ? 'pill-warn' : 'pill-muted';
}

export const CSV_TEMPLATE =
  'mold_code,shift_date,shift_code,delta_shots,client_event_id,observation_tag,machine_code\n'
  + 'MOLD-001,2027-01-02,A,1200,csv-20270102-a-mold001,OK,MLD-01\n';

export const PLC_CANONICAL =
  '<mold_id>:<client_event_id>:<delta_shots>:<shift_date>:<shift_code>';
