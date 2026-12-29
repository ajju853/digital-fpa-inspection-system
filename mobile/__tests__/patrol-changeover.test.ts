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
    expect(home).toContain('patrols due');
  });
  it('changeover wizard reuses Scanner + camera', () => {
    const src = fs.readFileSync(
      path.join(root, 'app/changeover.tsx'), 'utf8');
    expect(src).toContain("from '../src/components/scanner'");
    expect(src).toContain('launchCameraAsync');
    expect(src).toContain('Wrong barcode');
  });
});
