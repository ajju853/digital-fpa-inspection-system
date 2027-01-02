jest.mock('../src/lib/api', () => ({
  api: jest.fn(), apiMultipart: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { moldQueue: 'fpa_mold_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => {}),
}));
jest.mock('../src/lib/photoVault', () => ({
  deleteVaultPhoto: jest.fn(async () => {}),
  persistCapturedPhoto: jest.fn(async () => 'vault://mold.enc'),
  resolvePhotoForUse: jest.fn(async (uri: string) => ({
    uri, cleanup: async () => {},
  })),
}));

import {
  enqueueShotLog, istToday, partsProduced, projectedPmPercent,
  removeShotLog, suggestMold, type Mold, type QueuedShotLog,
} from '../src/lib/molds';
import { canLogMoldShots } from '../src/lib/roles';
import { BOTTOM_TABS } from '../src/lib/tabs';
import { moldsEn, moldsHi, moldsMr } from '../src/i18n/fragments/molds';

const mold = (over: Partial<Mold>): Mold => ({
  id: 'm1', mold_code: 'MOLD-1', name: null, part_number: null,
  cavity_count: 4, pm_interval_shots: 1000, rated_life_shots: 100000,
  total_shots: null, total_shots_state: 'UNINITIALIZED',
  shots_since_pm: 800, pm_percent: 80, life_percent: null,
  pm_lock_mode: 'WARN', status: 'ACTIVE', is_demo: false,
  mounted_machine_id: null, mounted_machine_code: null, ...over,
});
const op = (id: string): QueuedShotLog => ({
  client_event_id: id, mold_id: 'm1', mold_code: 'MOLD-1',
  machine_id: null, shift_date: '2027-01-02', shift_code: 'A',
  delta_shots: 100, observation_tag: 'OK', photo_uri: null,
  queued_at: 1,
});
const user = (roles: string[], permissions: string[]) =>
  ({ id: 'u1', username: 'x', roles, permissions } as any);

describe('molds mobile (Module 5)', () => {
  it('auto-suggests mounted MLD- mold, skips retired', () => {
    const rows = [
      mold({ id: 'a', status: 'RETIRED', mounted_machine_code: 'MLD-01' }),
      mold({ id: 'b' }),
      mold({ id: 'c', mounted_machine_id: 'mc', mounted_machine_code: 'MLD-02' }),
    ];
    expect(suggestMold(rows)?.id).toBe('c');
    expect(suggestMold([])).toBeNull();
  });

  it('projected PM % and parts; null interval = No Data', () => {
    expect(projectedPmPercent(mold({}), 200)).toBe(100);
    expect(projectedPmPercent(mold({ pm_interval_shots: null }), 200))
      .toBeNull();
    expect(partsProduced(250, 4)).toBe(1000);
  });

  it('offline queue dedupes by client_event_id', () => {
    let q = enqueueShotLog([], op('e1'));
    q = enqueueShotLog(q, op('e1'));
    expect(q).toHaveLength(1);
    q = enqueueShotLog(q, op('e2'));
    expect(removeShotLog(q, 'e1')).toHaveLength(1);
  });

  it('RBAC: Inspector/QE/QM log, Admin/Store never', () => {
    expect(canLogMoldShots(user(['INSPECTOR'], ['molds:log_shots']))).toBe(true);
    expect(canLogMoldShots(user(['QUALITY_ENGINEER'], ['molds:log_shots']))).toBe(true);
    expect(canLogMoldShots(user(['ADMINISTRATOR'], ['molds:manage']))).toBe(false);
    expect(canLogMoldShots(user(['STORE_RECEIVER'], []))).toBe(false);
  });

  it('i18n fragment EN/HI/MR key parity + 5 tabs unchanged', () => {
    expect(Object.keys(moldsHi).sort()).toEqual(Object.keys(moldsEn).sort());
    expect(Object.keys(moldsMr).sort()).toEqual(Object.keys(moldsEn).sort());
    expect(BOTTOM_TABS).toHaveLength(5);
  });

  it('IST today format', () => {
    // 2027-01-02T20:00Z is already 2027-01-03 in IST.
    expect(istToday(new Date('2027-01-02T20:00:00Z'))).toBe('2027-01-03');
  });
});
