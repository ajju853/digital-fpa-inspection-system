/** Screen 13 — Barcode verification → PUT /inspections/{id}/barcodes */
import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { BARCODE_STEPS } from '../src/lib/barcodes';
import { buildBarcodesPayload } from '../src/lib/offlineSync';
import { EmptyState, ManualBadge, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function BarcodeVerify() {
  const { draft, setDraft } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const allDone = BARCODE_STEPS.every((s) => draft.barcodes.some((b) => b.barcode_type === s.type));
  const proceed = async () => {
    if (!draft.serverId) {
      // Offline-created draft: barcodes stay local and are pushed by sync
      // after the server inspection is created. Never approved offline.
      showAlert('Offline — barcodes saved locally',
        'This inspection is not on the server yet. Barcodes will be sent when you sync; it is not approved offline.',
        [{ text: 'Continue', onPress: () => router.push('/barcode-photos') }]);
      return;
    }
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}/barcodes`, { method: 'PUT', body: { barcodes: buildBarcodesPayload(draft), expected_version: draft.version } });
      const merged = draft.barcodes.map((b) => ({ ...b, validation_status: (d.barcodes ?? []).find((x: any) => x.barcode_type === b.barcode_type)?.validation_status }));
      setDraft({ ...draft, barcodes: merged, version: d.version ?? draft.version, updatedAt: Date.now() });
      const bad = merged.filter((b) => b.validation_status && /INVALID|MISMATCH|DUPLICATE/i.test(b.validation_status));
      if (bad.length) showAlert('Barcode validation', `${bad.map((b) => `${b.barcode_type}: ${b.validation_status}`).join('\n')}\nYou can re-scan or continue — server decides final status.`,
        [{ text: 'Re-scan', style: 'cancel' }, { text: 'Continue anyway', onPress: () => router.push('/barcode-photos') }]);
      else router.push('/barcode-photos');
    } catch (e: any) {
      if (isNetworkError(e)) showAlert('Offline — saved locally', 'Barcodes saved in draft. They will be sent when you sync; inspection is not approved offline.',
        [{ text: 'Continue', onPress: () => router.push('/barcode-photos') }]);
      else showAlert('Barcode save failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><View style={{ padding: S.md }}>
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
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.onNested, opacity: 0.62, fontSize: 11, fontWeight: '800', letterSpacing: 1.1 }}>{s.title.toUpperCase()}</Text>
                  <Text style={{ color: C.onNested, fontSize: 19, fontWeight: '800', marginTop: 2, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{b ? b.value : 'Not scanned yet'}</Text>
                  {b?.manual_reason ? <Text style={{ color: C.onNested, opacity: 0.72, fontSize: 12, marginTop: 3, lineHeight: 17 }} numberOfLines={2} ellipsizeMode="tail">Reason: {b.manual_reason}</Text> : null}
                </View>
                {b?.scan_source === 'MANUAL' ? <ManualBadge />
                  : valid ? <View style={{ backgroundColor: C.okBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.okDark, fontSize: 11, fontWeight: '800' }}>Valid</Text>
                    </View>
                  : b ? <View style={{ backgroundColor: C.okBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.okDark, fontSize: 11, fontWeight: '800' }}>Captured</Text>
                    </View>
                  : <View style={{ backgroundColor: C.ngBg, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.ngDark, fontSize: 11, fontWeight: '800' }}>Missing</Text>
                    </View>}
                {/* Icon-only re-scan (label lives in accessibilityLabel). */}
                <Pressable accessibilityRole="button"
                  accessibilityLabel={b ? `Re-scan ${s.title}` : `Scan ${s.title}`}
                  onPress={() => router.push({ pathname: '/barcode/[step]', params: { step: String(i + 1) } })}
                  style={({ pressed }) => ({
                    width: 48, height: 48, borderRadius: 24, borderWidth: 1,
                    borderColor: 'rgba(18,20,18,0.22)', flexShrink: 0,
                    backgroundColor: pressed ? 'rgba(18,20,18,0.06)' : C.nested,
                    alignItems: 'center', justifyContent: 'center',
                  })}>
                  <Icon name={b ? 'sync' : 'barcode'} size={21} color={C.onNested} strokeWidth={2} />
                </Pressable>
              </View>
              {b?.validation_status && !valid ? <View style={{ marginTop: 6 }}><StatusPill status={b.validation_status} /></View> : null}
            </View>);
        })}
      </View>
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: S.md, marginBottom: S.md, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}>
        <Icon name="shieldCheck" size={19} color={C.primary} />
        <Text style={{ color: C.muted, flex: 1, lineHeight: 19 }}>All 3 labels must be captured, then photographed, before the checklist. The server validates duplicates and format on submit.</Text>
      </View>
      <PrimaryButton title="Continue to barcode photos" icon="arrowRight" onPress={proceed} loading={busy} disabled={!allDone} />
    </View></Screen>
  );
}
