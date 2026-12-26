// Central date/time formatting for the whole portal.
//
// Every displayed date is Asia/Kolkata (IST) in DD/MM/YYYY, with HH:mm
// (24-hour) wherever a time is shown — regardless of the viewer's own
// timezone. Backend timestamps are UTC ISO strings; date-only values
// (YYYY-MM-DD, e.g. trend buckets / calibration dates) are calendar dates
// and must never shift a day through timezone conversion.

export const IST_TIME_ZONE = 'Asia/Kolkata';

const dateTimeFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const dateFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric',
});
const timeFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TIME_ZONE, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const HAS_OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/** Parse an API value. Naive datetimes are UTC (backend stores UTC). */
function parse(value: string | number | Date): Date | null {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  if (typeof value === 'number') {
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const s = value.trim();
  const m = DATE_ONLY.exec(s);
  if (m) {
    // Noon UTC keeps the calendar date intact in IST (and everywhere UTC-12..+11).
    return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12));
  }
  const d = new Date(HAS_OFFSET.test(s) ? s : `${s.replace(' ', 'T')}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

type DateInput = string | number | Date | null | undefined;

/** DD/MM/YYYY, HH:mm in Asia/Kolkata. Date-only input shows just the date. */
export function fmtDateTimeIST(value: DateInput): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string' && DATE_ONLY.test(value.trim())) return fmtDateIST(value);
  const d = parse(value);
  return d ? dateTimeFmt.format(d).replace(',', ',') : '—';
}

/** DD/MM/YYYY in Asia/Kolkata (date-only input never shifts day). */
export function fmtDateIST(value: DateInput): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') {
    const m = DATE_ONLY.exec(value.trim());
    if (m) return `${m[3]}/${m[2]}/${m[1]}`;
  }
  const d = parse(value);
  return d ? dateFmt.format(d) : '—';
}

/** HH:mm (24-hour) in Asia/Kolkata. */
export function fmtTimeIST(value: DateInput): string {
  if (value === null || value === undefined || value === '') return '—';
  const d = parse(value);
  return d ? timeFmt.format(d) : '—';
}

/* ---------------- IST calendar helpers (trend window) ---------------- */

const istPartsFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST_TIME_ZONE, year: 'numeric', month: '2-digit', day: '2-digit',
});

/** Today's calendar date in IST as YYYY-MM-DD. */
export function istToday(now: Date = new Date()): string {
  const parts = Object.fromEntries(
    istPartsFmt.formatToParts(now).map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}`;
}

/** Add days to a YYYY-MM-DD calendar date (pure calendar arithmetic). */
export function addDays(dateOnly: string, days: number): string {
  const m = DATE_ONLY.exec(dateOnly);
  if (!m) return dateOnly;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + days));
  return d.toISOString().slice(0, 10);
}

/**
 * UTC ISO instant of IST midnight at the start of the window covering the
 * last `days` IST calendar days including today (for API date_from).
 */
export function istWindowStartISO(days: number, now: Date = new Date()): string {
  const start = addDays(istToday(now), -(days - 1));
  // IST is UTC+05:30 year-round (no DST).
  return new Date(`${start}T00:00:00+05:30`).toISOString();
}

export interface TrendDay { date: string; total: number; by_status: Record<string, number>; }

/**
 * Zero-fill a daily trend so the chart axis spans the full window up to
 * today (IST) instead of silently ending at the last day that has data.
 * `days` null = all time: fill from the first data day through today
 * (capped at 366 days to keep the axis sane).
 */
export function fillTrendDays(trend: TrendDay[], days: number | null, now: Date = new Date()): TrendDay[] {
  const today = istToday(now);
  const byDate = new Map(trend.map((t) => [t.date, t]));
  let start: string;
  if (days !== null) {
    start = addDays(today, -(days - 1));
  } else if (trend.length > 0) {
    start = trend.map((t) => t.date).sort()[0];
    if (start < addDays(today, -365)) start = addDays(today, -365);
  } else {
    return [];
  }
  const out: TrendDay[] = [];
  for (let d = start; d <= today; d = addDays(d, 1)) {
    out.push(byDate.get(d) ?? { date: d, total: 0, by_status: {} });
  }
  return out;
}
