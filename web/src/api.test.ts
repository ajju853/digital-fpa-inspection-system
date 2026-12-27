import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, hasStoredRefreshToken, logoutSession, qs, restoreSession, tokenStore } from './api';

const jsonRes = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const tokens = (access: string, refresh: string) => ({
  access_token: access, refresh_token: refresh, token_type: 'bearer', expires_in: 900,
  user: { id: '1', username: 'qe01', full_name: 'QE', email: null, employee_id: null, is_active: true, must_change_password: false, roles: ['QUALITY_ENGINEER'], permissions: [] },
});

// Tab-scoped storage fake (DEF-008): sessionStorage only, never local.
function fakeSessionStorage() {
  const map = new Map<string, string>();
  return {
    map,
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => { map.set(k, v); },
    removeItem: (k: string) => { map.delete(k); },
    clear: () => map.clear(), key: () => null, get length() { return map.size; },
  };
}
let sessionFake: ReturnType<typeof fakeSessionStorage>;

describe('api client', () => {
  beforeEach(() => {
    sessionFake = fakeSessionStorage();
    vi.stubGlobal('sessionStorage', sessionFake);
    tokenStore.clear();
  });
  afterEach(() => { vi.unstubAllGlobals(); tokenStore.clear(); });

  it('qs skips empty values', () => {
    expect(qs({ status: 'APPROVED', limit: 25, cursor: undefined, q: '' })).toBe('?status=APPROVED&limit=25');
    expect(qs({})).toBe('');
  });

  it('DEF-008: access token memory-only, refresh token in sessionStorage only', () => {
    tokenStore.save(tokens('a1', 'r1') as never);
    expect(tokenStore.access).toBe('a1');
    // Only the refresh token is persisted, tab-scoped; access/user never.
    expect([...sessionFake.map.values()]).toEqual(['r1']);
    const ls = (globalThis as { localStorage?: Storage }).localStorage;
    if (ls) { expect(ls.length).toBe(0); }
    tokenStore.clear();
    expect(tokenStore.access).toBeNull();
    expect(sessionFake.map.size).toBe(0); // clear/logout wipes stored refresh
    expect(hasStoredRefreshToken()).toBe(false);
  });

  it('DEF-008: restoreSession rotates the stored refresh token after F5', async () => {
    // Simulate reload: memory empty, only sessionStorage survives.
    sessionFake.map.set('fpa.refresh_token.v1', 'r1');
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      expect(url.endsWith('/auth/refresh')).toBe(true);
      expect(JSON.parse(init.body as string)).toEqual({ refresh_token: 'r1' });
      return jsonRes(200, tokens('a2', 'r2'));
    });
    vi.stubGlobal('fetch', fetchMock);
    await expect(restoreSession()).resolves.toBe(true);
    expect(tokenStore.access).toBe('a2');
    expect(tokenStore.user?.username).toBe('qe01');
    // Rotated token replaces the spent one in storage (replay = reuse).
    expect([...sessionFake.map.values()]).toEqual(['r2']);
  });

  it('DEF-008: rejected stored refresh is cleared; network failure keeps it for retry', async () => {
    sessionFake.map.set('fpa.refresh_token.v1', 'dead');
    vi.stubGlobal('fetch', vi.fn(async () =>
      jsonRes(401, { error: { code: 'TOKEN_REUSE_DETECTED', message: 'revoked' } })));
    await expect(restoreSession()).resolves.toBe(false);
    expect(sessionFake.map.size).toBe(0);
    expect(tokenStore.access).toBeNull();

    sessionFake.map.set('fpa.refresh_token.v1', 'r1');
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
    await expect(restoreSession()).resolves.toBe(false);
    expect([...sessionFake.map.values()]).toEqual(['r1']); // retry next reload
  });

  it('DEF-008: restoreSession is a no-op without a stored token', async () => {
    const fetchMock = vi.fn(async () => jsonRes(200, {}));
    vi.stubGlobal('fetch', fetchMock);
    await expect(restoreSession()).resolves.toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('attaches bearer token and parses JSON', async () => {
    tokenStore.save(tokens('a1', 'r1') as never);
    const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
      expect((init.headers as Record<string, string>).Authorization).toBe('Bearer a1');
      return jsonRes(200, { ok: true });
    });
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/dashboard/summary')).resolves.toEqual({ ok: true });
  });

  it('401 triggers single refresh rotation then retries once', async () => {
    tokenStore.save(tokens('old-access', 'old-refresh') as never);
    let calls = 0;
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      calls += 1;
      if (url.endsWith('/auth/refresh')) {
        expect(JSON.parse(init.body as string)).toEqual({ refresh_token: 'old-refresh' });
        return jsonRes(200, tokens('new-access', 'new-refresh'));
      }
      const auth = (init.headers as Record<string, string>).Authorization;
      return auth === 'Bearer new-access' ? jsonRes(200, { ok: true }) : jsonRes(401, { error: { code: 'UNAUTHORIZED', message: 'expired' } });
    });
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/machines')).resolves.toEqual({ ok: true });
    expect(calls).toBe(3); // original + refresh + retry
    expect(tokenStore.access).toBe('new-access');
    expect(tokenStore.refresh).toBe('new-refresh'); // rotated pair replaced old
  });

  it('failed refresh clears session and surfaces safe error', async () => {
    tokenStore.save(tokens('a1', 'r1') as never);
    vi.stubGlobal('fetch', vi.fn(async (url: string) =>
      url.endsWith('/auth/refresh')
        ? jsonRes(401, { error: { code: 'UNAUTHORIZED', message: 'bad refresh' } })
        : jsonRes(401, { error: { code: 'UNAUTHORIZED', message: 'expired', request_id: 'req-123' } })));
    await expect(api('/machines')).rejects.toBeInstanceOf(ApiError);
    expect(tokenStore.access).toBeNull();
  });

  it('error envelope maps to ApiError with request id; 403 is permission-safe', async () => {
    vi.stubGlobal('fetch', vi.fn(async () =>
      jsonRes(403, { error: { code: 'FORBIDDEN', message: 'Missing permission: users:manage', request_id: 'abc' } })));
    const err: ApiError = await api<never>('/users', { method: 'POST', body: {} }).catch((e) => e as ApiError);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.requestId).toBe('abc');
  });

  it('network failure becomes a friendly ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fetch failed'); }));
    const err: ApiError = await api<never>('/machines').catch((e) => e as ApiError);
    expect(err.code).toBe('NETWORK_ERROR');
  });
});

describe('logoutSession (item 1: server-side revocation)', () => {
  beforeEach(() => {
    sessionFake = fakeSessionStorage();
    vi.stubGlobal('sessionStorage', sessionFake);
    tokenStore.clear();
  });
  afterEach(() => { vi.unstubAllGlobals(); tokenStore.clear(); });

  it('POSTs {refresh_token} to /auth/logout and clears local tokens', async () => {
    tokenStore.save(tokens('a1', 'r1') as never);
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(init.body as string) });
      return jsonRes(200, { message: 'logged out' });
    }));
    await logoutSession();
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain('/auth/logout');
    expect(calls[0].body).toEqual({ refresh_token: 'r1' }); // regression: was {} → 422, never revoked
    expect(tokenStore.access).toBeNull();
    expect(tokenStore.refresh).toBeNull();
    expect(tokenStore.user).toBeNull();
    expect(sessionFake.map.size).toBe(0); // DEF-008: stored refresh wiped
  });

  it('clears local tokens even when the server call fails', async () => {
    tokenStore.save(tokens('a1', 'r1') as never);
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fetch failed'); }));
    await expect(logoutSession()).resolves.toBeUndefined();
    expect(tokenStore.access).toBeNull();
    expect(tokenStore.refresh).toBeNull();
  });

  it('FPA-QA-004: logout 401 (expired access) refreshes then retries logout', async () => {
    tokenStore.save(tokens('expired-access', 'r1') as never);
    const calls: { url: string; body: unknown }[] = [];
    let logoutAttempts = 0;
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(init.body as string) });
      if (url.endsWith('/auth/refresh')) return jsonRes(200, tokens('new-access', 'r2'));
      logoutAttempts += 1;
      return logoutAttempts === 1
        ? jsonRes(401, { error: { code: 'TOKEN_EXPIRED', message: 'expired' } })
        : jsonRes(200, { message: 'logged out' });
    }));
    await logoutSession();
    expect(calls.map((c) => c.url.split('/').slice(-2).join('/'))).toEqual([
      'auth/logout', 'auth/refresh', 'auth/logout',
    ]);
    // Retry revokes the ROTATED refresh token, not the stale one.
    expect(calls[2].body).toEqual({ refresh_token: 'r2' });
    expect(tokenStore.access).toBeNull();
    expect(tokenStore.refresh).toBeNull();
  });

  it('skips the server call when there is no refresh token', async () => {
    const fetchMock = vi.fn(async () => jsonRes(200, {}));
    vi.stubGlobal('fetch', fetchMock);
    await logoutSession();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(tokenStore.access).toBeNull();
  });
});
