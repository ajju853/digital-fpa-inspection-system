/** Screen 8 — Machine QR scanner → POST /machines/qr/validate → Machine Identified sheet */
import React, { useState } from 'react';
import { Modal, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { newUuid } from '../src/lib/offlineSync';
import { Machine } from '../src/lib/types';
import { Scanner } from '../src/components/scanner';
import { EmptyState, GhostButton, IconTile, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateQrPayload } from '../src/lib/validate';

export default function ScanQr() {
  const router = useRouter(); const { setDraft, canInspect } = useApp();
  const [machine, setMachine] = useState<Machine | null>(null); const [busy, setBusy] = useState(false);
  const onCode = async (raw: string) => {
    const v = validateQrPayload(raw);
    if (!v.ok) return showAlert('Invalid QR', v.error);
    setBusy(true);
    try {
      const d = await api<any>('/machines/qr/validate', { method: 'POST', body: { qr_payload: v.value } });
      setMachine(d.machine ?? d);
    } catch (e: any) { showAlert('Machine not identified', e?.status === 404 || e?.status === 422 ? 'This QR is not a valid machine label. Check the label or pick the machine manually.' : safeErrorMessage(e)); }
    finally { setBusy(false); }
  };
  if (!canInspect) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="lock" title="Not available for Administrator" hint="Inspection creation is for Inspector / QE / QM. Admin user & system management is on the web portal." actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const start = () => {
    if (!machine) return;
    setDraft({ localId: newId('draft'), machine, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), clientInspectionId: newUuid(), updatedAt: Date.now() });
    setMachine(null); router.push('/part-info');
  };
  return (
    <Screen>
      {/* Header already carries the title — no in-page duplicate. */}
      <Scanner hint="Point the camera at the machine QR label." manualLabel="Machine QR payload" onCode={onCode} />
      <View style={{ paddingHorizontal: S.md, paddingBottom: S.lg }}>
        <GhostButton title="Pick machine manually" icon="factory" onPress={() => router.push('/areas')} />
        {busy ? <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.sm, lineHeight: 20 }}>Validating QR with server…</Text> : null}
      </View>
      <Modal visible={!!machine} transparent animationType="slide" onRequestClose={() => setMachine(null)}>
        <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
          <View style={{ backgroundColor: C.card, borderTopLeftRadius: 28, borderTopRightRadius: 28, padding: S.lg, paddingBottom: S.xl }}>
            <View style={{ alignSelf: 'center', width: 44, height: 5, borderRadius: 3, backgroundColor: C.card2, marginBottom: S.md }} />
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <IconTile name="shieldCheck" size={52} iconSize={27} radius={16} bg={C.okBg} color={C.ok} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.okDark, fontWeight: '900', fontSize: 12, letterSpacing: 1.2 }}>MACHINE IDENTIFIED</Text>
                <Text style={{ color: C.text, fontSize: 24, fontWeight: '900', letterSpacing: -0.4, marginTop: 3, lineHeight: 29 }} numberOfLines={2} ellipsizeMode="tail">{machine?.name}</Text>
                <Text style={{ color: C.muted, marginTop: 2, lineHeight: 20 }} numberOfLines={2}>{machine?.code || ''}{(machine?.area?.name || machine?.area_name) ? ` · ${machine?.area?.name || machine?.area_name}` : ''}</Text>
              </View>
            </View>
            <View style={{ gap: S.sm, marginTop: S.lg }}>
              <PrimaryButton title="Start inspection" icon="arrowRight" onPress={start} />
              <GhostButton title="Scan again" icon="qr" onPress={() => setMachine(null)} />
            </View>
          </View>
        </View>
      </Modal>
    </Screen>
  );
}
