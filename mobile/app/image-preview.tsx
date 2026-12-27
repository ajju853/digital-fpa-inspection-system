/** Screen 18 — Image preview with pinch-zoom (ScrollView zoom on iOS, tap toggle) */
import React, { useState } from 'react';
import { Pressable, ScrollView, Text, useWindowDimensions, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { EmptyState, GhostButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { VaultImage } from '../src/components/VaultImage';
import { isAllowedPreviewUri, safeParamText } from '../src/lib/deeplink';

export default function ImagePreview() {
  const params = useLocalSearchParams<{ uri?: string; title?: string }>();
  // SEC-FPA-030: deep-link params are untrusted — only vault/cache/API
  // images may be previewed, never an arbitrary file or third-party URL.
  const uri = isAllowedPreviewUri(params.uri) ? params.uri : undefined;
  const title = safeParamText(params.title, 80);
  const router = useRouter(); const [zoomed, setZoomed] = useState(false);
  const { width, height } = useWindowDimensions();
  if (!uri) return <Screen><EmptyState icon="image" title="No image" actionTitle="Go back" onAction={() => router.back()} /></Screen>;
  return (
    <Screen>
      <Text style={{ color: C.text, fontWeight: '800', padding: S.md }} numberOfLines={1} ellipsizeMode="tail">{title || 'Photo'} · tap image to {zoomed ? 'fit' : 'zoom'}</Text>
      <ScrollView maximumZoomScale={4} minimumZoomScale={1} contentContainerStyle={{ flexGrow: 1, justifyContent: 'center' }}>
        <Pressable accessibilityRole="button" accessibilityLabel={zoomed ? 'Fit image to screen' : 'Zoom image'} accessibilityState={{ selected: zoomed }} onPress={() => setZoomed(!zoomed)}>
          <VaultImage uri={uri} resizeMode={zoomed ? 'cover' : 'contain'} style={{ width, height: zoomed ? height * 0.85 : Math.min(height * 0.62, width * 1.25), backgroundColor: '#07182E' }} />
        </Pressable>
      </ScrollView>
      <View style={{ padding: S.md }}><GhostButton title="Back" icon="arrowLeft" onPress={() => router.back()} /></View>
    </Screen>
  );
}
