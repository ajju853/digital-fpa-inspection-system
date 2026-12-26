/** Screen 8 — Machine QR scanner → POST /machines/qr/validate → Machine Identified sheet */
import React, { useState } from 'react';
import { Alert, Modal, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { Machine } from '../src/lib/types';
import { Scanner } from '../src/components/scanner';
import { Card, GhostButton, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateQrPayload } from '../src/lib/validate';

export default function ScanQr() {
  const router = useRouter(); const { setDraft } = useApp();
  const [machine, setMachine] = useState<Machine | null>(null); const [busy, setBusy] = useState(false);
  const onCode = async (raw: string) => {
    const v = validateQrPayload(raw);
    if (!v.ok) return Alert.alert('Invalid QR', v.error);
    setBusy(true);
    try {
      const d = await api<any>('/machines/qr/validate', { method: 'POST', body: { qr_payload: v.value } });
      setMachine(d.machine ?? d);
    } catch (e: any) { Alert.alert('Machine not identified', e?.status === 404 || e?.status === 422 ? 'This QR is not a valid machine label. Check the label or pick the machine manually.' : safeErrorMessage(e)); }
    finally { setBusy(false); }
  };
  const start = () => {
    if (!machine) return;
    setDraft({ localId: newId('draft'), machine, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), updatedAt: Date.now() });
    setMachine(null); router.push('/part-info');
  };
  return (
    <Screen>
      <Scanner title="Scan machine QR" hint="Point the camera at the machine QR label." manualLabel="Machine QR payload" onCode={onCode} />
      <View style={{ paddingHorizontal: S.md, paddingBottom: S.lg }}>
        <GhostButton title="Pick machine manually" onPress={() => router.push('/areas')} />
        {busy ? <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.sm }}>Validating QR with server…</Text> : null}
      </View>
      <Modal visible={!!machine} transparent animationType="slide" onRequestClose={() => setMachine(null)}>
        <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
          <View style={{ backgroundColor: C.ink2, borderTopLeftRadius: 28, borderTopRightRadius: 28, padding: S.lg }}>
            <Text style={{ color: C.ok, fontWeight: '900', fontSize: 13, letterSpacing: 1 }}>✓ MACHINE IDENTIFIED</Text>
            <Text style={{ color: C.text, fontSize: 26, fontWeight: '900', marginTop: 6 }}>{machine?.name}</Text>
            <Text style={{ color: C.muted, marginTop: 4 }}>{machine?.code || ''}{machine?.area_name ? ` · ${machine.area_name}` : ''}</Text>
            <View style={{ gap: S.sm, marginTop: S.lg }}>
              <PrimaryButton title="Start inspection" onPress={start} />
              <GhostButton title="Scan again" onPress={() => setMachine(null)} />
            </View>
          </View>
        </View>
      </Modal>
    </Screen>
  );
}
