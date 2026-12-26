/** Screen 9 — Part information → POST /inspections (Idempotency-Key) */
import React, { useEffect, useState } from 'react';
import { Alert, FlatList, Pressable, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Checkpoint, Inspection, Part } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, IconTile, PrimaryButton, Screen, SectionTitle, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateBatchLot } from '../src/lib/validate';
import { RepeatDefectWarningPanel } from '../src/components/repeat-defect-warning';

export default function PartInfo() {
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [parts, setParts] = useState<Part[]>([]); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [lotError, setLotError] = useState('');
  const loadParts = () => {
    setLoading(true); setError('');
    // Server returns inactive parts too — never offer them for a new FPA.
    api<any>('/parts?page_size=200').then((d) => setParts((d.data ?? d ?? []).filter((x: Part) => x.is_active !== false)))
      .catch((e) => setError(safeErrorMessage(e))).finally(() => setLoading(false));
  };
  useEffect(loadParts, []);
  if (!draft?.machine) return <Screen><EmptyState icon="gear" title="No machine selected" hint="Scan a machine QR or pick a machine first." actionTitle="Scan machine QR" onAction={() => router.replace('/scan-qr')} /></Screen>;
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
        <Card style={{ marginBottom: S.md, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <IconTile name="gear" size={52} iconSize={26} radius={16} bg="#E6F7F3" color={C.teal} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: C.muted, fontSize: 11, fontWeight: '800', letterSpacing: 1.2 }}>MACHINE</Text>
            <Text style={{ color: C.text, fontSize: 19, fontWeight: '900', letterSpacing: -0.3, marginTop: 2 }} numberOfLines={2} ellipsizeMode="tail">{draft.machine.name}</Text>
            <Text style={{ color: C.muted, marginTop: 1 }}>{draft.machine.code || ''}{(draft.machine.area?.name || draft.machine.area_name) ? ` · ${draft.machine.area?.name || draft.machine.area_name}` : ''}</Text>
          </View>
        </Card>
        <RepeatDefectWarningPanel machineId={draft.machine.id} machineCode={draft.machine.code}
          partId={draft.part?.id ?? null} partRevisionId={draft.revision?.id ?? null} />
        <SectionTitle style={{ marginBottom: S.sm }}>Select part</SectionTitle>
        {error ? <ErrorBox message={error} onRetry={loadParts} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={72} /><Skeleton height={72} /></> : <EmptyState icon="box" title="No parts available" hint="Parts are managed by QE/QM on the web portal." />}
      ListFooterComponent={<View style={{ marginTop: S.md }}>
        <Field label="Batch / lot number" value={draft.batchLot} error={lotError}
          onChangeText={(t: string) => setDraft({ ...draft, batchLot: t })} placeholder="e.g. LOT-2026-001" autoCapitalize="characters" />
        <PrimaryButton title="Continue to barcode scan" icon="barcode" onPress={proceed} loading={busy} disabled={!draft.part || !draft.revision} />
      </View>}
      renderItem={({ item }) => {
        const selected = draft.part?.id === item.id;
        return (
          <Pressable accessibilityRole="button" accessibilityLabel={`Select part ${item.part_number}, ${item.name}`} accessibilityState={{ selected }} onPress={() => pickPart(item)}>
            <Card style={{ marginBottom: S.sm, borderColor: selected ? C.primary : C.border, borderWidth: selected ? 1.5 : 1, backgroundColor: selected ? '#F5F9FF' : C.card }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                <View style={{ width: 22, height: 22, borderRadius: 11, borderWidth: 2, borderColor: selected ? C.primary : C.faint, alignItems: 'center', justifyContent: 'center' }}>
                  {selected ? <View style={{ width: 11, height: 11, borderRadius: 6, backgroundColor: C.primary }} /> : null}
                </View>
                <Text style={{ color: C.text, fontWeight: '800', fontSize: 16, fontVariant: ['tabular-nums'], flexShrink: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.part_number}</Text>
                {selected ? <Icon name="check" size={18} color={C.primary} strokeWidth={2.4} /> : null}
              </View>
              <Text style={{ color: C.muted, marginTop: 4 }} numberOfLines={2} ellipsizeMode="tail">{item.name}</Text>
              <View style={{ flexDirection: 'row', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
                {(item.revisions ?? []).map((r) => (
                  <Pressable key={r.id} accessibilityRole="button" accessibilityLabel={`Select revision ${r.revision_code}${r.is_current ? ', current' : ''} for part ${item.part_number}`} accessibilityState={{ selected: draft.revision?.id === r.id }} onPress={() => setDraft({ ...draft, part: item, revision: r })}
                    style={{ minHeight: 48, justifyContent: 'center' }}>
                    <Text style={{ color: draft.revision?.id === r.id ? '#fff' : C.muted, backgroundColor: draft.revision?.id === r.id ? C.primary : C.surfaceMuted, borderWidth: 1, borderColor: draft.revision?.id === r.id ? C.primary : C.border, paddingHorizontal: 14, paddingVertical: 10, borderRadius: 999, overflow: 'hidden', fontWeight: '700', fontSize: 12 }}>
                      Rev {r.revision_code}{r.is_current ? ' · current' : ''}
                    </Text>
                  </Pressable>))}
              </View>
            </Card>
          </Pressable>);
      }} /></Screen>
  );
}
