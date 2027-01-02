import { describe, expect, it } from 'vitest';
import {
  fmtINR, paretoBarPct, totalLabel, unpricedLabel,
  type CopqParetoRow,
} from './copq';
import { NAV, canConfigureCopq, canViewCopq } from './permissions';
import type { User } from './types';
import pageSrc from './pages/Copq.tsx?raw';
import appSrc from './App.tsx?raw';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});
const inspector = mk(['INSPECTOR'], ['containment:read']);
const store = mk(['STORE_RECEIVER'], ['sqm:read', 'iqc:receive']);
const qe = mk(['QUALITY_ENGINEER'], ['copq:read']);
const qm = mk(['QUALITY_MANAGER'], ['copq:read', 'copq:configure']);
const admin = mk(['ADMINISTRATOR'], ['copq:read']);

describe('COPQ honest ₹ formatting', () => {
  it('en-IN grouping: ₹3,42,800', () => {
    expect(fmtINR('342800.00')).toBe('₹3,42,800');
    expect(fmtINR(100000)).toBe('₹1,00,000');
    expect(fmtINR('1125.50')).toBe('₹1,125.50');
  });
  it('null is No Data, never ₹0', () => {
    expect(fmtINR(null)).toBe('No Data');
    expect(fmtINR(undefined)).toBe('No Data');
    expect(totalLabel(null, 3)).toBe('No Data (3 events)');
    expect(totalLabel(null, 1)).toBe('No Data (1 event)');
    expect(totalLabel(null, 0)).toBe('No Data (0 events)');
    expect(totalLabel('2000.00', 1)).toBe('₹2,000');
  });
  it('unpriced label pluralizes', () => {
    expect(unpricedLabel(1)).toBe('1 UNPRICED event');
    expect(unpricedLabel(4)).toBe('4 UNPRICED events');
  });
  it('pareto bars scale to the largest priced row, unpriced = 0', () => {
    const row = (total: string | null): CopqParetoRow => ({
      key: 'k', label: 'L', total_inr: total, event_count: 1,
      priced_count: total ? 1 : 0, unpriced_count: total ? 0 : 1,
      share_pct: null, cumulative_pct: null,
    });
    const rows = [row('1000.00'), row('250.00'), row(null)];
    expect(paretoBarPct(rows[0], rows)).toBe(100);
    expect(paretoBarPct(rows[1], rows)).toBe(25);
    expect(paretoBarPct(rows[2], rows)).toBe(0);
  });
});

describe('COPQ RBAC mirror', () => {
  it('QE/QM/Admin view; Inspector/Store hidden even with stray grant', () => {
    expect(canViewCopq(qe)).toBe(true);
    expect(canViewCopq(qm)).toBe(true);
    expect(canViewCopq(admin)).toBe(true);
    expect(canViewCopq(inspector)).toBe(false);
    expect(canViewCopq(store)).toBe(false);
    expect(canViewCopq(mk(['INSPECTOR'], ['copq:read']))).toBe(false);
    expect(canViewCopq(mk(['STORE_RECEIVER'], ['copq:read']))).toBe(false);
    expect(canViewCopq(null)).toBe(false);
  });
  it('configure is QM only', () => {
    expect(canConfigureCopq(qm)).toBe(true);
    expect(canConfigureCopq(qe)).toBe(false);
    expect(canConfigureCopq(admin)).toBe(false);
    expect(canConfigureCopq(
      mk(['ADMINISTRATOR'], ['copq:read', 'copq:configure']))).toBe(false);
  });
  it('nav item exists and follows the same predicate', () => {
    const item = NAV.find((n) => n.to === '/copq');
    expect(item).toBeTruthy();
    expect(item!.visible(qm)).toBe(true);
    expect(item!.visible(inspector)).toBe(false);
    expect(item!.visible(store)).toBe(false);
  });
});

describe('COPQ page wiring', () => {
  const page = pageSrc;
  const app = appSrc;
  it('route is RBAC-guarded in App.tsx', () => {
    expect(app).toContain('path="/copq"');
    expect(app).toContain('canViewCopq(u)');
  });
  it('page has period selector, KPI strip, pareto, cost master, export, DEMO badge', () => {
    for (const needle of [
      'COPQ_PERIODS', 'Total COPQ', 'Top 5 cost drivers', 'Cost Master',
      'DEMO COSTS', '/copq/export', 'UNPRICED', 'totalLabel',
    ]) {
      expect(page).toContain(needle);
    }
  });
});
