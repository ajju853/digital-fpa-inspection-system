/** Screen 13 — Barcode verification → PUT /inspections/{id}/barcodes */
import React, { useState } from 'react';
import { Alert, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { BARCODE_STEPS } from '../src/lib/barcodes';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function BarcodeVerify() {
  const { draft, setDraft } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState glyph="📋" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const allDone = BARCODE_STEPS.every((s) => draft.barcodes.some((b) => b.barcode_type === s.type));
  const proceed = async () => {
    if (!draft.serverId) { Alert.alert('Not created on server', 'Go back to Part information while online to create the inspection first.'); return; }
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}/barcodes`, { method: 'PUT', body: { barcodes: draft.barcodes, expected_version: draft.version } });
      const merged = draft.barcodes.map((b) => ({ ...b, validation_status: (d.barcodes ?? []).find((x: any) => x.barcode_type === b.barcode_type)?.validation_status }));
      setDraft({ ...draft, barcodes: merged, version: d.version ?? draft.version, updatedAt: Date.now() });
      const bad = merged.filter((b) => b.validation_status && /INVALID|MISMATCH|DUPLICATE/i.test(b.validation_status));
      if (bad.length) Alert.alert('Barcode validation', `${bad.map((b) => `${b.barcode_type}: ${b.validation_status}`).join('\n')}\nYou can re-scan or continue — server decides final status.`);
      router.push('/checklist');
    } catch (e: any) {
      if (isNetworkError(e)) { Alert.alert('Offline — saved locally', 'Barcodes saved in draft. They will be sent when you sync; inspection is not approved offline.'); router.push('/checklist'); }
      else Alert.alert('Barcode save failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><View style={{ padding: S.md }}>
      <Text style={{ color: C.text, fontSize: 22, fontWeight: '900' }}>Verify barcodes</Text>
      <Text style={{ color: C.muted, marginVertical: 6 }}>All 3 labels must be captured before the checklist.</Text>
      {BARCODE_STEPS.map((s, i) => {
        const b = draft.barcodes.find((x) => x.barcode_type === s.type);
        return (
          <Card key={s.type} style={{ marginBottom: S.sm, borderColor: b ? C.ok + '55' : C.ng + '55' }}>
            <Text style={{ color: C.text, fontWeight: '800' }}>{b ? '✓' : '○'} {s.title}</Text>
            <Text style={{ color: C.muted, marginTop: 3, fontVariant: ['tabular-nums'] }}>{b ? `${b.value} · ${b.scan_source}${b.manual_reason ? ` · ${b.manual_reason}` : ''}` : 'Not scanned yet'}</Text>
            {b?.validation_status ? <View style={{ marginTop: 6 }}><StatusPill status={b.validation_status} /></View> : null}
            <View style={{ marginTop: S.sm }}><GhostButton title={b ? 'Re-scan' : 'Scan now'} onPress={() => router.push({ pathname: '/barcode/[step]', params: { step: String(i + 1) } })} /></View>
          </Card>);
      })}
      <PrimaryButton title="Continue to checklist" onPress={proceed} loading={busy} disabled={!allDone} />
    </View></Screen>
  );
}
