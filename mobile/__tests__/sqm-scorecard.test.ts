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
  KEYS: { iqcQueue: 'fpa_iqc_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import { fmtMetric, tierLabel } from '../src/lib/sqm';
import {
  canCloseScar, canConfigScorecard, canManageScar,
  canViewSqmReports,
} from '../src/lib/roles';

const mk = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);

describe('SQM Phase 3 mobile mirror', () => {
  it('reports QE/QM/Admin; config + SCAR close QM only', () => {
    const qe = mk(['QUALITY_ENGINEER'],
      ['sqm:read', 'sqm:reports', 'sqm:scar_manage']);
    const qm = mk(['QUALITY_MANAGER'],
      ['sqm:read', 'sqm:reports', 'sqm:scorecard_config',
       'sqm:scar_manage', 'sqm:scar_close']);
    const admin = mk(['ADMINISTRATOR'], ['sqm:read', 'sqm:reports']);
    const inspector = mk(['INSPECTOR'], ['sqm:read', 'iqc:inspect']);
    const store = mk(['STORE_RECEIVER'],
      ['sqm:read', 'iqc:receive', 'iqc:release']);
    expect(canViewSqmReports(qe)).toBe(true);
    expect(canViewSqmReports(admin)).toBe(true);
    expect(canViewSqmReports(inspector)).toBe(false);
    expect(canViewSqmReports(store)).toBe(false);
    expect(canConfigScorecard(qm)).toBe(true);
    expect(canConfigScorecard(qe)).toBe(false);
    expect(canManageScar(qe)).toBe(true);
    expect(canManageScar(admin)).toBe(false);
    expect(canCloseScar(qm)).toBe(true);
    expect(canCloseScar(qe)).toBe(false);
    expect(canCloseScar(inspector)).toBe(false);
  });
  it('null metrics are No Data, tiers honest', () => {
    expect(fmtMetric(null)).toBe('No Data');
    expect(fmtMetric(92)).toBe('92%');
    expect(fmtMetric(20000, '')).toBe('20000');
    expect(tierLabel('UNRATED')).toBe('Unrated');
    expect(tierLabel('CRITICAL')).toBe('Critical');
    expect(tierLabel('A')).toBe('Tier A');
  });
});
