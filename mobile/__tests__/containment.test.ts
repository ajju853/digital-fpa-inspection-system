jest.mock('../src/lib/api', () => ({ api: jest.fn() }));
import * as fs from 'fs';
import * as path from 'path';
import { statusLabel, validateCreateHold } from '../src/lib/containment';
import {
  canCreateHold, canMoveHold, canReleaseHold, canViewContainment,
} from '../src/lib/roles';
import { BOTTOM_TABS } from '../src/lib/tabs';

const qms = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/qms.ts'), 'utf8');
const flow = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/flow.ts'), 'utf8');
const user = (roles: string[], permissions: string[]) =>
  ({ id: 'u1', username: 'x', roles, permissions } as any);

describe('containment helpers', () => {
  it('status labels', () => {
    expect(statusLabel('HOLD')).toBe('On hold');
    expect(statusLabel('PARTIAL_RELEASE')).toBe('Partially released');
    expect(statusLabel('SCRAPPED')).toBe('Scrapped');
  });

  it('create validation requires batch/lot traceability', () => {
    const valid = {
      client_event_id: 'e1', machine_id: 'm1', part_id: 'p1',
      batch_lot: 'LOT-1', qty_initial: 10, qty_unit: 'PCS',
      current_location: 'Red Cage B2', reason: 'NG',
    };
    expect(validateCreateHold(valid)).toEqual({});
    expect(validateCreateHold({ ...valid, batch_lot: '' }).batch_lot)
      .toContain('traceability');
    expect(validateCreateHold({
      client_event_id: 'e2', inspection_id: 'i1', qty_initial: 5,
      qty_unit: 'PCS', current_location: 'Cage', reason: 'NG',
    })).toEqual({});
  });

  it('RBAC mirror: admin view-only, inspector cannot release', () => {
    const inspector = user(['INSPECTOR'],
      ['containment:read', 'containment:create', 'containment:move']);
    const qe = user(['QUALITY_ENGINEER'],
      ['containment:read', 'containment:create', 'containment:move',
       'containment:release']);
    const admin = user(['ADMINISTRATOR'], ['containment:read']);
    expect(canViewContainment(admin)).toBe(true);
    expect(canCreateHold(inspector)).toBe(true);
    expect(canMoveHold(inspector)).toBe(true);
    expect(canReleaseHold(inspector)).toBe(false);
    expect(canCreateHold(admin)).toBe(false);
    expect(canReleaseHold(admin)).toBe(false);
    // Stray release grant on a pure Admin still never releases.
    expect(canReleaseHold(user(['ADMINISTRATOR'],
      ['containment:read', 'containment:release']))).toBe(false);
    expect(canReleaseHold(qe)).toBe(true);
  });

  it('stack route prefilled from rejection, 5 tabs unchanged', () => {
    expect(BOTTOM_TABS).toHaveLength(5);
    const root = path.join(__dirname, '..');
    const rejection = fs.readFileSync(
      path.join(root, 'app/rejection.tsx'), 'utf8');
    expect(rejection).toContain("pathname: '/containment'");
    expect(rejection).toContain("t('rejection.createHold')");
    expect(flow).toContain('Create quarantine hold');
    const layout = fs.readFileSync(
      path.join(root, 'app/_layout.tsx'), 'utf8');
    expect(layout).toContain('name="containment"');
    const screen = fs.readFileSync(
      path.join(root, 'app/containment.tsx'), 'utf8');
    expect(screen).toContain('includeFontPadding: false');
    expect(screen).toContain('insets.bottom');
    expect(screen).toContain('lineHeight');
  });
});

describe('containment polish (shared industrial)', () => {
  const screen = fs.readFileSync(
    path.join(__dirname, '..', 'app/containment.tsx'), 'utf8');

  it('compact header: title, exact subtitle, holds pill green 0 / red >0', () => {
    expect(screen).toContain('width: 38, height: 38');
    expect(screen).toContain('hitSlop={6}');
    expect(screen).toContain("t('containment.title')");
    expect(qms).toContain("'containment.title': 'Containment'");
    expect(screen).toContain("t('containment.subtitle')");
    expect(qms).toContain('NG hold · Custody · 4-eyes');
    expect(screen).not.toContain('Containment / Quarantine');
    // Pill tone: neutral while loading (never a fake green zero),
    // green at 0, red above 0 with an amber dot when aging.
    expect(screen).toContain('openCount === null ? C.surfaceMuted');
    expect(screen).toContain('openCount ? C.ngBg : C.okBg');
    expect(screen).toContain('openCount ? C.ng : C.ok');
    expect(screen).toContain('agingCount ? C.amberDark : C.ngDark');
  });

  it('KPI strip derives from loaded holds, no fake counts', () => {
    expect(screen).toContain("{ label: t('containment.kpiOpen')");
    expect(screen).toContain("{ label: t('containment.kpiQty'), value: qtyLabel");
    expect(screen).toContain("{ label: t('containment.kpiAging')");
    expect(qms).toContain("'containment.kpiOpen': 'OPEN HOLDS'");
    expect(qms).toContain("'containment.kpiQty': 'QTY HELD'");
    expect(qms).toContain("'containment.kpiAging': 'AGING >24H'");
    expect(screen).toContain('holds.filter((h) => h.aging_over_24h)');
    expect(screen).toContain('Number(h.qty_remaining)');
    expect(screen).toContain("openCount === null ? t('containment.holdsDash')");
    expect(qms).toContain('— holds');
  });

  it('custody strip exact + NO AUTO-RELEASE badge', () => {
    expect(screen).toContain("[t('containment.stepNgLot'), t('containment.stepCustody'),");
    expect(screen).toContain("t('containment.stepDisposition')]");
    expect(qms).toContain('NG LOT HELD');
    expect(qms).toContain('CUSTODY LEDGER');
    expect(qms).toContain('QE/QM 4-EYES DISPOSITION');
    expect(screen).toContain("t('containment.noAutoRelease')");
    expect(qms).toContain('NO AUTO-RELEASE');
    expect(screen).toContain("t('containment.policyNote')");
    expect(qms).toContain(
      'Approving a new FPA never auto-releases this lot.');
    expect(screen).toContain("detailRow(t('containment.heldBy'), h.held_by_name");
    expect(qms).toContain('Held by');
  });

  it('framed empty: green check tile + CREATE HOLDS pill', () => {
    expect(screen).toContain('name="checkCircle" size={26} color={C.okDark}');
    expect(screen).toContain('backgroundColor: C.okBg');
    expect(screen).toContain("t('containment.createHolds')");
    expect(qms).toContain('CREATE HOLDS');
    expect(screen).toContain("t('containment.emptyHint')");
    expect(qms).toContain('Holds are created from a rejected FPA.');
    // EmptyState only in the deep-link role gate; the register
    // empty state stays the framed check-tile above.
    expect(screen).toContain(
      "canViewContainment(user)) return <Screen><ScreenHeader");
    expect(screen.split('EmptyState').length - 1).toBe(2);
    // shieldCheck stays brand-only (icon-system rule); check carries it.
    expect(screen).not.toContain('shieldCheck');
  });

  it('create/move logic untouched', () => {
    expect(screen).toContain('const created = await createHold(input);');
    expect(screen).toContain('await moveHold(moveTarget.id, moveLocation.trim()');
    expect(screen).toContain('validateCreateHold(input)');
    expect(screen).toContain('client_event_id: clientEventId.current');
  });
});
