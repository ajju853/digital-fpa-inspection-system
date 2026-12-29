/** Screen 18 — Image preview with pinch-zoom (ScrollView zoom on iOS, tap toggle) */
import React, { useState } from 'react';
import { Pressable, ScrollView, Text, useWindowDimensions, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { EmptyState, GhostButton, Screen } from '../src/components/ui';
import { C, FONT, R, S } from '../src/theme';
import { VaultImage } from '../src/components/VaultImage';
import { isAllowedPreviewUri, safeParamText } from '../src/lib/deeplink';
import { goBackOrHome } from '../src/lib/navigation';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';

export default function ImagePreview() {
  const params = useLocalSearchParams<{ uri?: string; title?: string }>();
  // SEC-FPA-030: deep-link params are untrusted — only vault/cache/API
  // images may be previewed, never an arbitrary file or third-party URL.
  const uri = isAllowedPreviewUri(params.uri) ? params.uri : undefined;
  const title = safeParamText(params.title, 80);
  const router = useRouter(); const { t } = useApp(); const [zoomed, setZoomed] = useState(false);
  const { width, height } = useWindowDimensions(); const insets = useSafeAreaInsets();
  if (!uri) return <Screen><EmptyState icon="image" title={t('imagePreview.noImage')} actionTitle={t('flow.goBack')} onAction={() => goBackOrHome(router)} /></Screen>;
  return (
    <Screen>
      {/* Dark evidence viewer — metadata strip below, no invented data:
          only the real title/zoom state this screen actually knows. */}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, padding: S.md, paddingBottom: S.sm }}>
        <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16, flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{title || t('imagePreview.photo')}</Text>
        <View style={{ borderWidth: 1.5, borderColor: C.hairline, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{zoomed ? t('imagePreview.zoomed') : t('imagePreview.tapToZoom')}</Text>
        </View>
      </View>
      <ScrollView maximumZoomScale={4} minimumZoomScale={1} contentContainerStyle={{ flexGrow: 1, justifyContent: 'center', paddingHorizontal: S.md }}>
        <Pressable accessibilityRole="button" accessibilityLabel={zoomed ? t('imagePreview.fitA11y') : t('imagePreview.zoomA11y')} accessibilityState={{ selected: zoomed }} onPress={() => setZoomed(!zoomed)}
          style={{ borderRadius: R.hero, overflow: 'hidden', borderWidth: 1, borderColor: C.border, backgroundColor: C.obsidian }}>
          <VaultImage uri={uri} resizeMode={zoomed ? 'cover' : 'contain'} style={{ width: width - S.md * 2, height: zoomed ? height * 0.85 : Math.min(height * 0.58, width * 1.25), backgroundColor: C.obsidian }} />
          <View pointerEvents="none" style={{ position: 'absolute', bottom: 12, alignSelf: 'center', backgroundColor: 'rgba(18,20,18,0.78)', borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 5, maxWidth: '92%' }}>
            <Text style={{ color: C.white, fontSize: 11.5, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">
              {t('imagePreview.overlayHint', { title: (title || t('imagePreview.evidenceUpper')).toUpperCase(), action: zoomed ? t('imagePreview.fitLower') : t('imagePreview.zoomLower') })}
            </Text>
          </View>
        </Pressable>
      </ScrollView>
      <View style={{ marginHorizontal: S.md, marginTop: S.sm, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: S.md, gap: 8 }}>
        <View style={{ flexDirection: 'row', gap: S.sm }}>
          <Text style={{ color: C.muted, flex: 1 }}>{t('imagePreview.evidence')}</Text>
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flexShrink: 1, textAlign: 'right' }} numberOfLines={1} ellipsizeMode="tail">{title || t('imagePreview.photo')}</Text>
        </View>
        <View style={{ flexDirection: 'row', gap: S.sm }}>
          <Text style={{ color: C.muted, flex: 1 }}>{t('imagePreview.view')}</Text>
          <View style={{ backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 3, flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{zoomed ? t('imagePreview.zoomed') : t('imagePreview.fitUpper')}</Text>
          </View>
        </View>
      </View>
      <View style={{ padding: S.md, paddingBottom: Math.max(insets.bottom, S.md) }}><GhostButton title={t('common.back')} icon="arrowLeft" onPress={() => goBackOrHome(router)} /></View>
    </Screen>
  );
}
