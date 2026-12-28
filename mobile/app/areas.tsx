/** Screen 6 — Area selection (cached for offline).
 * Obsidian Lime: lime Stations hero (real summed machine_count only —
 * never a hardcoded 41), charcoal area cards, health bars from the real
 * shop-floor feed (best-effort; omitted when unavailable). */
import React, { memo, useCallback, useMemo, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { api, isNetworkError } from '../src/lib/api';
import { Area } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, ScreenHeader, Skeleton } from '../src/components/ui';
import { Icon, areaIcon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { safeErrorMessage } from '../src/lib/validate';
import { useApp } from '../src/lib/store';
import { inspectBlockedCopy } from '../src/lib/roles';

interface ShopFloorArea {
  area_code?: string; area_name?: string; machine_total?: number;
  machine_status_counts?: Record<string, number>;
}
const norm = (v?: string | null) => (v ?? '').trim().toUpperCase();
const keyExtractor = (a: Area) => a.id;

type AreaHealth = { approved: number; pending: number; rejected: number; rest: number };

/** Memoised row: refresh/shop-floor updates re-render only changed cards. */
const AreaRow = memo(function AreaRow({ item, health, onOpen }: {
  item: Area; health: AreaHealth | null; onOpen: (a: Area) => void;
}) {
  return (
    <Card accessibilityLabel={`Browse machines in ${item.name}`} onPress={() => onOpen(item)}
      style={{ marginBottom: S.sm, borderRadius: R.card, backgroundColor: C.card, borderColor: C.border, minHeight: 48 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
        <View style={{ width: 44, height: 44, borderRadius: 12, flexShrink: 0, alignItems: 'center', justifyContent: 'center', backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border }}>
          <Icon name={areaIcon(item)} size={22} color={C.neutralIcon} />
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={{ color: C.text, fontSize: 17, lineHeight: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2 }} numberOfLines={3} ellipsizeMode="tail">{item.name}</Text>
          <Text style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 2 }}>
            {[item.machine_count != null ? `${item.machine_count} machines` : item.code || '',
              health ? `${health.approved} OK` : ''].filter(Boolean).join(' · ')}
          </Text>
        </View>
        <View style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: C.surfaceMuted, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Icon name="arrowRight" size={17} color={C.muted} />
        </View>
      </View>
      {health ? (<>
        <View accessible accessibilityLabel={`Machine health: ${health.approved} approved, ${health.pending} pending, ${health.rejected} rejected`}
          style={{ flexDirection: 'row', height: 6, borderRadius: 3, overflow: 'hidden', backgroundColor: C.card2, marginTop: 12 }}>
          {health.approved ? <View style={{ flex: health.approved, backgroundColor: C.ok }} /> : null}
          {health.pending ? <View style={{ flex: health.pending, backgroundColor: C.amber }} /> : null}
          {health.rejected ? <View style={{ flex: health.rejected, backgroundColor: C.ng }} /> : null}
          {health.rest ? <View style={{ flex: health.rest, backgroundColor: 'transparent' }} /> : null}
        </View>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 7 }}>
          {([['ok', 'Approved', health.approved], ['amber', 'Pending', health.pending], ['ng', 'Rejected', health.rejected]] as const).map(([tone, label, n]) => (
            <View key={tone} style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
              <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C[tone] }} />
              <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{label} {n}</Text>
            </View>
          ))}
        </View></>) : null}
    </Card>);
});

export default function Areas() {
  const router = useRouter(); const insets = useSafeAreaInsets(); const { canInspect, user } = useApp(); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [shopFloor, setShopFloor] = useState<ShopFloorArea[] | null>(null);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    // Secondary, best-effort feed: failure omits health bars, never
    // blocks or errors area selection itself.
    api<any>('/dashboard/shop-floor')
      .then((d) => setShopFloor(Array.isArray(d?.areas) ? d.areas : null))
      .catch(() => setShopFloor(null));
    try {
      const d = await api<any>('/production-areas'); const a: Area[] = d.data ?? d ?? []; setAreas(a);
      try { await setJSON(KEYS.refCache, { areas: a }); }
      catch (e: any) { setError(`Areas could not be cached for offline use: ${e?.message ?? e}`); }
    }
    catch (e: any) {
      if (isNetworkError(e)) { const c = await getJSON<any>(KEYS.refCache, {}); setAreas(c.areas ?? []); if (!c.areas?.length) setError('Offline and no cached areas yet.'); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Health resolved once per areas/shop-floor load into a map, instead
  // of a find + string normalisation per row per render.
  const healthByArea = useMemo(() => {
    const map = new Map<string, AreaHealth | null>();
    for (const a of areas) {
      const match = (shopFloor ?? []).find((s) =>
        (a.code && norm(s.area_code) === norm(a.code)) || norm(s.area_name) === norm(a.name));
      if (!match?.machine_status_counts) { map.set(a.id, null); continue; }
      const c = match.machine_status_counts;
      const approved = c.APPROVED ?? 0;
      const pending = (c.PENDING ?? 0) + (c.UNDER_REVIEW ?? 0) + (c.UNDER_INSPECTION ?? 0);
      const rejected = c.REJECTED ?? 0;
      const total = match.machine_total ?? a.machine_count ?? (approved + pending + rejected);
      map.set(a.id, !total || approved + pending + rejected === 0 ? null
        : { approved, pending, rejected, rest: Math.max(0, total - approved - pending - rejected) });
    }
    return map;
  }, [areas, shopFloor]);
  // Real station total only when every area reports a machine_count;
  // otherwise the hero counts areas instead of inventing a total.
  const stationTotal = useMemo(
    () => (areas.length && areas.every((a) => a.machine_count != null)
      ? areas.reduce((sum, a) => sum + (a.machine_count ?? 0), 0) : null),
    [areas]);
  const openArea = useCallback((a: Area) => {
    router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } });
  }, [router]);
  const renderItem = useCallback(({ item }: { item: Area }) => (
    <AreaRow item={item} health={healthByArea.get(item.id) ?? null} onOpen={openArea} />
  ), [healthByArea, openArea]);
  if (!canInspect) { const blocked = inspectBlockedCopy(user); return <Screen><EmptyState icon="lock" title={blocked.title} hint={blocked.hint} actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>; }
  return (
    <Screen><ScreenHeader title="Production areas" /><FlatList data={areas} keyExtractor={keyExtractor}
      initialNumToRender={8} maxToRenderPerBatch={8} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ padding: S.md, paddingTop: S.sm, paddingBottom: Math.max(insets.bottom, 20) + 24 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
      ListHeaderComponent={<>
        {areas.length ? (
          <View accessible accessibilityLabel={stationTotal != null ? `Active plant, ${stationTotal} stations` : `${areas.length} production areas`}
            style={{ backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2 }}>ACTIVE PLANT</Text>
              <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.6, marginTop: 2, fontVariant: ['tabular-nums'] }}>
                {stationTotal != null ? `${stationTotal} Stations` : `${areas.length} Areas`}
              </Text>
            </View>
            <View style={{ width: 44, height: 44, borderRadius: 12, backgroundColor: C.obsidian, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <Icon name="area" size={22} color={C.white} />
            </View>
          </View>) : null}
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : error ? null : <EmptyState icon="area" title="No production areas" hint="Areas are created by Admin/QM on the web portal." actionTitle="Retry" onAction={load} />}
      renderItem={renderItem} /></Screen>
  );
}
