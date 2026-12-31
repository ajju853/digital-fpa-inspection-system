/** Image for server-hosted photos (SEC-FPA-027): attaches the Bearer
 * token only for the configured API origin and refuses remote images
 * from any other origin (see lib/authImage.ts). Loading, refused and
 * failed loads render a labelled placeholder in the same box — never
 * a blank/black rectangle the inspector cannot interpret. */
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, ImageProps, Text, View } from 'react-native';
import { getBase, refreshAccessToken } from '../lib/api';
import { tokens } from '../lib/storage';
import { AuthImageSource, imagePropsEqual, refreshedImageSource, serverImageSource } from '../lib/authImage';
import { Icon } from './icons';
import { C, FONT } from '../theme';
import { useApp } from '../lib/store';
import { makeTranslator } from '../i18n';
const EN_T = makeTranslator('en');

export function ImagePlaceholder({ style, label, loading }: {
  style?: ImageProps['style']; label: string; loading?: boolean;
}) {
  return (
    <View accessible accessibilityLabel={label}
      style={[style as any, {
        alignItems: 'center', justifyContent: 'center', gap: 6, padding: 8,
        backgroundColor: C.card2, overflow: 'hidden',
      }]}>
      {loading ? (
        <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={{ width: '72%', gap: 5 }}>
          <View style={{ height: 7, borderRadius: 4, backgroundColor: C.surfaceMuted }} />
          <View style={{ height: 7, width: '62%', borderRadius: 4, backgroundColor: C.surfaceMuted }} />
        </View>
      ) : <Icon name="image" size={22} color={C.muted} />}
      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', textAlign: 'center', lineHeight: 14 }}
        numberOfLines={2}>{label}</Text>
    </View>
  );
}

/** Single-flight credential lookup shared by concurrent mounts.
 * Evidence grids mount many AuthImages in one commit (pending renders
 * 3 thumbnails per card, detail a full photo grid); each used to hit
 * SecureStore (Keychain/Keystore IPC) separately and flash its own
 * placeholder. Concurrent mounts now share one in-flight lookup.
 * Deliberately NOT a cache: the promise is dropped as soon as it
 * settles, so no token is retained in module state across logout or
 * token refresh — the next mount always re-reads SecureStore. */
let credsInFlight: Promise<{ base: string; token: string | null }> | null = null;
function resolveCreds(): Promise<{ base: string; token: string | null }> {
  if (!credsInFlight) {
    credsInFlight = Promise.all([
      getBase(), tokens.getAccess().catch(() => null),
    ]).then(([base, token]) => ({ base, token }))
      .finally(() => { credsInFlight = null; });
  }
  return credsInFlight;
}

function AuthImageInner(
  { uri, ...props }: { uri: string } & Omit<ImageProps, 'source'>,
) {
  const t = useApp()?.t ?? EN_T;
  const [source, setSource] = useState<AuthImageSource | null>(null);
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [resolved, setResolved] = useState(false);
  // 401 recovery: photo URLs are unsigned, so the Bearer token is the
  // only auth. Access tokens live 15 min; a screen left open past
  // that mounted thumbnails with a dead token and every photo 401'd
  // (api() refresh-retries, <Image> never did). On the first load
  // error we run the shared single-flight refresh and retry ONCE
  // with the new token; a second error (or a refresh that produced
  // no new token) falls through to the labelled placeholder.
  const [attempt, setAttempt] = useState(0);
  const tokenRef = useRef<string | null>(null);
  const liveRef = useRef(true);
  useEffect(() => {
    let live = true;
    liveRef.current = true;
    setFailed(false); setLoaded(false); setSource(null); setResolved(false); setAttempt(0);
    tokenRef.current = null;
    resolveCreds()
      .then(({ base, token }) => {
        if (live) {
          tokenRef.current = token;
          setSource(serverImageSource(uri, base, token)); setResolved(true);
        }
      })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; liveRef.current = false; };
  }, [uri]);
  const handleError = () => {
    if (attempt >= 1) { setFailed(true); return; }
    setAttempt(1);
    refreshAccessToken()
      .then(async (refreshed) => {
        if (!liveRef.current) return;
        if (!refreshed) { setFailed(true); return; }
        const { base, token } = await resolveCreds();
        if (!liveRef.current) return;
        const next = refreshedImageSource(uri, base, tokenRef.current, token);
        if (!next) { setFailed(true); return; }
        tokenRef.current = token;
        setLoaded(false);
        setSource(next);
      })
      .catch(() => { if (liveRef.current) setFailed(true); });
  };
  if (failed || (resolved && !source)) {
    return <ImagePlaceholder style={props.style} label={t('img.photoUnavailable')} />;
  }
  if (!source) {
    return <ImagePlaceholder style={props.style} label={t('img.loadingPhoto')} loading />;
  }
  return (
    <View style={props.style as any}>
      {/* resizeMethod="resize": Android downsamples the decode to the
          laid-out box instead of decoding the full 1600px evidence
          photo into a 36dp thumbnail bitmap (memory + scroll jank).
          fadeDuration 0: the labelled placeholder already covers
          loading; Android's default 300ms fade per grid cell is pure
          compositing cost. Both defaults sit before {...props} so a
          caller can still override them. */}
      {/* key={attempt}: the 401 retry must remount the native image —
          same uri with only the Authorization header changed is not
          guaranteed to reload. */}
      <Image key={attempt} resizeMethod="resize" fadeDuration={0} {...props} source={source}
        style={[props.style as any, { width: '100%', height: '100%' }]}
        onLoad={() => setLoaded(true)}
        onError={handleError} />
      {!loaded ? (
        <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>
          <ImagePlaceholder style={{ flex: 1 }} label={t('img.loadingPhoto')} loading />
        </View>
      ) : null}
    </View>
  );
}

/** Memoised with a style-value comparator (see lib/authImage):
 * grid parents re-render on busy/tab state, cells must not. */
export const AuthImage = React.memo(AuthImageInner, imagePropsEqual);
