import { describe, expect, it } from 'vitest';
import inspectionsSrc from './pages/Inspections.tsx?raw';
import { fmtDateTimeIST } from './dates';

// Register (inspections list) regressions — static-source assertions in the
// same style as ui-audit.test.ts (no DOM in this suite).
describe('inspection register', () => {
  it('drafts never show created_at as a submitted time', () => {
    expect(inspectionsSrc).not.toContain('fmtDate(r.submitted_at ?? r.created_at)');
    expect(inspectionsSrc).toContain('Not submitted');
    expect(inspectionsSrc).toContain('Created {fmtDate(r.created_at)}');
  });

  it('search input is capped at the API limit so it cannot 422 the list', () => {
    // Backend: search: str | None = Query(None, max_length=120)
    expect(inspectionsSrc).toContain('maxLength={120}');
  });

  it('date filter uses full IST calendar-day bounds incl. the last second', () => {
    expect(inspectionsSrc).toContain('`${dateFrom}T00:00:00+05:30`');
    expect(inspectionsSrc).toContain('`${dateTo}T23:59:59.999999+05:30`');
  });

  it('submitted times render in IST DD/MM/YYYY, HH:mm', () => {
    // 20:00 UTC = 01:30 IST next day — the register must show the IST day.
    expect(fmtDateTimeIST('2026-12-26T20:00:00Z')).toBe('27/12/2026, 01:30');
    expect(inspectionsSrc).toContain('fmtDate(r.submitted_at)');
  });

  it('pager cannot push the same cursor twice while fetching', () => {
    expect(inspectionsSrc).toContain('disabled={!q.data?.has_more || q.isFetching}');
    expect(inspectionsSrc).toContain('c[c.length - 1] === next ? c : [...c, next]');
    expect(inspectionsSrc).toContain('disabled={cursors.length <= 1 || q.isFetching}');
  });

  it('clear search & dates also clears the debounced term, keeps dashboard window', () => {
    expect(inspectionsSrc).toContain("setSearch(''); setDebouncedSearch('');");
    expect(inspectionsSrc).toContain('{hasSearchOrDates && (');
  });

  it('status pills and table overflow containment stay in place', () => {
    expect(inspectionsSrc).toContain('<StatusPill status={r.status} />');
    expect(inspectionsSrc).toContain('className="table-wrap"');
    expect(inspectionsSrc).toContain("style={{ flexWrap: 'wrap' }}");
  });
});
