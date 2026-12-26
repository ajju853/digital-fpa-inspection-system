import type { TokenResponse, User } from './types';

// Security (docs/SECURITY.md): tokens live ONLY in memory — never localStorage /
// sessionStorage — so an XSS payload cannot exfiltrate a persisted refresh token.
// Trade-off: a full page reload requires sign-in again (backend has no httpOnly
// refresh cookie yet; noted as a follow-up). No secrets in the frontend bundle.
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

export const tokenStore = {
  get access() { return accessToken; },
  get refresh() { return refreshToken; },
  get user() { return currentUser; },
  save(tokens: TokenResponse) {
    accessToken = tokens.access_token;
    refreshToken = tokens.refresh_token;
    currentUser = tokens.user;
  },
  saveUser(user: User) { currentUser = user; },
  clear() { accessToken = null; refreshToken = null; currentUser = null; },
};

let onSessionExpired: (() => void) | null = null;
export function setSessionExpiredHandler(fn: () => void) { onSessionExpired = fn; }

// Single-flight refresh with rotation: concurrent 401s share one call, and the
// rotated pair atomically replaces the old one in memory.
let refreshPromise: Promise<boolean> | null = null;
async function refreshTokens(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const rt = refreshToken;
      if (!rt) return false;
      try {
        const res = await fetch(`${BASE}/auth/refresh`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: rt }),
        });
        if (!res.ok) return false;
        tokenStore.save((await res.json()) as TokenResponse);
        return true;
      } catch { return false; } finally { refreshPromise = null; }
    })();
  }
  return refreshPromise;
}

async function parseError(res: Response): Promise<ApiError> {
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
  } catch { /* non-JSON error body */ }
  return new ApiError(res.status, code, message, details, requestId);
}

interface RequestOpts { method?: string; body?: unknown; formData?: FormData; retry?: boolean; }

async function rawRequest(path: string, opts: RequestOpts): Promise<Response> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let body: BodyInit | undefined;
  if (opts.formData) body = opts.formData;
  else if (opts.body !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(opts.body); }
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { method: opts.method ?? 'GET', headers, body, credentials: 'same-origin' });
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'Cannot reach the server. Check your connection and try again.');
  }
  if (res.status === 401 && opts.retry !== false && !path.startsWith('/auth/')) {
    if (await refreshTokens()) return rawRequest(path, { ...opts, retry: false });
    tokenStore.clear(); onSessionExpired?.();
  }
  return res;
}

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const res = await rawRequest(path, opts);
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Authenticated binary download (QR label PDF, report export, photo content).
 * Pass opts for POST-generated files (e.g. bulk QR-label PDF). */
export async function apiBlob(path: string, opts: RequestOpts = {}): Promise<{ blob: Blob; filename: string | null }> {
  const res = await rawRequest(path, opts);
  if (!res.ok) throw await parseError(res);
  const disp = res.headers.get('content-disposition') || '';
  const match = /filename="?([^";]+)"?/.exec(disp);
  return { blob: await res.blob(), filename: match ? match[1] : null };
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
 * from rawRequest's refresh-retry), refresh explicitly and retry
 * logout once with the rotated pair.
 */
export async function logoutSession(): Promise<void> {
  const refresh = tokenStore.refresh;
  try {
    if (refresh) {
      try {
        await api('/auth/logout', { method: 'POST', body: { refresh_token: refresh }, retry: false });
      } catch (err) {
        if (err instanceof ApiError && err.status === 401 && await refreshTokens()) {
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
