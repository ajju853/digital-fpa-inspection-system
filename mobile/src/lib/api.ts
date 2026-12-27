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
  baseCache = v.value;
  await AsyncStorage.setItem(KEYS.serverUrl, v.value);
  return v.value;
}

export class ApiError extends Error {
  status: number; code: string; details: any; apiMessage: string;
  constructor(status: number, code: string, message: string, details?: any) {
    super(message); this.status = status; this.code = code; this.details = details; this.apiMessage = message;
  }
}
let refreshing: Promise<boolean> | null = null;
async function tryRefresh(): Promise<boolean> {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    const refresh = await tokens.getRefresh();
    if (!refresh) return false;
    try {
      const base = await getBase();
      const r = await fetch(`${base}/auth/refresh`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh_token: refresh }) });
      if (!r.ok) return false;
      const d = await r.json();
      if (d.access_token) { await tokens.save(d.access_token, d.refresh_token || refresh); return true; }
      return false;
    } catch { return false; } finally { refreshing = null; }
  })();
  return refreshing;
}
interface Opts { method?: string; body?: any; idempotencyKey?: string; auth?: boolean; timeoutMs?: number; }
export async function api<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const base = await getBase();
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (opts.auth !== false) { const t = await tokens.getAccess(); if (t) headers.Authorization = `Bearer ${t}`; }
  if (opts.idempotencyKey) headers['Idempotency-Key'] = opts.idempotencyKey;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 20000);
  let res: Response;
  try {
    res = await fetch(`${base}${path}`, { method: opts.method ?? 'GET', headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined, signal: ctrl.signal });
  } catch { throw new ApiError(0, 'NETWORK', 'Cannot reach server. Check connection / server URL.'); }
  finally { clearTimeout(timer); }
  if (res.status === 401 && !retried && opts.auth !== false) {
    if (await tryRefresh()) return api<T>(path, opts, true);
    throw new ApiError(401, 'UNAUTHORIZED', 'Session expired. Please log in again.');
  }
  const text = await res.text();
  let data: any = null; try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
  if (!res.ok) {
    const err = data?.error ?? {};
    throw new ApiError(res.status, err.code || 'ERROR', err.message || 'Request failed. Please try again.', err.details);
  }
  return data as T;
}
export async function uploadPhoto(photoId: string, uri: string): Promise<any> {
  const base = await getBase();
  const t = await tokens.getAccess();
  // Vault photos (FPA-QA-018) decrypt to a short-lived cache temp for
  // the multipart upload and are deleted right after; legacy cache
  // URIs upload as-is, and a purged legacy file throws
  // PhotoMissingError so the user is told to retake.
  const resolved = await resolvePhotoForUse(uri);
  try {
    const form = new FormData();
    form.append('file', { uri: resolved.uri, name: `photo_${photoId}.jpg`, type: 'image/jpeg' } as any);
    let res: Response;
    try { res = await fetch(`${base}/photos/${photoId}/upload`, { method: 'POST', headers: t ? { Authorization: `Bearer ${t}` } : {}, body: form }); }
    catch { throw new ApiError(0, 'NETWORK', 'Photo upload failed — no connection.'); }
    if (!res.ok) throw new ApiError(res.status, 'UPLOAD', 'Photo upload failed. Please retry.');
    return await res.json().catch(() => ({}));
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
  await wipeLocalData();
}
