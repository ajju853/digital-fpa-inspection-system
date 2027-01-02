/** Screen 13 — Barcode verification → PUT /inspections/{id}/barcodes */
import React, { useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { BARCODE_STEPS } from '../src/lib/barcodes';
import { buildBarcodesPayload } from '../src/lib/offlineSync';
import { EmptyState, ManualBadge, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { enumLabel, type Translator } from '../src/i18n';

/** Localized barcode title by canonical barcode type. */
const barcodeTitle = (t: Translator, type: string): string =>
  t(type === 'EXTERNAL' ? 'flow.barcodeType.EXTERNAL'
    : type === 'BIN_CARD' ? 'flow.barcodeType.BIN_CARD' : 'flow.barcodeType.INTERNAL');

export default function BarcodeVerify() {
  const { draft, setDraft, t } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const allDone = BARCODE_STEPS.every((s) => draft.barcodes.some((b) => b.barcode_type === s.type));
  const proceed = async () => {
    if (!draft.serverId) {
      // Offline-created draft: barcodes stay local and are pushed by sync
      // after the server inspection is created. Never approved offline.
      showAlert(t('barcodeVerify.offlineSavedTitle'),
        t('barcodeVerify.offlineSavedBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/barcode-photos') }]);
      return;
    }
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}/barcodes`, { method: 'PUT', body: { barcodes: buildBarcodesPayload(draft), expected_version: draft.version } });
      const merged = draft.barcodes.map((b) => ({ ...b, validation_status: (d.barcodes ?? []).find((x: any) => x.barcode_type === b.barcode_type)?.validation_status }));
      setDraft({ ...draft, barcodes: merged, version: d.version ?? draft.version, updatedAt: Date.now() });
      const bad = merged.filter((b) => b.validation_status && /INVALID|MISMATCH|DUPLICATE/i.test(b.validation_status));
      if (bad.length) showAlert(t('barcodeVerify.validationTitle'),
        t('barcodeVerify.validationBody', { details: bad.map((b) => `${barcodeTitle(t, b.barcode_type)}: ${enumLabel(t, 'flow.barcodeValidation', b.validation_status ?? '')}`).join('\n') }),
        [{ text: t('barcode.rescan'), style: 'cancel' }, { text: t('barcodeVerify.continueAnyway'), onPress: () => router.push('/barcode-photos') }]);
      else router.push('/barcode-photos');
    } catch (e: any) {
      if (isNetworkError(e)) showAlert(t('barcodeVerify.offlineLocalTitle'), t('barcodeVerify.offlineLocalBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/barcode-photos') }]);
      else showAlert(t('barcodeVerify.saveFailed'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      {/* No in-page heading: the nav header already says
          "Barcode verification". White codes card (design p.08): real
          captured values, MANUAL amber pill, server Valid pill when the
          backend has validated — never a faked "Valid". */}
      <View style={{ backgroundColor: C.nested, borderRadius: R.hero, padding: S.md, marginBottom: S.md }}>
        {BARCODE_STEPS.map((s, i) => {
          const b = draft.barcodes.find((x) => x.barcode_type === s.type);
          const valid = !!b?.validation_status && /VALID/i.test(b.validation_status) && !/INVALID/i.test(b.validation_status);
          return (
            <View key={s.type} style={{ paddingVertical: i === 0 ? 2 : S.sm, borderTopWidth: i === 0 ? 0 : 1, borderTopColor: 'rgba(18,20,18,0.10)' }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
                <View style={{ flex: 1, minWidth: 150 }}>
                  <Text style={{ color: C.onNested, opacity: 0.62, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1 }}>{barcodeTitle(t, s.type).toUpperCase()}</Text>
                  <Text style={{ color: C.onNested, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', marginTop: 2, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{b ? b.value : t('barcodeVerify.notScanned')}</Text>
                  {b?.manual_reason ? <Text style={{ color: C.onNested, opacity: 0.72, fontSize: 12, marginTop: 3, lineHeight: 17 }} numberOfLines={2} ellipsizeMode="tail">{t('barcodeVerify.reason', { reason: b.manual_reason })}</Text> : null}
                </View>
                {b?.scan_source === 'MANUAL' ? <ManualBadge />
                  : valid ? <View style={{ backgroundColor: C.okBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.okDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('barcodeVerify.valid')}</Text>
                    </View>
                  : b ? <View style={{ backgroundColor: C.okBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.okDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('barcodeVerify.captured')}</Text>
                    </View>
                  : <View style={{ backgroundColor: C.ngBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.ngDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('barcodeVerify.missing')}</Text>
                    </View>}
                {/* Visible Edit label + pencil icon (never icon-only). */}
                <Pressable accessibilityRole="button"
                  accessibilityLabel={b ? t('barcodeVerify.editA11y', { title: barcodeTitle(t, s.type) }) : t('barcodeVerify.scanA11y', { title: barcodeTitle(t, s.type) })}
                  onPress={() => router.push({ pathname: '/barcode/[step]', params: { step: String(i + 1) } })}
                  style={({ pressed }) => ({
                    minHeight: 48, borderRadius: 24, borderWidth: 1, paddingHorizontal: 14,
                    borderColor: 'rgba(18,20,18,0.22)', flexShrink: 0,
                    backgroundColor: pressed ? 'rgba(18,20,18,0.06)' : C.nested,
                    flexDirection: 'row', gap: 6,
                    alignItems: 'center', justifyContent: 'center',
                  })}>
                  <Icon name="pencil" size={17} color={C.onNested} />
                  <Text style={{ color: C.onNested, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13.5 }}>{t('barcodeVerify.edit')}</Text>
                </Pressable>
              </View>
              {b?.validation_status && !valid ? <View style={{ marginTop: 6 }}><StatusPill status={b.validation_status} /></View> : null}
            </View>);
        })}
      </View>
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: S.md, marginBottom: S.md, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}>
        <Icon name="barcode" size={19} color={C.neutralIcon} />
        <Text style={{ color: C.muted, flex: 1, lineHeight: 19 }}>{t('barcodeVerify.infoNote')}</Text>
      </View>
      <PrimaryButton title={t('barcodeVerify.continuePhotos')} icon="arrowRight" onPress={proceed} loading={busy} disabled={!allDone} />
      {!allDone ? <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', textAlign: 'center', marginTop: 8, lineHeight: 19 }}>{t('barcodeVerify.scanAllNote')}</Text> : null}
    </ScrollView></Screen>
  );
}
