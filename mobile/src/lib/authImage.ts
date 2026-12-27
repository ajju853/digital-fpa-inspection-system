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
