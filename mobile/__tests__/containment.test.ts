jest.mock('../src/lib/api', () => ({ api: jest.fn() }));
import * as fs from 'fs';
import * as path from 'path';
import { statusLabel, validateCreateHold } from '../src/lib/containment';
import {
  canCreateHold, canMoveHold, canReleaseHold, canViewContainment,
} from '../src/lib/roles';
import { BOTTOM_TABS } from '../src/lib/tabs';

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
    expect(rejection).toContain('Create quarantine hold');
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
