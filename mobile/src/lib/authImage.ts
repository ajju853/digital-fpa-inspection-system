/**
 * Authenticated server images (SEC-FPA-027).
 *
 * Inspection/grade reference photos live behind the same Bearer auth as
 * the API. Detail/grades/preview previously rendered them with a bare
 * <Image source={{uri}}/> — no Authorization header — so they either
 * failed against an auth-enforcing backend or, worse, pressured the
 * backend into serving evidence photos unauthenticated.
 *
 * Rules:
 * - The access token is attached ONLY when the image URL's origin is
 *   exactly the configured API base origin. A server-supplied absolute
 *   URL pointing anywhere else never receives the token.
 * - Remote images on any other origin are refused outright (null) —
 *   evidence screens have no legitimate third-party image source, and
 *   loading one would leak device IP/presence to that host.
 * - Relative paths join onto the API base exactly as before.
 */
export interface AuthImageSource {
  uri: string;
  headers?: Record<string, string>;
}

const originOf = (url: string): string | null => {
  try { return new URL(url).origin; } catch { return null; }
};

export function serverImageSource(
  rawUrl: string | null | undefined,
  base: string,
  token: string | null | undefined,
): AuthImageSource | null {
  if (!rawUrl) return null;
  const uri = /^https?:\/\//i.test(rawUrl) ? rawUrl : `${base}${rawUrl}`;
  const baseOrigin = originOf(base);
  if (!baseOrigin || originOf(uri) !== baseOrigin) return null;
  return token
    ? { uri, headers: { Authorization: `Bearer ${token}` } }
    : { uri };
}

export const isRemoteImageUri = (uri: string | null | undefined): boolean =>
  !!uri && /^https?:\/\//i.test(uri);

/** Source for the single AuthImage retry after a load error (401 from
 * an access token that expired while the screen sat open). Returns a
 * source ONLY when the refresh actually produced a different token —
 * retrying with the same/absent token would just 401 again and loop
 * the placeholder. Origin rules stay serverImageSource's. */
export function refreshedImageSource(
  rawUrl: string,
  base: string,
  prevToken: string | null | undefined,
  nextToken: string | null | undefined,
): AuthImageSource | null {
  if (!nextToken || nextToken === prevToken) return null;
  return serverImageSource(rawUrl, base, nextToken);
}

/** React.memo comparator for AuthImage/VaultImage. Every call site
 * passes an inline style object, so default memo (Object.is per
 * prop) would never bail out and photo grids re-rendered every
 * cell on any parent state change. Compare style by shallow value
 * (theme colour changes still re-render: the colour string in the
 * style differs) and every other prop by identity — a changed
 * callback/label/uri always re-renders. Non-flat styles (arrays,
 * registered styles) fall back to identity. */
export function imagePropsEqual(
  prev: Record<string, unknown>, next: Record<string, unknown>,
): boolean {
  const keys = new Set([...Object.keys(prev), ...Object.keys(next)]);
  for (const key of keys) {
    const a = prev[key]; const b = next[key];
    if (Object.is(a, b)) continue;
    if (key !== 'style' || !isFlatStyle(a) || !isFlatStyle(b)) return false;
    const aKeys = Object.keys(a); const bKeys = Object.keys(b);
    if (aKeys.length !== bKeys.length) return false;
    if (!aKeys.every((k) => Object.is(a[k], b[k]))) return false;
  }
  return true;
}

const isFlatStyle = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
