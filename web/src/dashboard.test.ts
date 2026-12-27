import { describe, expect, it } from 'vitest';
import dashboardSrc from './pages/Dashboard.tsx?raw';

// Dashboard UI regression guards (static-source assertions, same approach
// as ui-audit.test.ts / web-fixes.test.ts — no DOM available).

describe('dashboard range window', () => {
  it('all-time sends an explicit epoch window so the trend is not the backend 30-day default', () => {
    expect(dashboardSrc).toContain("range === 'all') return '?date_from=1970-01-01T00%3A00%3A00.000Z'");
  });
  it('ranged windows start at IST midnight covering exactly the labelled days', () => {
    expect(dashboardSrc).toContain('istWindowStartISO(Number(range))');
    expect(dashboardSrc).toContain('fillTrendDays(d.trend');
  });
  it('range switches keep previous data instead of flashing the full skeleton', () => {
    expect(dashboardSrc.match(/placeholderData: keepPreviousData/g)).toHaveLength(2);
    expect(dashboardSrc).toContain('aria-busy={summary.isPlaceholderData}');
  });
});

describe('dashboard empty states', () => {
  it('trend empty state keys off all-zero days, not row count (zero-fill always has rows)', () => {
    expect(dashboardSrc).toContain('const trendHasData = trend.some((t) => t.Total > 0)');
    expect(dashboardSrc).toContain('{!trendHasData');
    expect(dashboardSrc).not.toContain('{trend.length === 0');
  });
  it('area chart has an empty state when every area total is zero', () => {
    expect(dashboardSrc).toContain('const areaHasData = d.by_area.some((a) => a.total > 0)');
    expect(dashboardSrc).toContain('title="No area activity yet"');
  });
  it('hero is the PRD first-pass rate (approved without review / submitted), not approval/decided', () => {
    expect(dashboardSrc).toContain('First-Pass Rate');
    expect(dashboardSrc).toContain('pct(d.first_pass_rate)');
    expect(dashboardSrc).toContain('approved without review');
    expect(dashboardSrc).not.toContain('>Pass Rate<');
  });
  it('donut centre shows total inspections, not "— APPROVED", when nothing is decided', () => {
    expect(dashboardSrc).toContain('d.approval_rate === null');
    expect(dashboardSrc).toContain('>TOTAL</div>');
    expect(dashboardSrc).toContain('>APPROVED</div>');
  });
});

describe('dashboard counts and overflow guards', () => {
  it('counts use Indian digit grouping', () => {
    expect(dashboardSrc).toContain("v.toLocaleString('en-IN')");
    expect(dashboardSrc).toContain('value={num(d.total)}');
    expect((100000).toLocaleString('en-IN')).toBe('1,00,000');
  });
  it('long KPI values shrink and wrap instead of overflowing the card', () => {
    expect(dashboardSrc).toContain("value.length > 7 ? { fontSize: 24, overflowWrap: 'anywhere' }");
  });
  it('feed/mini rows can shrink and wrap long names; status pills never squeeze', () => {
    expect(dashboardSrc).toContain("overflowWrap: 'anywhere'");
    expect(dashboardSrc).toContain("marginLeft: 'auto', flexShrink: 0");
    expect(dashboardSrc).toContain("style={{ flexWrap: 'wrap' }}");
  });
  it('trend axis ticks are DD/MM while the tooltip keeps the full IST date', () => {
    expect(dashboardSrc).toContain('tickFormatter={(v: string) => v.slice(0, 5)}');
    expect(dashboardSrc).toContain('date: fmtDay(t.date)');
  });
  it('DEF-011: Pending/In Review subtext components sum to the card total', () => {
    // Total = UNDER_REVIEW + PENDING + SUBMITTED; the subtext must show
    // those exact components (it previously omitted pending/submitted
    // and showed drafts, which are not in the total).
    expect(dashboardSrc).toContain(
      'const pending = (s.UNDER_REVIEW ?? 0) + (s.PENDING ?? 0) + (s.SUBMITTED ?? 0)');
    expect(dashboardSrc).toContain(
      'nowrap">{num(s.SUBMITTED ?? 0)} submitted</span>');
    expect(dashboardSrc).not.toContain('drafts open');
    const s = { PENDING: 3, UNDER_REVIEW: 5, SUBMITTED: 2, DRAFT: 9 };
    expect(s.PENDING + s.UNDER_REVIEW + s.SUBMITTED).toBe(10);
  });
  it('review aging never shows a negative wait', () => {
    expect(dashboardSrc).toContain('Math.max(0, a.age_hours)');
  });
});
