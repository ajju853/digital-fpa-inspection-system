/** Slice-E audit (main 4a9a579) regressions:
 * 1. IQC offline photos sealed into the vault before queueing
 *    (was: plaintext purgeable cache URI; a purged photo wedged
 *    auto-sync in a 30s fake-NETWORK retry loop, IQC never sent).
 * 2. Multipart uploads share apiMultipart (401-refresh + bound).
 * 3. Picker/register lists page-walk instead of silently
 *    truncating at page_size=50/100/200; notifications cursor-walk
 *    instead of capping at the server default 25.
 * 4. Notifications ACTION / Updated labels localized en/hi/mr. */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(),
  apiMultipart: jest.fn(async () => ({})),
  clearApiCache: jest.fn(),
  getBase: jest.fn(async () => 'http://localhost/api/v1'),
  ApiError: class ApiError extends Error {
    status: number; code: string;
    constructor(status: number, code: string, message: string) {
      super(message); this.status = status; this.code = code;
    }
  },
}));
jest.mock('../src/lib/storage', () => {
  const store = new Map<string, unknown>();
  return {
    __store: store,
    KEYS: {
      ncrQueue: 'fpa_ncr_queue_v1', iqcQueue: 'fpa_iqc_queue_v1',
      userCache: 'fpa_user_v1',
    },
    getJSON: jest.fn(async (key: string, fallback: unknown) =>
      (store.has(key) ? store.get(key) : fallback)),
    setJSON: jest.fn(async (key: string, value: unknown) => {
      store.set(key, value);
    }),
    currentWipeEpoch: jest.fn(() => 0),
    tokens: { getAccess: jest.fn(async () => 'token') },
  };
});
jest.mock('../src/lib/photoVault', () => ({
  deleteVaultPhoto: jest.fn(async () => {}),
  persistCapturedPhoto: jest.fn(
    async (uri: string, id: string) => `vault://${id}.enc`),
  resolvePhotoForUse: jest.fn(async (uri: string) => ({
    uri: `file:///cache/${uri.split('/').pop()}`,
    cleanup: async () => {},
  })),
}));

import * as fs from 'fs';
import * as path from 'path';
import { api, apiMultipart } from '../src/lib/api';
import {
  fetchSuppliers, flushIqcQueue, queueIqcOffline, uploadIqcPhoto,
} from '../src/lib/sqm';
import { fetchOpenHolds } from '../src/lib/containment';
import { fetchAllCursorPages } from '../src/lib/pagination';
import { LOCALES } from '../src/i18n';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const store: Map<string, unknown> =
  require('../src/lib/storage').__store;
// eslint-disable-next-line @typescript-eslint/no-require-imports
const vault = require('../src/lib/photoVault');
const apiMock = api as jest.Mock;
const multipartMock = apiMultipart as jest.Mock;
const read = (rel: string) => fs.readFileSync(
  path.join(__dirname, '..', rel), 'utf8');

beforeEach(() => {
  store.clear();
  apiMock.mockReset();
  multipartMock.mockReset();
  multipartMock.mockResolvedValue({});
  vault.persistCapturedPhoto.mockClear();
  vault.persistCapturedPhoto.mockImplementation(
    async (_uri: string, id: string) => `vault://${id}.enc`);
  vault.deleteVaultPhoto.mockClear();
  vault.resolvePhotoForUse.mockClear();
  vault.resolvePhotoForUse.mockImplementation(async (uri: string) => ({
    uri: `file:///cache/${uri.split('/').pop()}`,
    cleanup: async () => {},
  }));
});

const pageOf = (rows: any[], total: number, extra: any = {}) =>
  ({ data: rows, total, page: 1, page_size: 200, ...extra });

describe('page-walked picker/register lists', () => {
  it('fetchSuppliers walks past row 200', async () => {
    const mk = (n: number) => Array.from({ length: n }, (_, i) => ({
      id: `s${i}`, supplier_code: `SUP${i}`, legal_name: `S${i}`,
    }));
    apiMock.mockImplementation(async (url: string) => {
      const page = Number(new URLSearchParams(
        url.split('?')[1]).get('page'));
      return page === 1
        ? pageOf(mk(200), 205)
        : pageOf(mk(205).slice(200), 205);
    });
    const rows = await fetchSuppliers();
    expect(rows).toHaveLength(205);
    expect(apiMock.mock.calls.map((c) => c[0])).toEqual([
      '/sqm/suppliers?page=1&page_size=200',
      '/sqm/suppliers?page=2&page_size=200',
    ]);
  });

  it('fetchOpenHolds walks pages and keeps the page-1 summary',
    async () => {
      apiMock.mockImplementation(async (url: string) => {
        const page = Number(new URLSearchParams(
          url.split('?')[1]).get('page'));
        const rows = page === 1
          ? Array.from({ length: 200 }, (_, i) => ({ id: `h${i}` }))
          : [{ id: 'h200' }];
        return pageOf(rows, 201,
          { summary: { open_holds: 201 } });
      });
      const res = await fetchOpenHolds();
      expect(res.data).toHaveLength(201);
      expect(res.summary.open_holds).toBe(201);
      expect(apiMock.mock.calls[0][0]).toContain(
        'status=HOLD,PARTIAL_RELEASE');
    });

  it('no screen/lib single-page page_size=200 picker fetch remains',
    () => {
      for (const rel of [
        'app/changeover.tsx', 'app/production-change.tsx',
        'app/checkpoint/[id].tsx', 'src/lib/sqm.ts',
        'src/lib/containment.ts', 'src/lib/ncr.ts',
        'src/lib/changeover.ts',
      ]) {
        expect(read(rel)).not.toMatch(/page_size=(50|100|200)['"`]/);
      }
    });
});

describe('fetchAllCursorPages (notifications)', () => {
  it('walks cursors, dedupes shifted rows, stops at has_more=false',
    async () => {
      const pages: Record<string, any> = {
        '': {
          data: [{ id: 'a' }, { id: 'b' }],
          next_cursor: 'c1', has_more: true,
        },
        c1: {
          data: [{ id: 'b' }, { id: 'c' }],
          next_cursor: 'c2', has_more: true,
        },
        c2: { data: [{ id: 'd' }], next_cursor: null, has_more: false },
      };
      const rows = await fetchAllCursorPages(
        async (cursor) => pages[cursor ?? '']);
      expect(rows.map((r) => r.id)).toEqual(['a', 'b', 'c', 'd']);
    });

  it('repeated cursor from a broken server cannot loop forever',
    async () => {
      let calls = 0;
      const rows = await fetchAllCursorPages(async () => {
        calls += 1;
        return {
          data: [{ id: `n${calls}` }],
          next_cursor: 'same', has_more: true,
        };
      });
      expect(calls).toBe(2);
      expect(rows).toHaveLength(2);
    });

  it('notifications screen cursor-walks at limit=100', () => {
    const s = read('app/(tabs)/notifications.tsx');
    expect(s).toContain('fetchAllCursorPages');
    expect(s).toContain('/notifications?limit=100');
    expect(s).not.toContain("api<any>('/notifications')");
  });
});

const iqcItem = (photos: any[] = []): any => ({
  client_event_id: 'evt-1', internal_lot_code: 'MAT-2026-0001',
  results: [], sample_qty: 1, inspected_qty: 1, rejected_qty: 0,
  photos, queued_at: 1, owner_id: 'u1',
});

describe('IQC offline photo vault', () => {
  it('queueIqcOffline seals photos; queue holds only vault URIs',
    async () => {
      await queueIqcOffline(iqcItem([
        { kind: 'PACKAGING', uri: 'file:///cache/p1.jpg' },
        { kind: 'COA', uri: 'file:///cache/coa.jpg' },
      ]));
      const q = store.get('fpa_iqc_queue_v1') as any[];
      expect(q).toHaveLength(1);
      expect(q[0].photos.map((p: any) => p.uri)).toEqual([
        'vault://evt-1-PACKAGING-0.enc',
        'vault://evt-1-COA-1.enc',
      ]);
      expect(JSON.stringify(q)).not.toContain('file:///cache');
    });

  it('sealing failure queues nothing and removes sealed photos',
    async () => {
      vault.persistCapturedPhoto
        .mockImplementationOnce(async () => 'vault://evt-1-PACKAGING-0.enc')
        .mockRejectedValueOnce(new Error('vault write failed'));
      await expect(queueIqcOffline(iqcItem([
        { kind: 'PACKAGING', uri: 'file:///cache/p1.jpg' },
        { kind: 'COA', uri: 'file:///cache/coa.jpg' },
      ]))).rejects.toThrow('vault write failed');
      expect(store.get('fpa_iqc_queue_v1')).toBeUndefined();
      expect(vault.deleteVaultPhoto).toHaveBeenCalledWith(
        'vault://evt-1-PACKAGING-0.enc');
    });

  it('uploadIqcPhoto resolves the vault URI before multipart',
    async () => {
      await uploadIqcPhoto('iqc-1', 'PACKAGING',
        'vault://evt-1-PACKAGING-0.enc');
      expect(vault.resolvePhotoForUse).toHaveBeenCalledWith(
        'vault://evt-1-PACKAGING-0.enc');
      expect(multipartMock.mock.calls[0][0])
        .toBe('/sqm/iqc/iqc-1/photos');
      const form = multipartMock.mock.calls[0][1]();
      expect(form.get('kind')).toBe('PACKAGING');
    });

  it('flush uploads vault photos and deletes them after submit',
    async () => {
      store.set('fpa_iqc_queue_v1', [iqcItem([
        { kind: 'PACKAGING', uri: 'vault://evt-1-PACKAGING-0.enc' },
      ])]);
      apiMock.mockImplementation(async (url: string) => (
        url.endsWith('/submit')
          ? { id: 'iqc-1', verdict: 'ACCEPTED' }
          : { id: 'iqc-1', verdict: 'DRAFT' }));
      const r = await flushIqcQueue({ ownerId: 'u1' });
      expect(r.done).toHaveLength(1);
      expect(r.remaining).toBe(0);
      expect(multipartMock).toHaveBeenCalledTimes(1);
      expect(vault.deleteVaultPhoto).toHaveBeenCalledWith(
        'vault://evt-1-PACKAGING-0.enc');
    });

  it('missing photo drops with reason, never NETWORK-retries',
    async () => {
      store.set('fpa_iqc_queue_v1', [iqcItem([
        { kind: 'PACKAGING', uri: 'file:///cache/purged.jpg' },
      ])]);
      apiMock.mockResolvedValue({ id: 'iqc-1', verdict: 'DRAFT' });
      const missing = new Error('photo missing, retake');
      missing.name = 'PhotoMissingError';
      vault.resolvePhotoForUse.mockRejectedValue(missing);
      const r = await flushIqcQueue({ ownerId: 'u1' });
      expect(r.done).toHaveLength(0);
      expect(r.dropped).toHaveLength(1);
      expect(r.dropped[0].reason).toContain('retake');
      expect(r.remaining).toBe(0);
    });
});

describe('shared multipart + i18n', () => {
  it('all photo uploads go through apiMultipart', () => {
    for (const rel of [
      'src/lib/changeover.ts', 'src/lib/ncr.ts', 'src/lib/sqm.ts',
      'app/golden-compare.tsx',
    ]) {
      const s = read(rel);
      expect(s).toContain('apiMultipart');
      expect(s).not.toMatch(/fetch\(`\$\{base\}/);
    }
    const apiSrc = read('src/lib/api.ts');
    expect(apiSrc).toContain('export async function apiMultipart');
    expect(apiSrc).toContain('tryRefresh()');
  });

  it('notif.action / notif.updatedAt exist in en/hi/mr', () => {
    for (const loc of ['en', 'hi', 'mr'] as const) {
      expect(LOCALES[loc]['notif.action']).toBeTruthy();
      expect(LOCALES[loc]['notif.updatedAt']).toContain('{time}');
    }
    expect(LOCALES.hi['notif.action']).not.toBe('ACTION');
    expect(LOCALES.mr['notif.action']).not.toBe('ACTION');
    const s = read('app/(tabs)/notifications.tsx');
    expect(s).not.toContain('>ACTION<');
    expect(s).not.toContain('· Updated ');
  });
});
