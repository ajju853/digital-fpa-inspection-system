/** Barcode label photos — all 3 (INTERNAL/EXTERNAL/BIN_CARD) required before
 * checklist/submit; backend submit gate needs them uploaded (READY). */
import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { VaultImage } from '../src/components/VaultImage';
import type { Translator } from '../src/i18n';

/** Localized barcode title by canonical barcode type. */
const barcodeTitle = (t: Translator, type: string): string =>
  t(type === 'EXTERNAL' ? 'flow.barcodeType.EXTERNAL'
    : type === 'BIN_CARD' ? 'flow.barcodeType.BIN_CARD' : 'flow.barcodeType.INTERNAL');
const barcodeTitleLower = (t: Translator, type: string): string =>
  t(type === 'EXTERNAL' ? 'flow.barcodeTypeLower.EXTERNAL'
    : type === 'BIN_CARD' ? 'flow.barcodeTypeLower.BIN_CARD' : 'flow.barcodeTypeLower.INTERNAL');

export default function BarcodePhotos() {
  const { draft, t } = useApp(); const router = useRouter();
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const steps = barcodePhotoStatus(draft.photoUris);
  const present = steps.filter((s) => s.present).length;
  const missing = steps.filter((s) => !s.present);
  const pendingUpload = steps.filter((s) => s.present && !s.uploaded);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 32 }}>
      {/* No in-page heading: the nav header already says "Barcode photos". */}
      {/* Mandatory-evidence hero — acid-lime, black text, count orb. */}
      <View style={{ backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={{ color: C.onPrimary, opacity: 0.68, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 1.2 }}>{t('barcodePhotos.mandatory')}</Text>
          <Text style={{ color: C.onPrimary, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3, marginTop: 2, lineHeight: 25 }}>{t('barcodePhotos.captureAll')}</Text>
          <Text style={{ color: C.onPrimary, opacity: 0.75, marginTop: 3, lineHeight: 19, fontFamily: FONT.semibold, fontWeight: '600' }}>
            {t('barcodePhotos.heroBody', { present })}
          </Text>
        </View>
        <View accessible accessibilityLabel={t('barcodePhotos.capturedA11y', { present })} style={{ width: 52, height: 52, borderRadius: 26, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Text style={{ color: C.primary, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, fontVariant: ['tabular-nums'] }}>{present}/3</Text>
        </View>
      </View>
      {steps.map((s) => (
        <Card key={s.photoType} style={{ marginBottom: S.sm, backgroundColor: C.card, borderWidth: s.present ? 1 : 1.5, borderStyle: s.present ? 'solid' : 'dashed', borderColor: s.uploaded ? C.ok : C.amber }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            {s.uri
              ? <VaultImage uri={s.uri} style={{ width: 56, height: 56, borderRadius: 12, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
              : <IconTile name="camera" size={56} iconSize={27} bg={C.surfaceMuted} color={C.neutralIcon} />}
            <View style={{ flex: 1 }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15 }} numberOfLines={2}>{t('barcodePhotos.photoTitle', { title: barcodeTitle(t, s.barcodeType) })}</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 3 }}>
                <Icon name={s.uploaded ? 'checkCircle' : s.present ? 'clock' : 'alertTriangle'} size={15}
                  color={s.uploaded ? C.okDark : C.amberDark} />
                <Text style={{ color: s.uploaded ? C.okDark : C.amberDark, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13, flex: 1, lineHeight: 18 }}>
                  {s.uploaded ? t('barcodePhotos.doneUploaded') : s.present ? t('barcodePhotos.capturedPending') : t('barcodePhotos.requiredProceed')}
                </Text>
              </View>
            </View>
            {/* Required = bright amber fill + black text (AA); black on
                the dark amberBg tint was ~1.2:1 and unreadable. */}
            <View style={{ backgroundColor: s.uploaded ? C.okBg : s.present ? C.amberBg : C.amber, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 6, flexShrink: 0, alignSelf: 'center' }}>
              <Text maxFontSizeMultiplier={1.3} style={{ color: s.uploaded ? C.okDark : s.present ? C.amberDark : C.onPrimary, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700' }}>
                {s.uploaded ? t('common.done') : s.present ? t('status.PENDING') : t('barcodePhotos.required')}
              </Text>
            </View>
          </View>
          <View style={{ marginTop: S.sm }}>
            <GhostButton title={s.present ? t('barcodePhotos.retakePhoto', { title: barcodeTitleLower(t, s.barcodeType) }) : t('barcodePhotos.capturePhoto', { title: barcodeTitleLower(t, s.barcodeType) })} icon="camera"
              onPress={() => router.push({ pathname: '/camera', params: { photoType: s.photoType, returnTo: '/barcode-photos' } })} />
          </View>
        </Card>
      ))}
      {pendingUpload.length ? (
        <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 19, marginBottom: S.sm }}>
          {t('barcodePhotos.pendingUploadNote', { titles: pendingUpload.map((x) => barcodeTitle(t, x.barcodeType)).join(', ') })}
        </Text>
      ) : null}
    </ScrollView>
    {/* Sticky footer: Continue + blocked reason always visible, never
        clipped at the scroll end; disabled state is AA neutral. */}
    <StickyFooter>
      {missing.length ? (
        <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', textAlign: 'center', marginBottom: 8, lineHeight: 19 }}>
          {t(missing.length > 1 ? 'barcodePhotos.missingMany' : 'barcodePhotos.missingOne', { titles: missing.map((x) => barcodeTitleLower(t, x.barcodeType)).join(', ') })}
        </Text>
      ) : null}
      <PrimaryButton title={t('barcodePhotos.continueChecklist')} icon="arrowRight" disabled={missing.length > 0}
        onPress={() => router.push('/checklist')} />
    </StickyFooter>
    </Screen>
  );
}
