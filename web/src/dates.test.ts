import { describe, expect, it } from 'vitest';
import {
  addDays, fillTrendDays, fmtDateIST, fmtDateTimeIST, fmtTimeIST,
  istToday, istWindowStartISO,
} from './dates';

describe('IST date formatting (DD/MM/YYYY, Asia/Kolkata)', () => {
  it('converts UTC timestamps to IST DD/MM/YYYY, HH:mm', () => {
    // 10:00 UTC = 15:30 IST
    expect(fmtDateTimeIST('2026-12-26T10:00:00Z')).toBe('26/12/2026, 15:30');
    expect(fmtDateIST('2026-12-26T10:00:00Z')).toBe('26/12/2026');
    expect(fmtTimeIST('2026-12-26T10:00:00Z')).toBe('15:30');
  });
  it('rolls the calendar day forward when IST crosses midnight', () => {
    // 20:00 UTC 26 Dec = 01:30 IST 27 Dec
    expect(fmtDateTimeIST('2026-12-26T20:00:00Z')).toBe('27/12/2026, 01:30');
    expect(fmtDateIST('2026-12-26T20:00:00Z')).toBe('27/12/2026');
  });
  it('treats naive backend datetimes as UTC', () => {
    expect(fmtDateTimeIST('2026-12-26T10:00:00')).toBe('26/12/2026, 15:30');
  });
  it('never shifts date-only calendar dates', () => {
    expect(fmtDateIST('2026-12-05')).toBe('05/12/2026');
    expect(fmtDateTimeIST('2026-12-05')).toBe('05/12/2026');
  });
  it('is null/invalid safe', () => {
    expect(fmtDateTimeIST(null)).toBe('—');
    expect(fmtDateIST(undefined)).toBe('—');
    expect(fmtTimeIST('')).toBe('—');
    expect(fmtDateIST('not-a-date')).toBe('—');
  });
});

describe('IST trend window', () => {
  const now = new Date('2026-12-26T10:00:00Z'); // 15:30 IST, 26 Dec
  it('istToday uses the IST calendar day', () => {
    expect(istToday(now)).toBe('2026-12-26');
    expect(istToday(new Date('2026-12-26T20:00:00Z'))).toBe('2026-12-27');
  });
  it('window start is IST midnight 29 days before today for a 30-day range', () => {
    // 27 Nov 2026 00:00 IST = 26 Nov 18:30 UTC
    expect(istWindowStartISO(30, now)).toBe('2026-11-26T18:30:00.000Z');
    expect(addDays('2026-12-26', -29)).toBe('2026-11-27');
  });
  it('zero-fills missing days through today instead of ending at last data', () => {
    const trend = [{ date: '2026-12-05', total: 4, by_status: { APPROVED: 4 } }];
    const filled = fillTrendDays(trend, 30, now);
    expect(filled).toHaveLength(30);
    expect(filled[0].date).toBe('2026-11-27');
    expect(filled[filled.length - 1]).toEqual({ date: '2026-12-26', total: 0, by_status: {} });
    expect(filled.find((d) => d.date === '2026-12-05')?.total).toBe(4);
  });
  it('all-time fill runs first data day through today; empty stays empty', () => {
    const filled = fillTrendDays([{ date: '2026-12-24', total: 1, by_status: {} }], null, now);
    expect(filled.map((d) => d.date)).toEqual(['2026-12-24', '2026-12-25', '2026-12-26']);
    expect(fillTrendDays([], null, now)).toEqual([]);
  });
});
