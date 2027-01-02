/** Module 1 dispatch gate: parser mirror, offline fail-closed,
 * i18n completeness, RBAC predicates. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number; code: string;
    constructor(status: number, code: string, message: string) {
      super(message); this.status = status; this.code = code;
    }
  },
}));
import {
  fmtQty, isOfflineError, lastOkScan, parseCustomerLabel,
  type DispatchSession,
} from '../src/lib/dispatch';
import { ApiError } from '../src/lib/api';
import {
  dispatchEn, dispatchHi, dispatchMr,
} from '../src/i18n/fragments/dispatch';
import { translate } from '../src/i18n';
import {
  canVerifyDispatch, canViewDispatch, canWaiveDispatch,
} from '../src/lib/roles';

describe('dispatch label parser', () => {
  it('parses pipe, kv and JSON labels like the backend', () => {
    expect(parseCustomerLabel('PN-1|Rev B|500'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
    expect(parseCustomerLabel('PART=pn-1;REV=b;QTY=500 PCS'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
    expect(parseCustomerLabel('{"part_no":"PN-1","rev":"B","qty":500}'))
      .toEqual({ part_no: 'PN-1', rev: 'B', qty: 500 });
  });
  it('unparseable stays null (fail-closed preview)', () => {
    expect(parseCustomerLabel('garbage'))
      .toEqual({ part_no: null, rev: null, qty: null });
    expect(parseCustomerLabel('PN-1|B|0').qty).toBeNull();
    expect(parseCustomerLabel('PN-1|B|-5').qty).toBeNull();
  });
});

describe('dispatch offline fail-closed', () => {
  it('network/timeout errors are offline, HTTP errors are not', () => {
    expect(isOfflineError(new ApiError(0, 'NETWORK', 'x'))).toBe(true);
    expect(isOfflineError(new ApiError(0, 'TIMEOUT', 'x'))).toBe(true);
    expect(isOfflineError(new ApiError(403, 'FORBIDDEN', 'x')))
      .toBe(false);
    expect(isOfflineError(new Error('boom'))).toBe(false);
  });
  it('fmtQty en-IN grouping, null is No Data', () => {
    expect(fmtQty(123456)).toBe('1,23,456');
    expect(fmtQty(null)).toBe('No Data');
  });
  it('lastOkScan returns the latest OK scan only', () => {
    const session = {
      scans: [
        { verdict: 'OK', internal_lot_code: 'L1' },
        { verdict: 'BLOCK', internal_lot_code: 'L2' },
        { verdict: 'OK', internal_lot_code: 'L3' },
      ],
    } as unknown as DispatchSession;
    expect(lastOkScan(session)?.internal_lot_code).toBe('L3');
    expect(lastOkScan(null)).toBeNull();
  });
});

describe('dispatch i18n EN/HI/MR', () => {
  it('every EN key has HI and MR strings', () => {
    for (const key of Object.keys(dispatchEn)) {
      expect(dispatchHi[key as keyof typeof dispatchEn]).toBeTruthy();
      expect(dispatchMr[key as keyof typeof dispatchEn]).toBeTruthy();
    }
  });
  it('offline + block strings resolve in all locales', () => {
    for (const locale of ['en', 'hi', 'mr'] as const) {
      expect(translate(locale, 'dispatch.offlineTitle'))
        .toContain('VERIFICATION REQUIRED ONLINE');
      expect(translate(locale, 'dispatch.blockTitle'))
        .toContain('HARD BLOCK');
      expect(translate(locale, 'dispatch.title')).not.toBe(
        'dispatch.title');
    }
  });
});

describe('dispatch RBAC predicates', () => {
  const mk = (roles: string[], permissions: string[]) =>
    ({ roles, permissions } as any);
  it('verify Store/QE/QM only, waive QM only', () => {
    expect(canVerifyDispatch(mk(['STORE_RECEIVER'],
      ['dispatch:read', 'dispatch:verify']))).toBe(true);
    expect(canVerifyDispatch(mk(['ADMINISTRATOR'],
      ['dispatch:read', 'dispatch:verify']))).toBe(false);
    expect(canVerifyDispatch(mk(['INSPECTOR'],
      ['dispatch:read']))).toBe(false);
    expect(canWaiveDispatch(mk(['QUALITY_MANAGER'],
      ['dispatch:waive']))).toBe(true);
    expect(canWaiveDispatch(mk(['QUALITY_ENGINEER'],
      ['dispatch:waive']))).toBe(false);
    expect(canViewDispatch(mk(['ADMINISTRATOR'],
      ['dispatch:read']))).toBe(true);
  });
});
