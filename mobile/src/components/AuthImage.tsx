/** Image for server-hosted photos (SEC-FPA-027): attaches the Bearer
 * token only for the configured API origin and refuses remote images
 * from any other origin (see lib/authImage.ts). Loading, refused and
 * failed loads render a labelled placeholder in the same box — never
 * a blank/black rectangle the inspector cannot interpret. */
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Image, ImageProps, Text, View } from 'react-native';
import { getBase } from '../lib/api';
import { tokens } from '../lib/storage';
import { AuthImageSource, serverImageSource } from '../lib/authImage';
import { Icon } from './icons';
import { C, FONT } from '../theme';

export function ImagePlaceholder({ style, label, loading }: {
  style?: ImageProps['style']; label: string; loading?: boolean;
}) {
  return (
    <View accessible accessibilityLabel={label}
      style={[style as any, {
        alignItems: 'center', justifyContent: 'center', gap: 6, padding: 8,
        backgroundColor: C.card2, overflow: 'hidden',
      }]}>
      {loading ? <ActivityIndicator color={C.muted} />
        : <Icon name="image" size={22} color={C.muted} />}
      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', textAlign: 'center', lineHeight: 14 }}
        numberOfLines={2}>{label}</Text>
    </View>
  );
}

export function AuthImage(
  { uri, ...props }: { uri: string } & Omit<ImageProps, 'source'>,
) {
  const [source, setSource] = useState<AuthImageSource | null>(null);
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [resolved, setResolved] = useState(false);
  useEffect(() => {
    let live = true;
    setFailed(false); setLoaded(false); setSource(null); setResolved(false);
    (async () => {
      const [base, token] = await Promise.all([
        getBase(), tokens.getAccess().catch(() => null),
      ]);
      if (live) { setSource(serverImageSource(uri, base, token)); setResolved(true); }
    })().catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [uri]);
  if (failed || (resolved && !source)) {
    return <ImagePlaceholder style={props.style} label="Photo unavailable" />;
  }
  if (!source) {
    return <ImagePlaceholder style={props.style} label="Loading photo…" loading />;
  }
  return (
    <View style={props.style as any}>
      <Image {...props} source={source}
        style={[props.style as any, { width: '100%', height: '100%' }]}
        onLoad={() => setLoaded(true)}
        onError={() => setFailed(true)} />
      {!loaded ? (
        <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>
          <ImagePlaceholder style={{ flex: 1 }} label="Loading photo…" loading />
        </View>
      ) : null}
    </View>
  );
}
