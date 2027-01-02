/**
 * API client — HLD/LLD contract: base http://localhost:8000/api/v1 (configurable,
 * no hardcoded secrets/keys), Bearer auth, refresh-on-401 (single-flight),
 * Idempotency-Key on create/submit, errors {error:{code,message,details}}.
 * TLS: production server URL must be HTTPS (SEC-FPA-001, enforced in
 * validateServerUrl for saved, env-provided and newly-set URLs alike;
 * http LAN is a dev-build-only allowance). Relies on OS trust store —
 * see README security notes (pinning = future ADR).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { KEYS, tokens, wipeLocalData } from './storage';
import { validateServerUrl } from './validate';
import { resolvePhotoForUse } from './photoVault';

const FALLBACK_BASE = 'http://localhost:8000/api/v1';
/** Env-provided base is validated like any other (SEC-FPA-001): an
 * http LAN EXPO_PUBLIC_API_URL baked into a production build is
 * ignored rather than silently sending credentials in cleartext. */
export const DEFAULT_BASE = (() => {
  const env = process.env.EXPO_PUBLIC_API_URL;
  return env && validateServerUrl(env).ok ? validateServerUrl(env).value : FALLBACK_BASE;
})();
let baseCache: string | null = null;
/** Base-URL change listeners (e.g. AI health cache): a server switch
 * must not leave stale per-server state behind. Listener registry
 * avoids an api <-> aiApi import cycle. */
const baseChangeListeners = new Set<() => void>();
export function onBaseUrlChange(fn: () => void): () => void {
  baseChangeListeners.add(fn);
  return () => { baseChangeListeners.delete(fn); };
}
export async function getBase(): Promise<string> {
  if (baseCache) return baseCache;
  const saved = await AsyncStorage.getItem(KEYS.serverUrl).catch(() => null);
  // A URL saved by an older/dev build that production rules now reject
  // (e.g. http LAN) is not honoured — fall back instead of cleartext.
  baseCache = saved && validateServerUrl(saved).ok
    ? validateServerUrl(saved).value : DEFAULT_BASE;
  return baseCache as string;
}
/** Set the API base. Validates here too (defense in depth) so no caller
 * can persist a cleartext production server by skipping the UI check. */
export async function setBase(url: string): Promise<string> {
  const v = validateServerUrl(url);
  if (!v.ok) throw new Error(v.error ?? 'Invalid server URL.');
  const changed = baseCache !== v.value;
  baseCache = v.value;
  clearApiCache(); // cached reads belong to the previous server
  if (changed) baseChangeListeners.forEach((fn) => { try { fn(); } catch { /* listener best-effort */ } });
  await AsyncStorage.setItem(KEYS.serverUrl, v.value);
  return v.value;
}

/**
 * GET de-duplication + short-TTL cache (focus-refetch storms: every
 * screen refetches on focus and several mount at once asking for the
 * same reference data — /surface-grades alone is fetched by 4 screens,
 * /notifications/unread-count on every tab change).
 *
 * - In-flight sharing applies to ALL GETs: concurrent identical GETs
 *   share one network request. No staleness beyond the concurrency
 *   window itself.
 * - TTL caching applies ONLY to the allowlisted reference/badge reads
 *   below. Inspection records, review queues, history, /auth/me etc.
 *   are never TTL-cached, so sync/conflict decisions always read live
 *   server state. Callers may opt in/out per request via
 *   opts.cacheTtlMs, or force a live read with opts.fresh.
 * - ANY non-GET request (login, logout, every mutation — success or
 *   failure, since a timed-out mutation may still have applied)
 *   invalidates the whole cache and the in-flight map, and bumps a
 *   generation counter so a GET that started before the mutation
 *   cannot repopulate the cache with pre-mutation data when it lands.
 *   That also covers user switch: login/logout are POSTs, so one
 *   user's cached reads can never serve the next user. Backend RBAC
 *   remains the authority regardless — this cache only skips reads.
 * - Cached/shared results are JSON-cloned for every caller except the
 *   first, so a screen mutating its copy cannot pollute the cache or
 *   another screen's data. (Responses are JSON by construction.)
 */
const GET_TTL_RULES: { re: RegExp; ttlMs: number }[] = [
  { re: /^\/i18n\/checkpoint-translations(\?|$)/, ttlMs: 300_000 },
  { re: /^\/(surface-grades|production-areas)(\?|$)/, ttlMs: 60_000 },
  { re: /^\/(machines|parts|gauges)(\?|$)/, ttlMs: 60_000 },
  { re: /^\/notifications\/unread-count(\?|$)/, ttlMs: 10_000 },
  { re: /^\/dashboard\/shop-floor(\?|$)/, ttlMs: 10_000 },
];
const MAX_CACHE_ENTRIES = 64;
interface CacheEntry { at: number; ttlMs: number; data: unknown }
const getCache = new Map<string, CacheEntry>();
const inFlightGets = new Map<string, Promise<any>>();
let cacheGeneration = 0;
export function clearApiCache(): void {
  cacheGeneration += 1;
  getCache.clear();
  inFlightGets.clear();
}
const cloneJson = <T,>(v: T): T =>
  (v === null || typeof v !== 'object' ? v : JSON.parse(JSON.stringify(v)));
function ttlFor(path: string, opts: Opts): number {
  if (opts.cacheTtlMs !== undefined) return opts.cacheTtlMs;
  return GET_TTL_RULES.find((r) => r.re.test(path))?.ttlMs ?? 0;
}

export class ApiError extends Error {
  status: number; code: string; details: any; apiMessage: string;
  constructor(status: number, code: string, message: string, details?: any) {
    super(message); this.status = status; this.code = code; this.details = details; this.apiMessage = message;
  }
}
let refreshing: Promise<boolean> | null = null;
/** Shared single-flight refresh for non-api() callers (AuthImage):
 * photo <Image> loads bypass api(), so an access token that expired
 * while a screen sat open 401'd every thumbnail with no recovery.
 * AuthImage calls this on load error and retries once with the new
 * token; concurrent image errors share this one refresh. */
export function refreshAccessToken(): Promise<boolean> {
  return tryRefresh();
}
async function tryRefresh(): Promise<boolean> {
  if (refreshing) return refreshing;
  const request = (async (): Promise<boolean> => {
    // Everything inside try/finally: a getRefresh() rejection must not
    // leave a permanently-rejected single-flight promise behind.
    // Bounded by an abort timeout covering headers AND body — a hung
    // refresh otherwise hangs every 401'd request behind it forever.
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 15000);
    try {
      const refresh = await tokens.getRefresh();
      if (!refresh) return false;
      const base = await getBase();
      const r = await fetch(`${base}/auth/refresh`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh_token: refresh }), signal: ctrl.signal });
      if (!r.ok) return false;
      const d = await r.json();
      if (d.access_token) { await tokens.save(d.access_token, d.refresh_token || refresh); return true; }
      return false;
    } catch { return false; } finally { clearTimeout(timer); }
  })();
  refreshing = request;
  const reset = () => { if (refreshing === request) refreshing = null; };
  request.then(reset, reset);
  return request;
}
interface Opts {
  method?: string; body?: any; idempotencyKey?: string; auth?: boolean;
  timeoutMs?: number;
  /** GET only: TTL-cache lifetime override (0 = never cache). */
  cacheTtlMs?: number;
  /** GET only: bypass cache + in-flight sharing, always hit network. */
  fresh?: boolean;
  /** Return the raw response text (SSE endpoints); errors still throw
   * the parsed {error:{code,message}} envelope. */
  rawText?: boolean;
}
export async function api<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const method = (opts.method ?? 'GET').toUpperCase();
  if (method !== 'GET' || retried) {
    try {
      return await apiInner<T>(path, opts, retried);
    } finally {
      // Any mutation (or login/logout) may have changed what cached
      // GETs would return — invalidate even on failure/timeout.
      if (method !== 'GET') clearApiCache();
    }
  }
  if (opts.fresh) {
    const key = await getKey(path, opts);
    // Evict this key and bump the generation BEFORE fetching: a GET
    // already in flight for the same key started earlier, so it must
    // neither be joined by later callers nor overwrite the fresh
    // result in the cache when it lands after it.
    cacheGeneration += 1;
    const generation = cacheGeneration;
    getCache.delete(key);
    inFlightGets.delete(key);
    const data = await apiInner<T>(path, opts, false);
    const ttlMs = ttlFor(path, opts);
    if (ttlMs > 0 && generation === cacheGeneration) {
      storeCachedEntry(key, ttlMs, data);
    }
    // Clone for the first caller too: joiners clone after awaiting the
    // shared promise, and this caller's continuation is queued first,
    // so returning the original would let it mutate joiners' data.
    return cloneJson(data);
  }
  const key = await getKey(path, opts);
  const ttlMs = ttlFor(path, opts);
  if (ttlMs > 0) {
    const hit = getCache.get(key);
    // Honour the stricter of the stored TTL and this caller's TTL:
    // cacheTtlMs:1000 must not be served a 5s-old entry just because
    // an earlier caller cached it for 60s.
    if (hit && Date.now() - hit.at < Math.min(hit.ttlMs, ttlMs)) {
      getCache.delete(key); getCache.set(key, hit); // LRU touch
      return cloneJson(hit.data) as T;
    }
    if (hit) getCache.delete(key);
  }
  const pending = inFlightGets.get(key);
  if (pending) return cloneJson(await pending) as T;
  const generation = cacheGeneration;
  const request = apiInner<T>(path, opts, false);
  inFlightGets.set(key, request);
  try {
    const data = await request;
    // A mutation settled while this GET was in flight: its result may
    // predate that mutation, so it must not enter the cache.
    if (ttlMs > 0 && generation === cacheGeneration) {
      storeCachedEntry(key, ttlMs, data);
    }
    // Clone for the first caller too: joiners clone after awaiting the
    // shared promise, and this caller's continuation is queued first,
    // so returning the original would let it mutate joiners' data.
    return cloneJson(data);
  } finally {
    if (inFlightGets.get(key) === request) inFlightGets.delete(key);
  }
}
async function getKey(path: string, opts: Opts): Promise<string> {
  const base = await getBase();
  // timeoutMs is part of the key: a 5s boot probe must not join (or be
  // joined by) a default-timeout read with different failure semantics.
  return `${base}|${opts.auth === false ? 'anon' : 'auth'}|${opts.timeoutMs ?? ''}|${path}`;
}
function storeCachedEntry(key: string, ttlMs: number, data: unknown): void {
  getCache.delete(key);
  getCache.set(key, { at: Date.now(), ttlMs, data: cloneJson(data) });
  while (getCache.size > MAX_CACHE_ENTRIES) {
    const oldest = getCache.keys().next().value as string;
    getCache.delete(oldest);
  }
}
async function apiInner<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const base = await getBase();
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (opts.auth !== false) { const t = await tokens.getAccess(); if (t) headers.Authorization = `Bearer ${t}`; }
  if (opts.idempotencyKey) headers['Idempotency-Key'] = opts.idempotencyKey;
  const ctrl = new AbortController();
  const timeoutMs = opts.timeoutMs !== undefined && Number.isFinite(opts.timeoutMs) && opts.timeoutMs > 0
    ? opts.timeoutMs : 20000;
  // Distinguish our own deadline from a dead network: a 60s AI chat
  // timeout is NOT "offline". Status stays 0 so isNetworkError /
  // offline-queue callers keep their existing behaviour; only the
  // code changes (TIMEOUT vs NETWORK).
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${base}${path}`, { method: opts.method ?? 'GET', headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined, signal: ctrl.signal });
  } catch {
    clearTimeout(timer);
    if (timedOut) throw new ApiError(0, 'TIMEOUT', 'Request timed out. Please retry.');
    throw new ApiError(0, 'NETWORK', 'Cannot reach server. Check connection / server URL.');
  }
  if (res.status === 401 && !retried && opts.auth !== false) {
    clearTimeout(timer);
    if (await tryRefresh()) return api<T>(path, opts, true);
    throw new ApiError(401, 'UNAUTHORIZED', 'Session expired. Please log in again.');
  }
  // Timer stays armed until the body is fully read: clearing it when
  // headers arrive let a stalled body hang the caller forever.
  let text: string;
  try { text = await res.text(); }
  catch {
    if (timedOut) throw new ApiError(0, 'TIMEOUT', 'Request timed out. Please retry.');
    throw new ApiError(0, 'NETWORK', 'Cannot reach server. Check connection / server URL.');
  }
  finally { clearTimeout(timer); }
  let data: any = null; try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
  if (!res.ok) {
    const err = data?.error ?? {};
    throw new ApiError(res.status, err.code || 'ERROR', err.message || 'Request failed. Please try again.', err.details);
  }
  return (opts.rawText ? text : data) as T;
}
/**
 * Streaming POST (SSE): delivers body text incrementally via XHR
 * onprogress — React Native fetch buffers the whole body, which made
 * the AI sheet wait for full CPU generation before showing anything
 * (sources/token events existed on the wire but never rendered).
 * Same guarantees as api(): Bearer auth, single refresh-on-401 retry
 * (only before any chunk was delivered), bounded timeout with
 * TIMEOUT vs NETWORK distinction, error envelope on non-2xx.
 * onChunk receives (delta, fullTextSoFar). Resolves full text.
 */
export async function apiStreamText(
  path: string,
  opts: { body?: any; timeoutMs?: number; signal?: AbortSignal;
          onChunk?: (delta: string, full: string) => void } = {},
  retried = false,
): Promise<string> {
  const base = await getBase();
  const token = await tokens.getAccess();
  const timeoutMs = opts.timeoutMs !== undefined
    && Number.isFinite(opts.timeoutMs) && opts.timeoutMs > 0
    ? opts.timeoutMs : 60000;
  try {
    return await new Promise<string>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      let delivered = 0;
      let settled = false;
      const done = (fn: () => void) => {
        if (!settled) { settled = true; cleanup(); fn(); }
      };
      const timer = setTimeout(() => {
        done(() => {
          try { xhr.abort(); } catch { /* already closed */ }
          reject(new ApiError(0, 'TIMEOUT',
            'Request timed out. Please retry.'));
        });
      }, timeoutMs);
      const onAbort = () => done(() => {
        try { xhr.abort(); } catch { /* already closed */ }
        const e = new Error('Request stopped') as Error & { code: string };
        e.name = 'AbortError'; e.code = 'AI_ABORTED';
        reject(e);
      });
      const cleanup = () => {
        clearTimeout(timer);
        opts.signal?.removeEventListener('abort', onAbort);
      };
      if (opts.signal?.aborted) { onAbort(); return; }
      opts.signal?.addEventListener('abort', onAbort, { once: true });
      xhr.open('POST', `${base}${path}`);
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.setRequestHeader('Accept', 'text/event-stream');
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.onprogress = () => {
        const full = xhr.responseText ?? '';
        if (full.length > delivered) {
          const delta = full.slice(delivered);
          delivered = full.length;
          try { opts.onChunk?.(delta, full); } catch { /* UI best-effort */ }
        }
      };
      xhr.onerror = () => done(() => reject(new ApiError(
        0, 'NETWORK',
        'Cannot reach server. Check connection / server URL.')));
      xhr.onload = () => done(() => {
        const text = xhr.responseText ?? '';
        if (xhr.status >= 200 && xhr.status < 300) { resolve(text); return; }
        let data: any = null;
        try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
        const err = data?.error ?? {};
        reject(new ApiError(xhr.status, err.code || 'ERROR',
          err.message || 'Request failed. Please try again.',
          err.details));
      });
      xhr.send(opts.body !== undefined ? JSON.stringify(opts.body) : undefined);
    });
  } catch (e) {
    // Refresh once on 401 — only when nothing streamed yet (a retry
    // after partial delivery would duplicate events to the caller).
    if (e instanceof ApiError && e.status === 401 && !retried
        && await tryRefresh()) {
      return apiStreamText(path, opts, true);
    }
    throw e;
  } finally {
    clearApiCache(); // POST: same invalidation rule as api()
  }
}

/**
 * Multipart POST with the same guarantees as api(): refresh-on-401
 * (single retry), a bounded 60s abort covering headers AND body (a
 * hung socket otherwise hangs the sync drain / queue flush behind
 * it forever — the in-flight flush promise never settles), the
 * standard {error:{code,message,details}} envelope, and GET-cache
 * invalidation. buildForm is called per attempt: a FormData body
 * consumed by a 401'd request must not be replayed as-is.
 * Slice-E audit: changeover/NCR/IQC/golden photo uploads previously
 * hand-rolled fetch() with none of this — an expired access token
 * failed them outright and a stalled connection wedged auto-sync.
 */
export async function apiMultipart<T = any>(
  path: string, buildForm: () => FormData,
  opts: { networkMessage?: string; errorMessage?: string } = {},
): Promise<T> {
  const base = await getBase();
  try {
    for (let attempt = 0; ; attempt += 1) {
      const t = await tokens.getAccess();
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 60000);
      let res: Response;
      try {
        res = await fetch(`${base}${path}`, {
          method: 'POST',
          headers: t ? { Authorization: `Bearer ${t}` } : {},
          body: buildForm(), signal: ctrl.signal,
        });
      } catch {
        clearTimeout(timer);
        throw new ApiError(0, 'NETWORK',
          opts.networkMessage
            ?? 'Cannot reach server. Check connection / server URL.');
      }
      if (res.status === 401 && attempt === 0) {
        clearTimeout(timer);
        // Drain the 401 body so the connection can be reused.
        await res.text().catch(() => '');
        if (await tryRefresh()) continue;
        throw new ApiError(401, 'UNAUTHORIZED',
          'Session expired. Please log in again.');
      }
      try {
        const text = await res.text();
        let data: any = null;
        try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
        if (!res.ok) {
          const err = data?.error ?? {};
          throw new ApiError(res.status, err.code || 'ERROR',
            err.message || opts.errorMessage
              || 'Upload failed. Please retry.', err.details);
        }
        return (data ?? {}) as T;
      } catch (e) {
        if (e instanceof ApiError) throw e;
        throw new ApiError(0, 'NETWORK',
          opts.networkMessage
            ?? 'Cannot reach server. Check connection / server URL.');
      } finally { clearTimeout(timer); }
    }
  } finally {
    clearApiCache(); // server state changed (or may have)
  }
}
export async function uploadPhoto(photoId: string, uri: string): Promise<any> {
  // Vault photos (FPA-QA-018) decrypt to a short-lived cache temp for
  // the multipart upload and are deleted right after; legacy cache
  // URIs upload as-is, and a purged legacy file throws
  // PhotoMissingError so the user is told to retake.
  // preview:true reuses the temp seeded at capture (no re-decrypt of
  // the photo we just encrypted); cleanup only releases the ref.
  const resolved = await resolvePhotoForUse(uri, undefined, { preview: true });
  try {
    return await apiMultipart(`/photos/${photoId}/upload`, () => {
      const form = new FormData();
      form.append('file', { uri: resolved.uri, name: `photo_${photoId}.jpg`, type: 'image/jpeg' } as any);
      return form;
    }, {
      networkMessage: 'Photo upload failed — no connection.',
      errorMessage: 'Photo upload failed. Please retry.',
    });
  } finally {
    await resolved.cleanup();
  }
}
export const isNetworkError = (e: any) => e instanceof ApiError && e.status === 0;

/**
 * Logout: revoke the refresh-token family server-side FIRST (backend
 * POST /auth/logout requires {refresh_token}; without it the session stayed
 * alive server-side), then always wipe local data (tokens, offline
 * encryption key, drafts/outbox/caches) even if the server call fails or
 * the device is offline. If the access token already expired, api()'s
 * refresh-on-401 rotates it and retries; revoking the family covers the
 * rotated token too.
 */
export async function logoutSession(): Promise<void> {
  try {
    const refresh = await tokens.getRefresh();
    if (refresh) await api('/auth/logout', { method: 'POST', body: { refresh_token: refresh } });
  } catch { /* offline / already revoked — local wipe below still happens */ }
  clearApiCache(); // also when no refresh token meant no logout POST ran
  await wipeLocalData();
}
