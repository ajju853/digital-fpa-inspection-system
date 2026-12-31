/**
 * AuthImage 401 refresh-retry (2026-12-31 live log): unsigned photo
 * URLs + a 15-min access token that expired while the screen sat open
 * made every thumbnail GET /photos/:id/content return 401, because
 * <Image> loads bypass api()'s refresh-on-401. AuthImage must run the
 * shared single-flight refresh on the first load error and retry once
 * with the new token — never loop, never retry with the same token.
 */
import * as fs from 'fs';
import * as path from 'path';
import { refreshedImageSource } from '../src/lib/authImage';

const read = (p: string) =>
  fs.readFileSync(path.join(__dirname, '..', p), 'utf8').replace(/\r\n?/g, '\n');

const BASE = 'http://192.168.1.35:8000/api/v1';
const URI = `${BASE}/photos/1b162ae9-b49b-4ff4-9192-9f403b9e8448/content`;

describe('refreshedImageSource — retry only with a genuinely new token', () => {
  it('new token after refresh -> source carries the new Bearer token', () => {
    expect(refreshedImageSource(URI, BASE, 'expired-token', 'fresh-token'))
      .toEqual({ uri: URI, headers: { Authorization: 'Bearer fresh-token' } });
  });

  it('previously missing token -> retry source once refresh provides one', () => {
    expect(refreshedImageSource(URI, BASE, null, 'fresh-token'))
      .toEqual({ uri: URI, headers: { Authorization: 'Bearer fresh-token' } });
  });

  it('same token (refresh produced nothing new) -> no retry, no 401 loop', () => {
    expect(refreshedImageSource(URI, BASE, 'same-token', 'same-token')).toBeNull();
  });

  it('refresh failed / no token -> no retry', () => {
    expect(refreshedImageSource(URI, BASE, 'expired-token', null)).toBeNull();
    expect(refreshedImageSource(URI, BASE, null, undefined)).toBeNull();
  });

  it('foreign origin still refused even with a fresh token (SEC-FPA-027)', () => {
    expect(refreshedImageSource('https://evil.example/x.jpg', BASE, 'old', 'fresh'))
      .toBeNull();
  });
});

describe('AuthImage wiring — refresh once on error, then placeholder', () => {
  const src = read('src/components/AuthImage.tsx');
  const api = read('src/lib/api.ts');

  it('api.ts exports the shared single-flight refresh for image loads', () => {
    expect(api).toContain('export function refreshAccessToken()');
    expect(api).toContain('return tryRefresh();');
  });

  it('AuthImage refreshes on load error and retries with the new source', () => {
    expect(src).toContain('refreshAccessToken()');
    expect(src).toContain('refreshedImageSource(uri, base, tokenRef.current, token)');
    expect(src).toContain('onError={handleError}');
  });

  it('retry is capped at one attempt; second error shows the placeholder', () => {
    expect(src).toContain('if (attempt >= 1) { setFailed(true); return; }');
    expect(src).toContain('setAttempt(1);');
    // uri change resets the attempt budget for the new photo
    expect(src).toContain('setAttempt(0)');
  });

  it('retry remounts the native image so the new header actually reloads', () => {
    expect(src).toContain('<Image key={attempt}');
  });

  it('failed refresh falls through to the labelled placeholder, not a loop', () => {
    expect(src).toContain('if (!refreshed) { setFailed(true); return; }');
    expect(src).toContain("label={t('img.photoUnavailable')}");
  });
});
