/** Screen 7 — Machine selection with search.
 * Obsidian Lime: dark search pill, lime Scan QR CTA (black text),
 * grouped charcoal rows with real status pills. */
import React, { useCallback, useMemo, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, TextInput, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { newUuid } from '../src/lib/offlineSync';
import { Inspection, Machine } from '../src/lib/types';
import { EmptyState, ErrorBox, Screen, ScreenHeader, Skeleton, StatusPill } from '../src/components/ui';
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
    <Screen><ScreenHeader title="Machines" /><FlatList data={filtered} keyExtractor={(m) => m.id} contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
      ListHeaderComponent={<>
        {/* Stack header says "Machines" — body title is the area, with a
            lime-ring count of the real (filtered) machine list. */}
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, marginBottom: S.md }}>
          <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, lineHeight: 27, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.4, flex: 1 }} numberOfLines={2}>
            {areaName || 'All machines'}
          </Text>
          <View accessible accessibilityLabel={`${filtered.length} machines shown`}
            style={{ width: 48, height: 48, borderRadius: 24, borderWidth: 1, borderColor: C.hairline, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.2} style={{ color: C.text, fontSize: 15, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontVariant: ['tabular-nums'] }}>{filtered.length}</Text>
          </View>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 16, minHeight: 52, marginBottom: S.sm }}>
          <Icon name="search" size={19} color={C.muted} />
          <TextInput accessibilityLabel="Search machines by name or code" value={q} onChangeText={setQ}
            placeholder="Search code or name…" placeholderTextColor={C.faint}
            autoCapitalize="none" autoCorrect={false} returnKeyType="search"
            style={{ flex: 1, color: C.text, fontSize: 15.5, minHeight: 48, paddingVertical: 0 }} />
          {q ? (
            <Pressable accessibilityRole="button" accessibilityLabel="Clear search" onPress={() => setQ('')}
              style={({ pressed }) => ({ minHeight: 48, minWidth: 48, alignItems: 'center', justifyContent: 'center', marginRight: -12, opacity: pressed ? 0.8 : 1 })}>
              <Icon name="x" size={18} color={C.muted} />
            </Pressable>) : null}
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR" onPress={() => router.push('/(tabs)/scan')}
          style={({ pressed }) => ({ minHeight: 56, borderRadius: 999, backgroundColor: C.primary, flexDirection: 'row', alignItems: 'center', gap: 10, paddingLeft: 20, paddingRight: 8, marginBottom: S.md, opacity: pressed ? 0.9 : 1 })}>
          <Icon name="qr" size={22} color={C.onPrimary} />
          <Text style={{ color: C.onPrimary, fontSize: 16, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flex: 1 }}>Scan machine QR</Text>
          <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="arrowRight" size={18} color={C.primary} />
          </View>
        </Pressable>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : error ? null : <EmptyState icon="machine" title="No machines found" hint="Try another search or area." actionTitle="Retry" onAction={load} />}
      renderItem={({ item, index }) => {
        const fpa = machineFpaStatus(item.id, latestByMachine);
        const first = index === 0; const last = index === filtered.length - 1;
        return (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Select machine ${item.name}${item.code ? `, code ${item.code}` : ''}${fpa.status ? `, ${fpa.caption} FPA ${fpa.status.replace(/_/g, ' ')}` : ''}`}
          onPress={() => pick(item)}
          style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.92 : 1 })}>
          <View style={{
            backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
            borderTopWidth: first ? 1 : 0, borderBottomWidth: last ? 1 : 0,
            borderTopLeftRadius: first ? 24 : 0, borderTopRightRadius: first ? 24 : 0,
            borderBottomLeftRadius: last ? 24 : 0, borderBottomRightRadius: last ? 24 : 0,
            paddingHorizontal: S.md, paddingVertical: 14, minHeight: 48,
          }}>
            <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: S.md }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                {/* Code prominent; full machine name wraps below it
                    (never 1-line truncated) with the whole row width. */}
                <Text style={{ color: C.text, fontSize: 20, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.3, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{item.code || item.name}</Text>
                <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 18, fontFamily: 'Inter_600SemiBold', fontWeight: '600', marginTop: 2 }} numberOfLines={2}>
                  {item.code ? item.name : (item.area?.name || item.area_name || '')}
                </Text>
              </View>
              <View style={{ alignItems: 'flex-end', gap: 5, flexShrink: 0 }}>
                {fpa.status ? <StatusPill status={fpa.status} /> : null}
                <Text style={{ color: fpa.kind === 'today' ? C.text : C.faint, fontSize: 12, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>
                  {statusKnown ? fpa.caption : 'FPA status unavailable'}
                </Text>
              </View>
            </View>
            {!last ? <View style={{ position: 'absolute', bottom: 0, left: S.md, right: S.md, height: 1, backgroundColor: C.border }} /> : null}
          </View>
        </Pressable>);
      }} /></Screen>
  );
}
