/** Screen 18 — Image preview with pinch-zoom (ScrollView zoom on iOS, tap toggle) */
import React, { useState } from 'react';
import { Image, Pressable, ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { EmptyState, GhostButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';

export default function ImagePreview() {
  const { uri, title } = useLocalSearchParams<{ uri?: string; title?: string }>();
  const router = useRouter(); const [zoomed, setZoomed] = useState(false);
  if (!uri) return <Screen><EmptyState icon="image" title="No image" actionTitle="Go back" onAction={() => router.back()} /></Screen>;
  return (
    <Screen>
      <Text style={{ color: C.text, fontWeight: '800', padding: S.md }} numberOfLines={1} ellipsizeMode="tail">{title || 'Photo'} · tap image to {zoomed ? 'fit' : 'zoom'}</Text>
      <ScrollView maximumZoomScale={4} minimumZoomScale={1} contentContainerStyle={{ flexGrow: 1, justifyContent: 'center' }}>
        <Pressable accessibilityRole="button" accessibilityLabel={zoomed ? 'Fit image to screen' : 'Zoom image'} accessibilityState={{ selected: zoomed }} onPress={() => setZoomed(!zoomed)}>
          <Image source={{ uri }} resizeMode={zoomed ? 'cover' : 'contain'} style={{ width: '100%', height: zoomed ? 720 : 480, backgroundColor: '#07182E' }} />
        </Pressable>
      </ScrollView>
      <View style={{ padding: S.md }}><GhostButton title="Back" icon="arrowLeft" onPress={() => router.back()} /></View>
    </Screen>
  );
}
