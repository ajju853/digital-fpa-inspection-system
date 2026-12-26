/** Screen 7 — Machine selection with search */
import React, { useCallback, useMemo, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { Machine } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, GhostButton, IconTile, Screen, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { filterMachinesForArea } from '../src/lib/machines';
import { EmptyState as BlockedState } from '../src/components/ui';

export default function Machines() {
  const { areaId, areaName } = useLocalSearchParams<{ areaId?: string; areaName?: string }>();
  const router = useRouter(); const { setDraft, canInspect } = useApp();
  const [machines, setMachines] = useState<Machine[]>([]); const [q, setQ] = useState('');
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      // Server-side area + active filter; client filter as regression guard
      // (machine_out has area:{id}, no area_id — see lib/machines.ts).
      const q = new URLSearchParams({ page_size: '200', is_active: 'true' });
      if (areaId) q.set('area_id', areaId);
      const d = await api<any>(`/machines?${q.toString()}`);
      setMachines(filterMachinesForArea(d.data ?? d ?? [], areaId));
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [areaId]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Hooks must run before any conditional return (React #310 when canInspect
  // flips after auth loads — caught in live screenshot flow 2026-12-26).
  const filtered = useMemo(() => machines.filter((m) => `${m.name} ${m.code ?? ''}`.toLowerCase().includes(q.trim().toLowerCase())), [machines, q]);
  if (!canInspect) return <Screen><BlockedState icon="lock" title="Not available for Administrator" hint="Inspection creation is for Inspector / QE / QM. Admin user & system management is on the web portal." actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const pick = (m: Machine) => {
    setDraft({ localId: newId('draft'), machine: m, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), updatedAt: Date.now() });
    router.push('/part-info');
  };
  return (
    <Screen><FlatList data={filtered} keyExtractor={(m) => m.id} contentContainerStyle={{ padding: S.md }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
      ListHeaderComponent={<>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4 }} numberOfLines={2} ellipsizeMode="tail">{areaName || 'All machines'}</Text>
        <Text style={{ color: C.muted, marginBottom: S.md }}>Tap a machine, or scan its QR label.</Text>
        <Field label="Search" value={q} onChangeText={setQ} placeholder="Machine name or code…" />
        <View style={{ marginBottom: S.md }}><GhostButton title="Scan machine QR instead" icon="qr" onPress={() => router.push('/scan-qr')} /></View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : <EmptyState icon="gear" title="No machines found" hint="Try another search or area." actionTitle="Retry" onAction={load} />}
      renderItem={({ item }) => (
        <Card accessibilityLabel={`Select machine ${item.name}${item.code ? `, code ${item.code}` : ''}`} onPress={() => pick(item)} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <IconTile name="gear" size={52} iconSize={26} radius={16} bg="#E6F7F3" color={C.teal} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: C.text, fontSize: 17, fontWeight: '800', letterSpacing: -0.2 }} numberOfLines={2} ellipsizeMode="tail">{item.name}</Text>
            <Text style={{ color: C.muted, fontSize: 13, fontWeight: '600', marginTop: 2 }} numberOfLines={1} ellipsizeMode="tail">{item.code || ''}{(item.area?.name || item.area_name) ? ` · ${item.area?.name || item.area_name}` : ''}</Text>
          </View>
          <Icon name="chevronRight" size={21} color={C.faint} />
        </Card>)} /></Screen>
  );
}
