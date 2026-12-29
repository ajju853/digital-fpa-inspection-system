/**
 * Follow-up fixes (2026-12-28):
 * 1) golden-compare header used raw `Rev {revision_code}`, rendering
 *    "Rev Rev A" when the backend code already carries the prefix —
 *    must go through formatRevisionLabel like part-info/summary.
 * 2) Quality Intelligence hub (/intelligence) had no inbound
 *    navigation, orphaning machine-health / shift-handover /
 *    defect-history / production-change. Entry card added to
 *    alerts.tsx (already canViewIntelligence-gated, reachable from
 *    the Notifications tab): QE/QM act, Admin view, Inspector none.
 */
import * as fs from 'fs';
import * as path from 'path';
import { formatRevisionLabel } from '../src/lib/parts';
import { canViewIntelligence } from '../src/lib/roles';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

describe('golden-compare revision label', () => {
  const s = read('app/golden-compare.tsx');
  it('imports and uses formatRevisionLabel for the draft revision', () => {
    expect(s).toContain("import { formatRevisionLabel } from '../src/lib/parts'");
    expect(s).toContain('formatRevisionLabel(draft.revision.revision_code)');
  });
  it('never renders the raw Rev prefix that produced "Rev Rev A"', () => {
    expect(s).not.toContain('Rev {draft.revision.revision_code}');
    expect(formatRevisionLabel('Rev A')).toBe('Rev A');
    expect(formatRevisionLabel('A')).toBe('Rev A');
  });
});

describe('Quality Intelligence hub entry point', () => {
  const alerts = read('app/alerts.tsx');
  const hub = read('app/intelligence.tsx');

  it('alerts screen links to the hub, guarded by qiView', () => {
    expect(alerts).toContain("router.push('/intelligence')");
    expect(alerts).toContain('canViewIntelligence(user)');
    // The card itself sits behind the explicit qiView guard.
    const guard = alerts.indexOf('{qiView ? (');
    const link = alerts.indexOf("router.push('/intelligence')");
    expect(guard).toBeGreaterThan(-1);
    expect(link).toBeGreaterThan(guard);
    expect(alerts).toContain("t('alerts.qi')"); // 'Quality intelligence'
    expect(alerts).toContain("t('alerts.qiSub')"); // 'Machine health · shift handover · defect history · 4M changes'
  });

  it('hub in turn reaches every QI sub-screen', () => {
    for (const route of ['/alerts', '/defect-history', '/machine-health', '/shift-handover', '/production-change']) {
      expect(hub).toContain(`route: '${route}'`);
    }
  });

  it('role gate: QE/QM/Admin see QI, Inspector-only never does', () => {
    const u = (roles: string[], permissions: string[] = []) => ({ roles, permissions } as any);
    expect(canViewIntelligence(u(['QUALITY_ENGINEER']))).toBe(true);
    expect(canViewIntelligence(u(['QUALITY_MANAGER']))).toBe(true);
    expect(canViewIntelligence(u(['ADMINISTRATOR']))).toBe(true);
    expect(canViewIntelligence(u(['INSPECTOR']))).toBe(false);
    // Even a stray QI read permission does not open the hub to a
    // pure Inspector.
    expect(canViewIntelligence(u(['INSPECTOR'], ['quality_alerts:read']))).toBe(false);
    expect(canViewIntelligence(null)).toBe(false);
    expect(canViewIntelligence(undefined)).toBe(false);
  });
});
