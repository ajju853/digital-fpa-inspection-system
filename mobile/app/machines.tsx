/** Screen 7 — Machine selection with search */
import React, { useCallback, useMemo, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { newUuid } from '../src/lib/offlineSync';
import { Inspection, Machine } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, GhostButton, IconTile, Screen, Skeleton, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { safeParamText, validUuidParam } from '../src/lib/deeplink';
import { filterMachinesForArea, latestInspectionByMachine, machineFpaStatus } from '../src/lib/machines';
import { fetchAllPages } from '../src/lib/pagination';
import { EmptyState as BlockedState } from '../src/components/ui';

export default function Machines() {
  const params = useLocalSearchParams<{ areaId?: string; areaName?: string }>();
  // SEC-FPA-030: area filter id is UUID-only; label is bounded text.
  const areaId = validUuidParam(params.areaId) ?? undefined;
  const areaName = safeParamText(params.areaName, 80) || undefined;
  const router = useRouter(); const { setDraft, canInspect } = useApp();
  const [machines, setMachines] = useState<Machine[]>([]); const [q, setQ] = useState('');
  const [latestByMachine, setLatestByMachine] = useState<Record<string, Inspection>>({});
  const [statusKnown, setStatusKnown] = useState(false);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      // Server-side area + active filter; client filter as regression guard
      // (machine_out has area:{id}, no area_id — see lib/machines.ts).
      // Walk every page: a single page_size=200 fetch silently hid
      // machines beyond the first 200 from the picker.
      const all = await fetchAllPages<Machine>((page, pageSize) => {
        const q = new URLSearchParams({
          page: String(page), page_size: String(pageSize), is_active: 'true',
        });
        if (areaId) q.set('area_id', areaId);
        return api<any>(`/machines?${q.toString()}`);
      });
      setMachines(filterMachinesForArea(all, areaId));
      // Today's / latest FPA status per machine, derived from real
      // inspection rows (area-filtered when an area is selected).
      // Failure here must not block machine selection — status then
      // reads "unavailable", never a fabricated value.
      try {
        const iq = new URLSearchParams({ limit: '100' });
        if (areaId) iq.set('area_id', areaId);
        const insp = await api<any>(`/inspections?${iq.toString()}`);
        setLatestByMachine(latestInspectionByMachine(insp.data ?? insp ?? []));
        setStatusKnown(true);
      } catch { setStatusKnown(false); }
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [areaId]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Hooks must run before any conditional return (React #310 when canInspect
  // flips after auth loads — caught in live screenshot flow 2026-12-26).
  const filtered = useMemo(() => machines.filter((m) => `${m.name} ${m.code ?? ''}`.toLowerCase().includes(q.trim().toLowerCase())), [machines, q]);
  if (!canInspect) return <Screen><BlockedState icon="lock" title="Not available for Administrator" hint="Inspection creation is for Inspector / QE / QM. Admin user & system management is on the web portal." actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const pick = (m: Machine) => {
    setDraft({ localId: newId('draft'), machine: m, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), clientInspectionId: newUuid(), updatedAt: Date.now() });
    router.push('/part-info');
  };
  return (
    <Screen><FlatList data={filtered} keyExtractor={(m) => m.id} contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
      ListHeaderComponent={<>
        {/* Header already says "Machines" — body shows only the area. */}
        {areaName ? <Text style={{ color: C.text, fontSize: 20, lineHeight: 25, fontWeight: '700', letterSpacing: -0.4, marginBottom: 2 }}>{areaName}</Text> : null}
        <Text style={{ color: C.muted, marginBottom: S.md }}>Tap a machine, or scan its QR label.</Text>
        <Field label="Search" value={q} onChangeText={setQ} placeholder="Machine name or code…" />
        <View style={{ marginBottom: S.md }}><GhostButton title="Scan machine QR instead" icon="qr" onPress={() => router.push('/scan-qr')} /></View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : <EmptyState icon="factory" title="No machines found" hint="Try another search or area." actionTitle="Retry" onAction={load} />}
      renderItem={({ item }) => {
        const fpa = machineFpaStatus(item.id, latestByMachine);
        return (
        <Card accessibilityLabel={`Select machine ${item.name}${item.code ? `, code ${item.code}` : ''}${fpa.status ? `, ${fpa.caption} FPA ${fpa.status.replace(/_/g, ' ')}` : ''}`} onPress={() => pick(item)} style={{ marginBottom: S.sm }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name="factory" size={48} iconSize={24} radius={15} bg="#E6F7F3" color={C.teal} />
            <View style={{ flex: 1 }}>
              {/* Code prominent; full machine name wraps below it
                  (never 1-line truncated) with the whole row width. */}
              <Text style={{ color: C.text, fontSize: 20, fontWeight: '700', letterSpacing: -0.3, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{item.code || item.name}</Text>
              <Text style={{ color: C.muted, fontSize: 14.5, lineHeight: 19, fontWeight: '600', marginTop: 2 }}>
                {item.code ? item.name : (item.area?.name || item.area_name || '')}
              </Text>
            </View>
            <Icon name="chevronRight" size={21} color={C.faint} />
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginTop: S.sm, flexWrap: 'wrap' }}>
            {fpa.status ? <StatusPill status={fpa.status} /> : null}
            <Text style={{ color: fpa.kind === 'today' ? C.primaryDeep : C.faint, fontSize: 12, fontWeight: '800' }}>
              {statusKnown ? fpa.caption : 'FPA status unavailable'}
            </Text>
          </View>
        </Card>);
      }} /></Screen>
  );
}
