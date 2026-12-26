/**
 * API client — HLD/LLD contract: base http://localhost:8000/api/v1 (configurable,
 * no hardcoded secrets/keys), Bearer auth, refresh-on-401 (single-flight),
 * Idempotency-Key on create/submit, errors {error:{code,message,details}}.
 * TLS: production server URL must be HTTPS (enforced in validateServerUrl);
 * relies on OS trust store — see README security notes (pinning = future ADR).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { KEYS, tokens } from './storage';
import { validateServerUrl } from './validate';

export const DEFAULT_BASE = process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8000/api/v1';
let baseCache: string | null = null;
export async function getBase(): Promise<string> {
  if (baseCache) return baseCache;
  const saved = await AsyncStorage.getItem(KEYS.serverUrl).catch(() => null);
  baseCache = saved && validateServerUrl(saved).ok ? saved : DEFAULT_BASE;
  return baseCache as string;
}
export async function setBase(url: string) { baseCache = url; await AsyncStorage.setItem(KEYS.serverUrl, url); }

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
  const form = new FormData();
  form.append('file', { uri, name: `photo_${photoId}.jpg`, type: 'image/jpeg' } as any);
  let res: Response;
  try { res = await fetch(`${base}/photos/${photoId}/upload`, { method: 'POST', headers: t ? { Authorization: `Bearer ${t}` } : {}, body: form }); }
  catch { throw new ApiError(0, 'NETWORK', 'Photo upload failed — no connection.'); }
  if (!res.ok) throw new ApiError(res.status, 'UPLOAD', 'Photo upload failed. Please retry.');
  return res.json().catch(() => ({}));
}
export const isNetworkError = (e: any) => e instanceof ApiError && e.status === 0;
