/** Central date formatting: Asia/Kolkata, DD/MM/YYYY (HH:mm 24h when time shown).
 * Backend timestamps are UTC; never format with device locale/timezone.
 * Date-only values (YYYY-MM-DD) are calendar dates and never shift a day;
 * naive datetimes are UTC (backend stores UTC), matching web/src/dates.ts. */
export const APP_TIME_ZONE = 'Asia/Kolkata';

const dateFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: APP_TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric',
});
const dateTimeFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: APP_TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

const shortDateFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: APP_TIME_ZONE, day: 'numeric', month: 'short',
});
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const DATE_PREFIX = /^(\d{4})-(\d{2})-(\d{2})(?=[T ]|$)/;
const HAS_OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/** Real calendar date? JS Date silently rolls 2026-02-31 over to 3 Mar,
 * so impossible dates must be rejected before parsing/echoing them. */
export function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (month < 1 || month > 12 || day < 1) return false;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const daysInMonth = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return day <= daysInMonth[month - 1];
}

/** Strict YYYY-MM-DD calendar date (GRN expiry): rejects
 * '2026-13-99', '31-12-2026', free text — the server 422s those. */
export function isValidDateOnlyString(value: string): boolean {
  const m = DATE_ONLY.exec((value ?? '').trim());
  return !!m && isValidCalendarDate(Number(m[1]), Number(m[2]), Number(m[3]));
}

function toDate(value?: string | number | Date | null): Date | null {
  if (value == null || value === '') return null;
  if (value instanceof Date || typeof value === 'number') {
    const d = value instanceof Date ? value : new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const s = value.trim();
  const p = DATE_PREFIX.exec(s);
  if (p && !isValidCalendarDate(Number(p[1]), Number(p[2]), Number(p[3]))) return null;
  const m = DATE_ONLY.exec(s);
  if (m) {
    // Noon UTC keeps the calendar date intact in IST.
    return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12));
  }
  const d = new Date(HAS_OFFSET.test(s) ? s : `${s.replace(' ', 'T')}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** DD/MM/YYYY in IST, '—' for missing/invalid. Date-only never shifts. */
export function formatDateIST(value?: string | number | Date | null): string {
  if (typeof value === 'string') {
    const m = DATE_ONLY.exec(value.trim());
    if (m) {
      return isValidCalendarDate(Number(m[1]), Number(m[2]), Number(m[3]))
        ? `${m[3]}/${m[2]}/${m[1]}` : '—';
    }
  }
  const d = toDate(value);
  return d ? dateFmt.format(d) : '—';
}

/** DD/MM/YYYY HH:mm (24h) in IST, '—' for missing/invalid. */
export function formatDateTimeIST(value?: string | number | Date | null): string {
  if (typeof value === 'string' && DATE_ONLY.test(value.trim())) {
    return formatDateIST(value);
  }
  const d = toDate(value);
  // en-GB joins date/time with ', ' — normalise to a single space.
  return d ? dateTimeFmt.format(d).replace(', ', ' ') : '—';
}

/** Compact '27 Dec' in IST for list rows, '' for missing/invalid. */
export function formatDateShortIST(value?: string | number | Date | null): string {
  const d = toDate(value);
  return d ? shortDateFmt.format(d) : '';
}

const shortDateTimeFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: APP_TIME_ZONE, day: 'numeric', month: 'short',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

/** Compact '17 Jan · 21:09' in IST for list meta, '' for missing/invalid. */
export function formatDateTimeShortIST(value?: string | number | Date | null): string {
  if (typeof value === 'string' && DATE_ONLY.test(value.trim())) {
    return formatDateShortIST(value);
  }
  const d = toDate(value);
  if (!d) return '';
  const parts = Object.fromEntries(shortDateTimeFmt.formatToParts(d).map((x) => [x.type, x.value]));
  return `${parts.day} ${parts.month} · ${parts.hour}:${parts.minute}`;
}
