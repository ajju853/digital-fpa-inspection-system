import type { TokenResponse, User } from './types';

// Security (docs/SECURITY.md, DEF-008): the ACCESS token lives only in
// memory. The REFRESH token alone is kept in tab-scoped sessionStorage so
// F5 / reload restores the session (restoreSession rotates it on load).
// Never localStorage: sessionStorage dies with the tab, so a shared
// shop-floor PC does not keep a session after the tab is closed.
// Trade-off, explicit: an XSS payload CAN read sessionStorage (it cannot
// read the in-memory access token directly). Mitigations: React escaping,
// no dangerouslySetInnerHTML, backend refresh rotation + reuse detection
// (a replayed/stolen-then-reused token revokes the whole family) and
// logout/password-change revocation. The proper fix is an httpOnly
// refresh cookie, which needs backend auth changes — see docs/SECURITY.md.
// No secrets in the frontend bundle.
const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api/v1';

export class ApiError extends Error {
  code: string; status: number; details: unknown; requestId: string | null;
  constructor(status: number, code: string, message: string, details?: unknown, requestId?: string | null) {
    super(message); this.status = status; this.code = code; this.details = details; this.requestId = requestId ?? null;
  }
}

let accessToken: string | null = null;
let refreshToken: string | null = null;
let currentUser: User | null = null;

const REFRESH_STORAGE_KEY = 'fpa.refresh_token.v1';
// Storage may be unavailable (privacy mode / non-browser tests): every
// access is guarded and failure degrades to the old memory-only behaviour
// (reload requires sign-in), never to a crash or a localStorage fallback.
function storedRefresh(): string | null {
  try {
    return typeof sessionStorage !== 'undefined'
      ? sessionStorage.getItem(REFRESH_STORAGE_KEY) : null;
  } catch { return null; }
}
function persistRefresh(token: string | null) {
  try {
    if (typeof sessionStorage === 'undefined') return;
    if (token) sessionStorage.setItem(REFRESH_STORAGE_KEY, token);
    else sessionStorage.removeItem(REFRESH_STORAGE_KEY);
  } catch { /* memory-only fallback */ }
}
export function hasStoredRefreshToken(): boolean {
  return !!refreshToken || !!storedRefresh();
}

/**
 * In-flight GET de-duplication: concurrent identical GETs (several
 * components mounting / polling at once outside React Query, which
 * owns TTL caching — deliberately no TTL cache here, so queues and
 * records are never served stale) share one network request.
 * - Key includes the access token, so a user switch can never join
 *   the previous user's request; token save/clear and any non-GET
 *   also drop the map, so a GET issued after a mutation/login never
 *   joins one started before it.
 * - Every caller gets a JSON clone, so mutating a result cannot
 *   pollute another caller's copy.
 */
const inFlightGets = new Map<string, Promise<unknown>>();
function clearInFlightGets(): void { inFlightGets.clear(); }
const cloneJson = <T,>(v: T): T =>
  (v === null || typeof v !== 'object' ? v : JSON.parse(JSON.stringify(v)) as T);

export const tokenStore = {
  get access() { return accessToken; },
  get refresh() { return refreshToken; },
  get user() { return currentUser; },
  save(tokens: TokenResponse) {
    clearInFlightGets(); // identity may have changed; never join across users
    accessToken = tokens.access_token;
    refreshToken = tokens.refresh_token;
    currentUser = tokens.user;
    persistRefresh(tokens.refresh_token); // refresh only, never access/user
  },
  saveUser(user: User) { currentUser = user; },
  clear() {
    clearInFlightGets();
    accessToken = null; refreshToken = null; currentUser = null;
    persistRefresh(null);
  },
};

let onSessionExpired: (() => void) | null = null;
export function setSessionExpiredHandler(fn: () => void) { onSessionExpired = fn; }

// Single-flight refresh with rotation: concurrent 401s share one call, and the
// rotated pair atomically replaces the old one in memory.
type RefreshResult = 'ok' | 'rejected' | 'network';
let refreshPromise: Promise<RefreshResult> | null = null;
async function refreshTokens(): Promise<RefreshResult> {
  if (!refreshPromise) {
    const request = (async (): Promise<RefreshResult> => {
      const rt = refreshToken;
      if (!rt) return 'rejected';
      // Bounded incl. body read: a hung refresh otherwise hangs every
      // 401'd request (and session restore) behind it forever. An
      // abort classifies as 'network', preserving the stored token.
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 15_000);
      try {
        const res = await fetch(`${BASE}/auth/refresh`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: rt }), signal: ctrl.signal,
        });
        if (!res.ok) return 'rejected';
        tokenStore.save((await res.json()) as TokenResponse);
        return 'ok';
      } catch { return 'network'; } finally { clearTimeout(timer); }
    })();
    refreshPromise = request;
    const reset = () => { if (refreshPromise === request) refreshPromise = null; };
    request.then(reset, reset);
  }
  return refreshPromise;
}

/**
 * DEF-008: restore the session after F5/reload from the tab-scoped
 * stored refresh token. The stored token is ROTATED on use (backend
 * marks it rotated; replay revokes the family), and the rotated pair
 * replaces it in sessionStorage via tokenStore.save. A rejected token
 * (expired/revoked/reused) is cleared so the login page is final; a
 * network failure keeps the stored token so the next reload can retry
 * instead of destroying a still-valid session while offline.
 */
export async function restoreSession(): Promise<boolean> {
  if (accessToken) return true;
  const stored = storedRefresh();
  if (!stored) return false;
  refreshToken = stored;
  const result = await refreshTokens();
  if (result === 'ok') return true;
  if (result === 'rejected') tokenStore.clear();
  else refreshToken = null; // keep stored token for a later retry
  return false;
}

async function parseError(res: Response, signal?: AbortSignal): Promise<ApiError> {
  // Safe error surfacing: show the backend's user-facing message + request ref only,
  // never raw stack/detail payloads.
  let code = 'HTTP_ERROR';
  let message = res.status === 403 ? 'You do not have permission for this action.'
    : res.status === 404 ? 'The requested record was not found.'
    : `Request failed (${res.status}). Please try again.`;
  let details: unknown; let requestId: string | null = null;
  try {
    const body = await res.json();
    if (body?.error) {
      code = body.error.code ?? code;
      if (typeof body.error.message === 'string' && body.error.message.length < 300) message = body.error.message;
      details = body.error.details; requestId = body.error.request_id ?? null;
    }
  } catch (err) {
    if (signal?.aborted) throw err; // timeout mid-body: caller maps to NETWORK_ERROR
    /* non-JSON error body */
  }
  return new ApiError(res.status, code, message, details, requestId);
}

interface RequestOpts {
  method?: string; body?: unknown; formData?: FormData; retry?: boolean;
  /** Abort timeout covering headers AND body read. Defaults: 30s JSON,
   * 120s formData uploads / apiBlob downloads. */
  timeoutMs?: number;
}

const networkError = () =>
  new ApiError(0, 'NETWORK_ERROR', 'Cannot reach the server. Check your connection and try again.');

/**
 * One request with refresh-on-401 (once) and a hard timeout. The
 * timer stays armed while `consume` reads the body — clearing it at
 * headers (or having none, as before) let a stalled body/download
 * hang the caller forever. The 401 retry gets its own fresh window;
 * refresh itself is separately bounded in refreshTokens().
 */
async function withResponse<T>(
  path: string, opts: RequestOpts, consume: (res: Response, signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let body: BodyInit | undefined;
  if (opts.formData) body = opts.formData;
  else if (opts.body !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(opts.body); }
  const timeoutMs = opts.timeoutMs !== undefined && Number.isFinite(opts.timeoutMs) && opts.timeoutMs > 0
    ? opts.timeoutMs : (opts.formData ? 120_000 : 30_000);
  const ctrl = new AbortController();
  let timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: opts.method ?? 'GET', headers, body, credentials: 'same-origin', signal: ctrl.signal,
    });
  } catch { clearTimeout(timer); throw networkError(); }
  if (res.status === 401 && opts.retry !== false && !path.startsWith('/auth/')) {
    clearTimeout(timer);
    const refreshed = await refreshTokens();
    if (refreshed === 'ok') {
      res.body?.cancel().catch(() => { /* discard unread 401 body */ });
      return withResponse(path, { ...opts, retry: false }, consume);
    }
    // Only a server rejection ends the session; a network blip during
    // refresh must not destroy a still-valid stored refresh token.
    if (refreshed === 'rejected') { tokenStore.clear(); onSessionExpired?.(); }
    timer = setTimeout(() => ctrl.abort(), timeoutMs); // bound the error-body read below
  }
  try {
    return await consume(res, ctrl.signal);
  } catch (err) {
    if (ctrl.signal.aborted && !(err instanceof ApiError)) throw networkError();
    throw err;
  } finally { clearTimeout(timer); }
}

async function apiInner<T>(path: string, opts: RequestOpts): Promise<T> {
  return withResponse(path, opts, async (res, signal) => {
    if (!res.ok) throw await parseError(res, signal);
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  });
}

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const method = (opts.method ?? 'GET').toUpperCase();
  if (method !== 'GET' || opts.body !== undefined || opts.formData) {
    // A mutation may change what in-flight GETs would return: drop
    // joinability before it runs and again when it settles (success
    // or failure — a timed-out mutation may still have applied).
    if (method !== 'GET') clearInFlightGets();
    try { return await apiInner<T>(path, opts); }
    finally { if (method !== 'GET') clearInFlightGets(); }
  }
  const key = `${accessToken ?? ''}|${opts.retry === false ? 'noretry' : 'retry'}|${opts.timeoutMs ?? ''}|${path}`;
  const pending = inFlightGets.get(key);
  if (pending) return cloneJson(await pending) as T;
  const request = apiInner<T>(path, opts);
  inFlightGets.set(key, request);
  try {
    return cloneJson(await request);
  } finally {
    if (inFlightGets.get(key) === request) inFlightGets.delete(key);
  }
}

/** Authenticated binary download (QR label PDF, report export, photo content).
 * Pass opts for POST-generated files (e.g. bulk QR-label PDF). */
export async function apiBlob(path: string, opts: RequestOpts = {}): Promise<{ blob: Blob; filename: string | null }> {
  const method = (opts.method ?? 'GET').toUpperCase();
  if (method !== 'GET') clearInFlightGets(); // POST-generated files may mutate state
  try {
    return await withResponse(path, { timeoutMs: 120_000, ...opts }, async (res, signal) => {
      if (!res.ok) throw await parseError(res, signal);
      const disp = res.headers.get('content-disposition') || '';
      const match = /filename="?([^";]+)"?/.exec(disp);
      return { blob: await res.blob(), filename: match ? match[1] : null };
    });
  } finally {
    if (method !== 'GET') clearInFlightGets();
  }
}

/**
 * Logout: revoke the refresh-token family server-side (backend
 * POST /auth/logout requires {refresh_token} — sending {} 422s and leaves
 * the session alive), then always clear local state even if the call fails.
 * Skips the server call entirely when there is no refresh token.
 * FPA-QA-004: backend authenticates logout by refresh-token possession,
 * so an expired access token in the Authorization header no longer
 * blocks revocation. Belt-and-braces: if logout still 401s (e.g. an
 * older backend requiring a live access token — /auth/* is excluded
 * from the refresh-retry), refresh explicitly and retry
 * logout once with the rotated pair.
 */
export async function logoutSession(): Promise<void> {
  const refresh = tokenStore.refresh;
  try {
    if (refresh) {
      try {
        await api('/auth/logout', { method: 'POST', body: { refresh_token: refresh }, retry: false });
      } catch (err) {
        if (err instanceof ApiError && err.status === 401
            && await refreshTokens() === 'ok') {
          await api('/auth/logout', {
            method: 'POST',
            body: { refresh_token: tokenStore.refresh },
            retry: false,
          });
        } else {
          throw err;
        }
      }
    }
  } catch { /* local logout regardless */ }
  tokenStore.clear();
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  const s = sp.toString();
  return s ? `?${s}` : '';
}
