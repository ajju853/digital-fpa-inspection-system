/** Screen 9 — Part information → POST /inspections (Idempotency-Key) */
import React, { useEffect, useState } from 'react';
import { Alert, FlatList, Pressable, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Checkpoint, Inspection, Part } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateBatchLot } from '../src/lib/validate';

export default function PartInfo() {
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [parts, setParts] = useState<Part[]>([]); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [lotError, setLotError] = useState('');
  useEffect(() => {
    api<any>('/parts').then((d) => setParts(d.data ?? d ?? [])).catch((e) => setError(safeErrorMessage(e))).finally(() => setLoading(false));
  }, []);
  if (!draft?.machine) return <Screen><EmptyState glyph="⚙️" title="No machine selected" hint="Scan a machine QR or pick a machine first." actionTitle="Scan machine QR" onAction={() => router.replace('/scan-qr')} /></Screen>;
  const pickPart = (p: Part) => {
    const rev = p.revisions?.find((r) => r.is_current) ?? p.revisions?.[0];
    setDraft({ ...draft, part: p, revision: rev, updatedAt: Date.now() });
  };
  const proceed = async () => {
    if (!draft.part || !draft.revision) return Alert.alert('Select a part', 'Choose the part being produced.');
    const lot = validateBatchLot(draft.batchLot);
    if (!lot.ok) return setLotError(lot.error!);
    setLotError(''); setBusy(true);
    try {
      const insp = await api<Inspection>('/inspections', {
        method: 'POST', idempotencyKey: draft.idempotencyKey,
        body: { machine_id: draft.machine!.id, part_revision_id: draft.revision.id, batch_lot: lot.value },
      });
      const cps: Checkpoint[] = (insp.checkpoints ?? []).filter((c) => c.is_enabled).sort((a, b) => a.sort_order - b.sort_order);
      setDraft({ ...draft, batchLot: lot.value, serverId: insp.id, version: insp.version, checkpoints: cps, updatedAt: Date.now() });
      router.push({ pathname: '/barcode/[step]', params: { step: '1' } });
    } catch (e: any) {
      if (isNetworkError(e)) Alert.alert('Offline', 'Inspection draft saved on this device. Connect to create it on the server, then continue — it is NOT approved offline.');
      else Alert.alert('Could not create inspection', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><FlatList data={parts} keyExtractor={(p) => p.id} contentContainerStyle={{ padding: S.md, paddingBottom: 120 }}
      ListHeaderComponent={<>
        <Card style={{ marginBottom: S.md }}><Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1 }}>MACHINE</Text>
          <Text style={{ color: C.text, fontSize: 19, fontWeight: '900', marginTop: 2 }}>{draft.machine.name}</Text>
          <Text style={{ color: C.muted }}>{draft.machine.code || ''}{draft.machine.area_name ? ` · ${draft.machine.area_name}` : ''}</Text></Card>
        <Text style={{ color: C.text, fontSize: 18, fontWeight: '800', marginBottom: S.sm }}>Select part</Text>
        {error ? <ErrorBox message={error} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={72} /><Skeleton height={72} /></> : <EmptyState glyph="🔩" title="No parts available" hint="Parts are managed by QE/QM on the web portal." />}
      ListFooterComponent={<View style={{ marginTop: S.md }}>
        <Field label="Batch / lot number" value={draft.batchLot} error={lotError}
          onChangeText={(t: string) => setDraft({ ...draft, batchLot: t })} placeholder="e.g. LOT-2026-001" autoCapitalize="characters" />
        <PrimaryButton title="Continue to barcode scan" onPress={proceed} loading={busy} disabled={!draft.part} />
      </View>}
      renderItem={({ item }) => {
        const selected = draft.part?.id === item.id;
        return (
          <Pressable onPress={() => pickPart(item)}>
            <Card style={{ marginBottom: S.sm, borderColor: selected ? C.cyan : C.border, backgroundColor: selected ? C.card2 : C.card }}>
              <Text style={{ color: C.text, fontWeight: '800', fontSize: 16 }}>{selected ? '● ' : '○ '}{item.part_number}</Text>
              <Text style={{ color: C.muted, marginTop: 2 }}>{item.name}</Text>
              <View style={{ flexDirection: 'row', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
                {(item.revisions ?? []).map((r) => (
                  <Pressable key={r.id} onPress={() => setDraft({ ...draft, part: item, revision: r })}>
                    <Text style={{ color: draft.revision?.id === r.id ? '#fff' : C.muted, backgroundColor: draft.revision?.id === r.id ? C.indigo : C.ink2, paddingHorizontal: 10, paddingVertical: 5, borderRadius: 999, overflow: 'hidden', fontWeight: '700', fontSize: 12 }}>
                      Rev {r.revision_code}{r.is_current ? ' · current' : ''}
                    </Text>
                  </Pressable>))}
              </View>
            </Card>
          </Pressable>);
      }} /></Screen>
  );
}
