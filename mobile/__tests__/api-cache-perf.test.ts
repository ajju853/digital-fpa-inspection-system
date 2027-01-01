/**
 * API/cache/sync performance regressions:
 * - concurrent identical GETs share one network request (dedup)
 * - allowlisted reference GETs are TTL-cached; inspection reads are not
 * - any mutation invalidates cached/in-flight GETs (no stale reads,
 *   no cross-user cache serving after login/logout POSTs)
 * - access token is read from SecureStore once, not per request,
 *   and the memory cache dies on clear()/wipe
 * - fetchAllPages fetches remaining pages in parallel once total is
 *   known, preserving order/dedupe/truncation guard
 * - outbox drain single-pass preserves FIFO/conflict/transient rules
 */
jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  const counts = { get: 0 };
  return {
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'whenUnlockedThisDeviceOnly',
    getItemAsync: async (k: string) => { counts.get += 1; return store.get(k) ?? null; },
    setItemAsync: async (k: string, v: string) => { store.set(k, v); },
    deleteItemAsync: async (k: string) => { store.delete(k); },
    __store: store, __counts: counts,
  };
});
jest.mock('@react-native-async-storage/async-storage', () => {
  const store = new Map<string, string>();
  return {
    __esModule: true,
    default: {
      getItem: async (k: string) => store.get(k) ?? null,
      setItem: async (k: string, v: string) => { store.set(k, v); },
      removeItem: async (k: string) => { store.delete(k); },
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store,
    },
  };
});

import { fetchAllPages } from '../src/lib/pagination';
import { drain, enqueue, OutboxOp } from '../src/lib/outbox';

function freshApi() {
  jest.resetModules();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const secure = require('expo-secure-store');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const asyncStore = require('@react-native-async-storage/async-storage').default;
  secure.__store.clear(); secure.__counts.get = 0; asyncStore.__store.clear();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const api = require('../src/lib/api');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const storage = require('../src/lib/storage');
  return { api, storage, secure };
}

function mockFetch(handler: (url: string, init: any) => any) {
  const calls: { url: string; init: any }[] = [];
  (global as any).fetch = jest.fn(async (url: string, init: any) => {
    calls.push({ url, init });
    const body = handler(url, init);
    return {
      ok: true, status: 200,
      text: async () => JSON.stringify(body),
      json: async () => body,
    };
  });
  return calls;
}

describe('GET dedup + TTL cache (api.ts)', () => {
  it('concurrent identical GETs share one request; joiners get clones', async () => {
    const { api } = freshApi();
    const calls = mockFetch(() => ({ data: [{ id: 'g1' }] }));
    const [a, b, c] = await Promise.all([
      api.api('/surface-grades'), api.api('/surface-grades'), api.api('/surface-grades'),
    ]);
    expect(calls).toHaveLength(1);
    a.data.push({ id: 'mutated' });
    expect(b.data).toHaveLength(1);
    expect(c.data).toHaveLength(1);
    // TTL hit after completion: still no new request, cache unpolluted.
    const d = await api.api('/surface-grades');
    expect(calls).toHaveLength(1);
    expect(d.data).toHaveLength(1);
  });

  it('inspection reads are deduped in-flight but never TTL-cached', async () => {
    const { api } = freshApi();
    let version = 1;
    const calls = mockFetch(() => ({ id: 'insp-1', version: version++ }));
    const [a, b] = await Promise.all([
      api.api('/inspections/insp-1'), api.api('/inspections/insp-1'),
    ]);
    expect(calls).toHaveLength(1);
    expect(a.version).toBe(b.version);
    const c = await api.api('/inspections/insp-1'); // sequential: live read
    expect(calls).toHaveLength(2);
    expect(c.version).toBe(2);
  });

  it('any mutation invalidates the TTL cache (incl. login user switch)', async () => {
    const { api } = freshApi();
    let grades = [{ id: 'A' }];
    const calls = mockFetch((url: string, init: any) => {
      if (url.includes('/auth/login')) return { access_token: 't2', refresh_token: 'r2' };
      if (init?.method === 'PATCH') { grades = [{ id: 'B' }]; return {}; }
      return { data: grades };
    });
    expect((await api.api('/surface-grades')).data[0].id).toBe('A');
    await api.api('/surface-grades'); // cached
    expect(calls.filter((x) => x.url.includes('surface-grades'))).toHaveLength(1);
    await api.api('/inspections/x', { method: 'PATCH', body: {} });
    expect((await api.api('/surface-grades')).data[0].id).toBe('B');
    // Login POST (next user) also invalidates.
    await api.api('/surface-grades'); // cached again
    const before = calls.filter((x) => x.url.includes('surface-grades')).length;
    await api.api('/auth/login', { method: 'POST', auth: false, body: {} });
    await api.api('/surface-grades');
    expect(calls.filter((x) => x.url.includes('surface-grades'))).toHaveLength(before + 1);
  });

  it('fresh:true bypasses cache and refreshes it', async () => {
    const { api } = freshApi();
    let n = 0;
    mockFetch(() => ({ count: ++n }));
    expect((await api.api('/notifications/unread-count')).count).toBe(1);
    expect((await api.api('/notifications/unread-count')).count).toBe(1); // TTL
    expect((await api.api('/notifications/unread-count', { fresh: true })).count).toBe(2);
    expect((await api.api('/notifications/unread-count')).count).toBe(2); // refreshed
  });

  it('failed GETs are not cached and do not jam dedup', async () => {
    const { api } = freshApi();
    let fail = true;
    (global as any).fetch = jest.fn(async () => {
      if (fail) throw new Error('down');
      return { ok: true, status: 200, text: async () => '{"data":[]}', json: async () => ({ data: [] }) };
    });
    await expect(api.api('/surface-grades')).rejects.toMatchObject({ status: 0 });
    fail = false;
    await expect(api.api('/surface-grades')).resolves.toEqual({ data: [] });
  });
});

describe('access-token memory cache (storage.ts)', () => {
  it('SecureStore is read once across many getAccess calls; save/clear update cache', async () => {
    const { storage, secure } = freshApi();
    secure.__store.set('fpa_access_token', 'tok-1');
    secure.__store.set('fpa_refresh_token', 'ref-1');
    for (let i = 0; i < 10; i++) {
      // eslint-disable-next-line no-await-in-loop
      expect(await storage.tokens.getAccess()).toBe('tok-1');
    }
    expect(secure.__counts.get).toBe(1);
    await storage.tokens.save('tok-2', 'ref-2'); // rotation
    expect(await storage.tokens.getAccess()).toBe('tok-2');
    expect(secure.__counts.get).toBe(1); // served from cache, not re-read
    await storage.tokens.clear();
    expect(await storage.tokens.getAccess()).toBeNull();
    expect(secure.__store.has('fpa_access_token')).toBe(false);
  });

  it('logout wipe kills the cached token (shared-device safety)', async () => {
    const { storage, secure } = freshApi();
    await storage.tokens.save('tok-1', 'ref-1');
    expect(await storage.tokens.getAccess()).toBe('tok-1');
    await storage.wipeLocalData();
    expect(await storage.tokens.getAccess()).toBeNull();
    expect(secure.__store.has('fpa_access_token')).toBe(false);
  });
});

describe('fetchAllPages parallel walk (pagination.ts)', () => {
  it('fetches remaining pages concurrently, order preserved', async () => {
    let inFlight = 0; let maxInFlight = 0;
    const total = 1000; const size = 200;
    const rows = await fetchAllPages(async (page: number, pageSize: number) => {
      inFlight += 1; maxInFlight = Math.max(maxInFlight, inFlight);
      await new Promise((r) => setTimeout(r, 5));
      inFlight -= 1;
      const start = (page - 1) * pageSize;
      return {
        data: Array.from({ length: Math.min(pageSize, total - start) },
          (_, i) => ({ id: `row-${start + i}` })),
        total, page, page_size: size,
      };
    }, size);
    expect(rows).toHaveLength(1000);
    expect(rows[0].id).toBe('row-0');
    expect(rows[999].id).toBe('row-999');
    expect(maxInFlight).toBeGreaterThan(1); // pages 2-5 overlapped
  });

  it('shifted rows leaving us short of total keep walking, deduped', async () => {
    // total=5, size=2: computed pages=3, but page 2 repeats a row,
    // so a 4th page is needed to collect 5 unique rows.
    const pages = [
      { data: [{ id: '1' }, { id: '2' }], total: 5 },
      { data: [{ id: '2' }, { id: '3' }], total: 5 },
      { data: [{ id: '4' }, { id: '5' }], total: 5 },
    ];
    // After 3 pages unique = {1,2,3,4,5} = total; also test true shortfall:
    const rows = await fetchAllPages(async (p) => pages[p - 1] ?? { data: [], total: 5 }, 2);
    expect(rows.map((r) => r.id)).toEqual(['1', '2', '3', '4', '5']);
    const pages2 = [
      { data: [{ id: '1' }, { id: '2' }], total: 4 },
      { data: [{ id: '2' }, { id: '3' }], total: 4 },
      { data: [{ id: '4' }], total: 4 },
    ];
    const rows2 = await fetchAllPages(async (p) => pages2[p - 1] ?? { data: [], total: 4 }, 2);
    expect(rows2.map((r) => r.id)).toEqual(['1', '2', '3', '4']);
  });
});

describe('outbox drain single-pass (outbox.ts)', () => {
  const op = (id: string, insp: string, createdAt: number): Omit<OutboxOp, 'state' | 'attempts' | 'nextAttemptAt' | 'createdAt'> => ({
    id, kind: 'submit_inspection', inspectionLocalId: insp,
    idempotencyKey: `k-${id}`, payload: {},
  });

  it('FIFO order, conflict parks + blocks same inspection only, transient stops', async () => {
    let q: OutboxOp[] = [];
    q = enqueue(q, op('a', 'insp-1', 1), 1);
    q = enqueue(q, op('b', 'insp-1', 2), 2);
    q = enqueue(q, op('c', 'insp-2', 3), 3);
    q = enqueue(q, op('d', 'insp-3', 4), 4);
    const attempted: string[] = [];
    const { queue, sent } = await drain(q, async (o) => {
      attempted.push(o.id);
      if (o.id === 'a') throw Object.assign(new Error('conflict'), { status: 409 });
      if (o.id === 'd') throw Object.assign(new Error('down'), { status: 0 });
    }, 10);
    expect(attempted).toEqual(['a', 'c', 'd']); // b blocked (same insp as conflict)
    expect(sent).toBe(1);
    expect(queue.map((o) => o.id)).toEqual(['a', 'b', 'd']); // c done/removed, input order
    expect(queue.find((o) => o.id === 'a')?.state).toBe('conflict');
    expect(queue.find((o) => o.id === 'b')?.state).toBe('queued');
    expect(queue.find((o) => o.id === 'd')?.state).toBe('queued'); // backoff retry
    // Status 0 (network): attempts never burn toward MAX_ATTEMPTS,
    // but exponential backoff still parks the retry.
    expect(queue.find((o) => o.id === 'd')?.attempts).toBe(0);
    expect(queue.find((o) => o.id === 'd')?.nextAttemptAt).toBeGreaterThan(10);
  });
});
