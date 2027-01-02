jest.mock('../src/lib/api', () => ({ api: jest.fn() }));
import * as fs from 'fs';
import * as path from 'path';
import { fmtINR, topDriverBarPct, totalLabel } from '../src/lib/copq';
import { canViewCopq } from '../src/lib/roles';
import { BOTTOM_TABS } from '../src/lib/tabs';
import { LOCALES, translate } from '../src/i18n';
import { copqEn, copqHi, copqMr } from '../src/i18n/fragments/copq';

const user = (roles: string[], permissions: string[]) =>
  ({ id: 'u1', username: 'x', roles, permissions } as any);

describe('COPQ honest ₹ formatting', () => {
  it('en-IN grouping ₹3,42,800', () => {
    expect(fmtINR('342800.00')).toBe('₹3,42,800');
    expect(fmtINR(100000)).toBe('₹1,00,000');
  });
  it('null is No Data (N events), never ₹0', () => {
    expect(fmtINR(null)).toBe('No Data');
    const noData = (count: number) => `No Data (${count} events)`;
    expect(totalLabel(null, 3, noData)).toBe('No Data (3 events)');
    expect(totalLabel(null, 0, noData)).toBe('No Data (0 events)');
    expect(totalLabel('2000.00', 1, noData)).toBe('₹2,000');
  });
  it('top driver bar clamps share', () => {
    const driver = {
      key: 'k', label: 'Burr', total_inr: '100.00', event_count: 1,
      unpriced_count: 0, share_pct: 42.5,
    };
    expect(topDriverBarPct(driver)).toBe(42.5);
    expect(topDriverBarPct({ ...driver, share_pct: 140 })).toBe(100);
    expect(topDriverBarPct(null)).toBe(0);
    expect(topDriverBarPct({ ...driver, share_pct: null })).toBe(0);
  });
});

describe('COPQ RBAC mirror', () => {
  it('QE/QM/Admin view; Inspector/Store hidden even with stray grant', () => {
    expect(canViewCopq(user(['QUALITY_ENGINEER'], ['copq:read']))).toBe(true);
    expect(canViewCopq(user(['QUALITY_MANAGER'],
      ['copq:read', 'copq:configure']))).toBe(true);
    expect(canViewCopq(user(['ADMINISTRATOR'], ['copq:read']))).toBe(true);
    expect(canViewCopq(user(['INSPECTOR'], ['copq:read']))).toBe(false);
    expect(canViewCopq(user(['STORE_RECEIVER'], ['copq:read']))).toBe(false);
    expect(canViewCopq(user(['INSPECTOR'], []))).toBe(false);
    expect(canViewCopq(null)).toBe(false);
  });
});

describe('COPQ i18n fragment', () => {
  it('EN/HI/MR cover the same keys and resolve through t()', () => {
    expect(Object.keys(copqHi).sort()).toEqual(Object.keys(copqEn).sort());
    expect(Object.keys(copqMr).sort()).toEqual(Object.keys(copqEn).sort());
    for (const locale of ['en', 'hi', 'mr'] as const) {
      expect(LOCALES[locale]['copq.title']).toBeTruthy();
      expect(translate(locale, 'copq.noData', { count: 3 }))
        .toContain('3');
      expect(translate(locale, 'copq.viewPill')).toBe('VIEW');
      expect(translate(locale, 'copq.demoCosts')).toBe('DEMO COSTS');
    }
  });
});

describe('COPQ stack route wiring', () => {
  const root = path.join(__dirname, '..');
  const read = (rel: string) => fs.readFileSync(path.join(root, rel), 'utf8');
  it('5 tabs unchanged, stack route registered, home entry gated', () => {
    expect(BOTTOM_TABS).toHaveLength(5);
    expect(read('app/_layout.tsx')).toContain('name="copq-summary"');
    const home = read('app/(tabs)/index.tsx');
    expect(home).toContain('canViewCopq(user)');
    expect(home).toContain("router.push('/copq-summary')");
  });
  it('screen is read-only with VIEW pill, cards, driver bar, unpriced notice', () => {
    const screen = read('app/copq-summary.tsx');
    for (const needle of [
      "t('copq.viewPill')", "t('copq.total')", "t('copq.scrap')",
      "t('copq.rework')", "t('copq.topDriver')",
      "t('copq.unpricedNotice'", "t('copq.demoCosts')",
      'canViewCopq(user)', 'fetchCopqSummary',
    ]) {
      expect(screen).toContain(needle);
    }
    // No configure/mutation surface on mobile.
    expect(screen).not.toContain('cost-master');
    expect(screen).not.toContain("method: 'POST'");
  });
});
