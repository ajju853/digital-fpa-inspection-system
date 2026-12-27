/** Screen 13 — Barcode verification → PUT /inspections/{id}/barcodes */
import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { BARCODE_STEPS } from '../src/lib/barcodes';
import { buildBarcodesPayload } from '../src/lib/offlineSync';
import { Card, EmptyState, IconTile, ManualBadge, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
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
          "Barcode verification". */}
      <Text style={{ color: C.muted, marginTop: 2, marginBottom: 6, lineHeight: 19 }}>All 3 labels must be captured, then photographed, before the checklist.</Text>
      {BARCODE_STEPS.map((s, i) => {
        const b = draft.barcodes.find((x) => x.barcode_type === s.type);
        return (
          <Card key={s.type} style={{ marginBottom: S.sm, borderColor: b ? '#A6F4C5' : '#FECDCA' }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <IconTile name={b ? 'checkCircle' : 'barcode'} size={46} iconSize={23} bg={b ? C.okBg : C.ngBg} color={b ? C.ok : C.ng} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.text, fontWeight: '800', fontSize: 15 }}>{s.title}</Text>
                <Text style={{ color: C.muted, marginTop: 2, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{b ? b.value : 'Not scanned yet'}</Text>
                {b?.scan_source === 'MANUAL' ? <View style={{ marginTop: 5 }}><ManualBadge /></View> : null}
                {b?.manual_reason ? <Text style={{ color: C.muted, fontSize: 12, marginTop: 4 }} numberOfLines={2} ellipsizeMode="tail">Reason: {b.manual_reason}</Text> : null}
              </View>
              {/* Icon-only re-scan (label lives in accessibilityLabel). */}
              <Pressable accessibilityRole="button"
                accessibilityLabel={b ? `Re-scan ${s.title}` : `Scan ${s.title}`}
                onPress={() => router.push({ pathname: '/barcode/[step]', params: { step: String(i + 1) } })}
                style={({ pressed }) => ({
                  width: 46, height: 46, borderRadius: 14, borderWidth: 1, borderColor: C.border,
                  backgroundColor: pressed ? C.surfaceMuted : C.card,
                  alignItems: 'center', justifyContent: 'center',
                })}>
                <Icon name={b ? 'sync' : 'barcode'} size={21} color={C.primary} strokeWidth={2} />
              </Pressable>
            </View>
            {b?.validation_status ? <View style={{ marginTop: 6 }}><StatusPill status={b.validation_status} /></View> : null}
          </Card>);
      })}
      <PrimaryButton title="Continue to barcode photos" icon="arrowRight" onPress={proceed} loading={busy} disabled={!allDone} />
    </View></Screen>
  );
}
