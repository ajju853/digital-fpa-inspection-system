/** Phase 4 mobile: patrol + changeover roles/helpers, 5 tabs. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  tokens: { getAccess: jest.fn(async () => 'token') },
}));
jest.mock('../src/lib/photoVault', () => ({
  resolvePhotoForUse: jest.fn(async (uri: string) => ({
    uri, cleanup: async () => {},
  })),
}));
import * as fs from 'fs';
import * as path from 'path';
import {
  canClearChangeover, canConfigPatrol, canCreateChangeover,
  canRunPatrol, canSkipPatrol, canViewChangeover, canViewPatrol,
} from '../src/lib/roles';
import {
  countdownLabel, sortMyDue, type PatrolSlot,
} from '../src/lib/patrol';
import { blockerLabel, wizardStep } from '../src/lib/changeover';
import { BOTTOM_TABS } from '../src/lib/tabs';

const user = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);

const inspector = user(['INSPECTOR'],
  ['patrol:read', 'patrol:run', 'changeover:read',
   'changeover:create']);
const qe = user(['QUALITY_ENGINEER'],
  ['patrol:read', 'patrol:run', 'patrol:skip', 'changeover:read',
   'changeover:create', 'changeover:clear']);
const qm = user(['QUALITY_MANAGER'],
  ['patrol:read', 'patrol:run', 'patrol:skip', 'patrol:config',
   'changeover:read', 'changeover:create', 'changeover:clear']);
const admin = user(['ADMINISTRATOR'],
  ['patrol:read', 'changeover:read']);

describe('patrol + changeover roles', () => {
  it('inspector runs/creates, never skips/clears/configures', () => {
    expect(canViewPatrol(inspector)).toBe(true);
    expect(canRunPatrol(inspector)).toBe(true);
    expect(canSkipPatrol(inspector)).toBe(false);
    expect(canConfigPatrol(inspector)).toBe(false);
    expect(canCreateChangeover(inspector)).toBe(true);
    expect(canClearChangeover(inspector)).toBe(false);
  });
  it('QE skips/clears; QM configures; admin view-only', () => {
    expect(canSkipPatrol(qe)).toBe(true);
    expect(canConfigPatrol(qe)).toBe(false);
    expect(canClearChangeover(qe)).toBe(true);
    expect(canConfigPatrol(qm)).toBe(true);
    expect(canViewChangeover(admin)).toBe(true);
    expect(canRunPatrol(admin)).toBe(false);
    expect(canCreateChangeover(admin)).toBe(false);
    expect(canClearChangeover(admin)).toBe(false);
  });
});

const slot = (status: PatrolSlot['status'], start: string) => ({
  id: start, status, window_start: start,
  window_end: '2026-12-28T10:00:00Z',
  grace_end: '2026-12-28T10:20:00Z',
} as PatrolSlot);

describe('patrol helpers', () => {
  it('sorts due before missed before upcoming', () => {
    const sorted = sortMyDue([
      slot('UPCOMING', '2026-12-28T10:00:00Z'),
      slot('MISSED', '2026-12-28T06:00:00Z'),
      slot('DUE', '2026-12-28T08:00:00Z'),
    ]);
    expect(sorted.map((s) => s.status))
      .toEqual(['DUE', 'MISSED', 'UPCOMING']);
  });
  it('countdown covers due, grace and missed', () => {
    const due = slot('DUE', '2026-12-28T08:00:00Z');
    expect(countdownLabel(due,
      Date.parse('2026-12-28T09:30:00Z'))).toBe('Closes in 30 min');
    expect(countdownLabel(due,
      Date.parse('2026-12-28T10:10:00Z')))
      .toBe('Grace period — 10 min left');
    expect(countdownLabel(slot('MISSED', 'x')))
      .toContain('Missed');
  });
});

describe('changeover wizard helpers', () => {
  const base = {
    status: 'DRAFT' as const, barcode_match_ok: false,
    missing_checks: ['old_stock_removed'], photos: [],
    can_clear: false,
  };
  it('step follows barcode, checks/photos, then sign-off', () => {
    expect(wizardStep(base)).toBe(2);
    expect(wizardStep({ ...base, barcode_match_ok: true })).toBe(3);
    expect(wizardStep({
      ...base, barcode_match_ok: true, missing_checks: [],
      photos: [{ id: '1', photo_kind: 'EMPTY_LINE' },
               { id: '2', photo_kind: 'NEW_LABEL' }],
      can_clear: true,
    })).toBe(4);
  });
  it('blocker labels', () => {
    expect(blockerLabel('photo:NEW_LABEL')).toBe('New-label photo');
    expect(blockerLabel('check:material_verified'))
      .toBe('Material verified for new part');
  });
});

describe('routes + tabs', () => {
  const root = path.join(__dirname, '..');
  it('patrol/changeover are stack routes; tabs stay 5', () => {
    const layout = fs.readFileSync(
      path.join(root, 'app/_layout.tsx'), 'utf8');
    expect(layout).toContain('name="patrol"');
    expect(layout).toContain('name="changeover"');
    expect(BOTTOM_TABS).toHaveLength(5);
    const home = fs.readFileSync(
      path.join(root, 'app/(tabs)/index.tsx'), 'utf8');
    expect(home).toContain("router.push('/patrol')");
    expect(home).toContain("t('home.patrolDue', { due: patrolDue.due })"); // '{due} patrols due'
  });
  it('changeover wizard reuses Scanner + camera', () => {
    const src = fs.readFileSync(
      path.join(root, 'app/changeover.tsx'), 'utf8');
    expect(src).toContain("from '../src/components/scanner'");
    expect(src).toContain('launchCameraAsync');
    expect(src).toContain("t('changeover.wrongBarcode')"); // 'Wrong barcode — do not use this bin/label'
  });
});

describe('patrol screen polish', () => {
  const s = fs.readFileSync(
    path.join(__dirname, '..', 'app/patrol.tsx'), 'utf8');
  it('compact header: 38x38 back radius12 hitSlop6, subtitle, shift pill', () => {
    expect(s).toContain('width: 38, height: 38, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain("t('patrol.subtitle')"); // '2-hourly · running machines only'
    // Amber when a shift is active, grey when none — never lime.
    expect(s).toContain('backgroundColor: activeShift ? C.amberBg : C.slateBg');
    expect(s).toContain("activeShift ?? (data ? t('patrol.noShift')");
    expect(s).toContain("t('patrol.shiftLoading')");
    expect(s).toContain('paddingTop: insets.top + 8');
    expect(s).toContain('paddingBottom: insets.bottom + 24');
  });
  it('obsidian KPI hero: real counts, lime due>0, red missed>0', () => {
    expect(s).toContain("isDaylight ? '#121412' : '#171A17'");
    expect(s).toContain("isDaylight ? '#121412' : '#262B26'");
    expect(s).toContain('borderRadius: 16, padding: 14');
    expect(s).toContain("{ label: t('patrol.kpiDue'), value: data.due_count,"); // 'DUE NOW' 
    expect(s).toContain("color: data.due_count > 0 ? '#DCFF00' : '#FFFFFF'");
    expect(s).toContain("{ label: t('patrol.kpiMissed'), value: data.missed_count,"); // 'MISSED' 
    expect(s).toContain("color: data.missed_count > 0 ? '#FF7A70' : '#FFFFFF'");
    expect(s).toContain(
      "{ label: t('patrol.kpiUpcoming'), value: data.upcoming_count,"); // 'UPCOMING' 
    expect(s).toContain("fontVariant: ['tabular-nums']");
  });
  it('DEMO badge + interval line come from live config, never hardcoded', () => {
    expect(s).toContain('config?.is_demo');
    expect(s).toContain('config.interval_minutes');
    expect(s).toContain('config.grace_minutes');
    expect(s).toContain('config.reminder_before_minutes');
    expect(s).not.toContain('120 min interval');
  });
  it('compact amber policy strip shows the server disclaimer exact', () => {
    expect(s).toContain('backgroundColor: C.amberBg');
    // Localized DEMO disclaimer when is_demo; otherwise the server
    // disclaimer renders exact.
    expect(s).toContain("config?.is_demo ? t('patrol.disclaimerDemo')");
    expect(s).toContain(': data.disclaimer');
    expect(s).not.toContain('DEMO/proposed defaults only, not an official');
  });
  it('framed empty state with tactile Refresh slots + sync icon', () => {
    expect(s).toContain("t('patrol.emptyTitle')"); // 'No patrol slots'
    expect(s).toContain("accessibilityLabel={t('patrol.refreshSlots')}");
    expect(s).toContain("refreshing ? t('qms.refreshing') : t('patrol.refreshSlots')");
    expect(s).toContain('<Icon name="sync" size={16} color="#121412" />');
    // EmptyState/ScreenHeader only in the deep-link role gate; the
    // board itself keeps the framed empty + custom header.
    expect(s).toContain(
      "canViewPatrol(user)) return <Screen><ScreenHeader");
    expect(s.split('EmptyState').length - 1).toBe(2);
    expect(s.split('ScreenHeader').length - 1).toBe(2);
  });
  it('API/RBAC/logic preserved: start, skip gate, checklist route', () => {
    expect(s).toContain('fetchMyDue()');
    expect(s).toContain('startPatrol(slot.id)');
    expect(s).toContain('skipPatrol(skipFor.id, skipReason.trim())');
    expect(s).toContain("slot.status === 'DUE' && canRunPatrol(user)");
    expect(s).toContain('canSkipPatrol(user)');
    // E2E fix: Start/Open hydrate the patrol draft and land in the
    // checklist — never the read-only detail dead end.
    expect(s).toContain('fetchPatrolDraft(inspectionId, existing)');
    expect(s).toContain("router.push('/checklist'");
    expect(s).not.toContain("pathname: '/detail/[id]'");
    expect(s).toContain('sortMyDue(data.items)');
  });
});
