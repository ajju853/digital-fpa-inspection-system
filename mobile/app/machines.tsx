/** Screen 7 — Machine selection with search */
import React, { useCallback, useMemo, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { Machine } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, GhostButton, Screen, Skeleton } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function Machines() {
  const { areaId, areaName } = useLocalSearchParams<{ areaId?: string; areaName?: string }>();
  const router = useRouter(); const { setDraft } = useApp();
  const [machines, setMachines] = useState<Machine[]>([]); const [q, setQ] = useState('');
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const d = await api<any>('/machines?page_size=200');
      let list: Machine[] = d.data ?? d ?? [];
      if (areaId) list = list.filter((m) => !m.area_id || m.area_id === areaId);
      setMachines(list);
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [areaId]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const filtered = useMemo(() => machines.filter((m) => `${m.name} ${m.code ?? ''}`.toLowerCase().includes(q.trim().toLowerCase())), [machines, q]);
  const pick = (m: Machine) => {
    setDraft({ localId: newId('draft'), machine: m, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), updatedAt: Date.now() });
    router.push('/part-info');
  };
  return (
    <Screen><FlatList data={filtered} keyExtractor={(m) => m.id} contentContainerStyle={{ padding: S.md }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
      ListHeaderComponent={<>
        <Text style={{ color: C.text, fontSize: 20, fontWeight: '900' }}>{areaName || 'All machines'}</Text>
        <Text style={{ color: C.muted, marginBottom: S.md }}>Tap a machine, or scan its QR label.</Text>
        <Field label="Search" value={q} onChangeText={setQ} placeholder="Machine name or code…" />
        <View style={{ marginBottom: S.md }}><GhostButton title="▦ Scan machine QR instead" onPress={() => router.push('/scan-qr')} /></View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : <EmptyState glyph="⚙️" title="No machines found" hint="Try another search or area." actionTitle="Retry" onAction={load} />}
      renderItem={({ item }) => (
        <Card onPress={() => pick(item)} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <Text style={{ fontSize: 28 }}>⚙️</Text>
          <Text style={{ color: C.text, fontSize: 17, fontWeight: '800', flex: 1 }}>{item.name}{'\n'}<Text style={{ color: C.muted, fontSize: 13, fontWeight: '600' }}>{item.code || ''}{item.area_name ? ` · ${item.area_name}` : ''}</Text></Text>
          <Text style={{ color: C.faint, fontSize: 22 }}>›</Text>
        </Card>)} /></Screen>
  );
}
