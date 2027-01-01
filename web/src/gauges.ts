/**
 * Gauge Calibration Tracker — web types + pure helpers.
 * Calibration status is derived by the backend (VALID through the due
 * date inclusive); the UI never invents intervals or statuses.
 */
import { fmtDateIST, istToday } from './dates';
export type CalibrationStatus = 'VALID' | 'EXPIRED' | 'INACTIVE' | 'NO_CALIBRATION';

export interface Gauge {
  id: string;
  code: string;
  name: string;
  gauge_type: string;
  serial_number: string | null;
  range_min: number | null;
  range_max: number | null;
  range_unit: string | null;
  resolution: number | null;
  resolution_unit: string | null;
  certificate_number: string | null;
  last_calibration_date: string | null;
  calibration_due_date: string | null;
  calibration_status: CalibrationStatus;
  days_until_due: number | null;
  is_active: boolean;
  usable: boolean;
  notes: string | null;
  version: number;
}

export interface CalibrationRecord {
  id: string;
  gauge_id: string;
  certificate_number: string;
  calibration_date: string;
  due_date: string;
  calibrated_by: string | null;
  notes: string | null;
  certificate: {
    file_name: string | null;
    content_type: string | null;
    size_bytes: number | null;
    sha256: string | null;
    version: number;
    download_url: string | null;
  } | null;
  created_at: string | null;
  gauge?: Gauge;
}

export interface GaugeUsage {
  id: string;
  gauge_id: string;
  inspection_id: string;
  inspection_number: string | null;
  inspection_status: string | null;
  checkpoint_code: string | null;
  measurement_value: number | null;
  measurement_unit: string | null;
  snapshot: {
    gauge_code?: string;
    certificate_number?: string | null;
    calibration_due_date?: string | null;
    calibration_status_at_use?: string;
  };
  used_at: string | null;
}

export const STATUS_LABEL: Record<CalibrationStatus, string> = {
  VALID: 'Valid',
  EXPIRED: 'Calibration Expired',
  INACTIVE: 'Inactive',
  NO_CALIBRATION: 'No calibration',
};

export function statusPillClass(status: CalibrationStatus): string {
  return status === 'VALID' ? 'pill-ok'
    : status === 'EXPIRED' ? 'pill-ng'
    : status === 'NO_CALIBRATION' ? 'pill-warn' : 'pill-muted';
}

/** Plant calendar date is IST — UTC "today" lags 5.5h and wrongly
 * allowed tomorrow-IST calibration dates / flagged due dates. */
export function utcToday(now: Date = new Date()): string {
  return istToday(now);
}
export const istTodayGauge = istToday;

/** VALID but due within the caller's reminder window — warn, don't block. */
export function isDueSoon(
  g: Pick<Gauge, 'calibration_status' | 'days_until_due'>, windowDays: number,
): boolean {
  return g.calibration_status === 'VALID' && g.days_until_due != null
    && g.days_until_due >= 0 && g.days_until_due <= windowDays;
}

export function expiryPillClass(g: Gauge, windowDays: number): string {
  return isDueSoon(g, windowDays) ? 'pill-warn' : statusPillClass(g.calibration_status);
}

export const CERTIFICATE_MAX_BYTES = 10 * 1024 * 1024;
const CERTIFICATE_TYPES = ['application/pdf', 'image/jpeg', 'image/png'];

/** Mirror of the backend certificate upload rules (type/size/empty). */
export function validateCertificateFile(f: { type: string; size: number }): string | null {
  if (!CERTIFICATE_TYPES.includes(f.type)) return 'Only PDF/JPEG/PNG certificates allowed.';
  if (f.size === 0) return 'Certificate file is empty.';
  if (f.size > CERTIFICATE_MAX_BYTES) return 'Certificate file too large (max 10 MB).';
  return null;
}

export function validateRenewForm(f: {
  certificate_number: string; calibration_date: string; due_date: string;
}, today: string = utcToday()): string | null {
  if (!f.certificate_number.trim() || !f.calibration_date || !f.due_date)
    return 'Certificate number, calibration date and due date are required.';
  if (f.calibration_date > today)
    return 'Calibration date cannot be in the future.';
  if (f.due_date < f.calibration_date)
    return 'Due date must be on/after the calibration date.';
  return null;
}

export function dueLabel(g: Gauge): string {
  if (!g.calibration_due_date) return '—';
  if (g.days_until_due == null) return fmtDateIST(g.calibration_due_date);
  if (g.days_until_due < 0) return `${fmtDateIST(g.calibration_due_date)} (${-g.days_until_due}d overdue)`;
  if (g.days_until_due === 0) return `${fmtDateIST(g.calibration_due_date)} (due today)`;
  return `${fmtDateIST(g.calibration_due_date)} (in ${g.days_until_due}d)`;
}

export function rangeLabel(g: Gauge): string {
  if (g.range_min == null && g.range_max == null) return '—';
  return `${g.range_min ?? '—'}–${g.range_max ?? '—'} ${g.range_unit ?? ''}`.trim();
}

/** Parse an optional numeric form field; '' -> null, garbage -> NaN. */
export function optNumber(raw: string): number | null {
  const v = raw.trim();
  if (v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : NaN;
}

export function validateGaugeForm(f: {
  code: string; name: string; gauge_type: string;
  range_min: string; range_max: string; resolution: string;
  certificate_number: string; last_calibration_date: string;
  calibration_due_date: string; calibrated_by?: string;
}, isNew: boolean, today: string = utcToday()): string | null {
  if (isNew && !f.code.trim()) return 'Gauge ID/code is required.';
  if (!f.name.trim()) return 'Gauge name is required.';
  if (!f.gauge_type.trim()) return 'Gauge type is required.';
  const lo = optNumber(f.range_min);
  const hi = optNumber(f.range_max);
  if (Number.isNaN(lo) || Number.isNaN(hi)) return 'Measurement range must be numeric.';
  if (lo != null && hi != null && lo > hi) return 'Range min must be ≤ range max.';
  const res = optNumber(f.resolution);
  if (Number.isNaN(res) || (res != null && res <= 0)) return 'Resolution must be a positive number.';
  const cal = [f.certificate_number.trim(), f.last_calibration_date, f.calibration_due_date];
  if (cal.some(Boolean) && !cal.every(Boolean))
    return 'Initial calibration needs certificate number, calibration date and due date together.';
  // Agency alone would be silently dropped by the backend create.
  if ((f.calibrated_by ?? '').trim() && !cal.every(Boolean))
    return 'Calibrated-by needs the initial calibration certificate and dates too.';
  if (f.last_calibration_date && f.last_calibration_date > today)
    return 'Calibration date cannot be in the future.';
  if (f.last_calibration_date && f.calibration_due_date
      && f.calibration_due_date < f.last_calibration_date)
    return 'Calibration due date must be on/after the calibration date.';
  return null;
}
