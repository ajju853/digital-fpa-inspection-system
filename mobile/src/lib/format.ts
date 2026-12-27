/**
 * Display formatting for Liquid Precision screens: human role labels,
 * IST date-group headings (Today / Yesterday / date) and the IST greeting.
 * Pure logic, unit-tested in __tests__/liquid-precision.test.ts.
 *
 * Conventions match src/lib/dates.ts: backend timestamps are UTC, naive
 * datetimes are read as UTC, date-only values (YYYY-MM-DD) are calendar
 * dates that never shift a day, and all day boundaries are Asia/Kolkata —
 * never the device timezone.
 */

import { isValidCalendarDate } from './dates';

const IST = 'Asia/Kolkata';

/** ADMINISTRATOR -> "Administrator", QUALITY_ENGINEER -> "Quality Engineer". */
export function formatRoleLabel(role?: string | null): string {
  const s = (role || '').trim();
  if (!s) return '';
  return s.toLowerCase().split(/[_\s]+/).filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

/** ["INSPECTOR", "QUALITY_ENGINEER"] -> "Inspector · Quality Engineer".
 *  Order preserved, blanks dropped, duplicates (case-insensitive) removed.
 *  Returns '' when there is nothing to show, so callers keep their fallback. */
export function formatRoles(
  roles?: readonly (string | null | undefined)[] | null,
  separator = ' · ',
): string {
  if (!roles?.length) return '';
  const seen = new Set<string>();
  const labels: string[] = [];
  for (const role of roles) {
    const label = formatRoleLabel(role);
    const key = label.toLowerCase();
    if (label && !seen.has(key)) { seen.add(key); labels.push(label); }
  }
  return labels.join(separator);
}

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const DATE_PREFIX = /^(\d{4})-(\d{2})-(\d{2})(?=[T ]|$)/;
const HAS_OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/i;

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

/** IST calendar-day key (YYYY-MM-DD) for an instant. */
function istDayKey(d: Date): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: IST, year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

const dayLabelFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST, day: 'numeric', month: 'short', year: 'numeric',
});

/**
 * History/list group heading for a timestamp, by IST calendar day:
 * "Today", "Yesterday", otherwise e.g. "26 Dec 2026".
 * `now` is injectable for tests; missing/invalid input -> "Unknown date".
 */
export function dateGroupLabel(
  iso?: string | number | Date | null,
  now?: string | number | Date | null,
): string {
  const d = toDate(iso);
  if (!d) return 'Unknown date';
  const ref = toDate(now) ?? new Date();
  const dayMs = 24 * 60 * 60 * 1000;
  const toUtcDay = (key: string) => {
    const [y, m, dd] = key.split('-').map(Number);
    return Date.UTC(y, m - 1, dd);
  };
  const diffDays = Math.round((toUtcDay(istDayKey(ref)) - toUtcDay(istDayKey(d))) / dayMs);
  if (diffDays === 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  return dayLabelFmt.format(d);
}

/** "Good morning" (<12:00 IST) / "Good afternoon" (<17:00) / "Good evening".
 *  `now` is injectable for tests; invalid input falls back to the real clock. */
export function greetingIST(now?: string | number | Date | null): string {
  const d = toDate(now) ?? new Date();
  const hourPart = new Intl.DateTimeFormat('en-GB', {
    timeZone: IST, hour: '2-digit', hourCycle: 'h23',
  }).formatToParts(d).find((p) => p.type === 'hour')?.value;
  const hour = Number(hourPart ?? '0') % 24;
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

/** Backend notification titles embed "FPA FPA-2026-000001 …" (the word
 * FPA + the FPA-prefixed inspection number). Collapse the duplicate
 * prefix for display only; the stored title is untouched. */
export function stripDuplicateFpaPrefix(text?: string | null): string {
  return (text ?? '').replace(/\bFPA\s+(FPA-)/gi, '$1');
}

/**
 * Greeting name with the role suffix de-duplicated: a full name that
 * already embeds the role ("Demo Quality Engineer", role "Quality
 * Engineer") renders concise ("Demo QE") instead of repeating
 * "· Quality Engineer". Names without the role keep the suffix.
 */
export function greetingDisplayName(
  fullName?: string | null,
  username?: string | null,
  roleLabel?: string | null,
): string {
  const full = (fullName || '').trim();
  const name = full || (username || '').trim() || '—';
  const role = (roleLabel || '').trim();
  if (!role) return name;
  // Username fallback ("inspector01") is not a name embedding the role.
  if (!full) return `${name} · ${role}`;
  const abbrev: Record<string, string> = {
    'quality engineer': 'QE', 'quality manager': 'QM',
  };
  for (const part of role.split('·').map((x) => x.trim()).filter(Boolean)) {
    const m = new RegExp(`\\b${part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').exec(name);
    const idx = m ? m.index : -1;
    if (idx >= 0) {
      const short = abbrev[part.toLowerCase()];
      return short
        ? (name.slice(0, idx) + short + name.slice(idx + part.length)).trim()
        : name;
    }
  }
  return `${name} · ${role}`;
}

/** "27 Dec 2026" in IST for hero bento dates, '' for missing/invalid. */
export function formatDateWithYearIST(value?: string | number | Date | null): string {
  const d = toDate(value);
  return d ? dayLabelFmt.format(d) : '';
}
