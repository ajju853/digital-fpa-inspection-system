/** Screen 5 — Home: progress ring, Scan QR CTA, area tiles, sync status */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Area, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, OfflineBanner, PrimaryButton, ProgressRing, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { C, GRAD, S } from '../../src/theme';
import { pendingCount } from '../../src/lib/outbox';
import { safeErrorMessage } from '../../src/lib/validate';
import { KEYS, getJSON, setJSON } from '../../src/lib/storage';

export default function Home() {
  const { user, outbox, drafts, isReviewer } = useApp(); const router = useRouter();
  const [items, setItems] = useState<Inspection[]>([]); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [offline, setOffline] = useState(false);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [insp, ars] = await Promise.all([api<any>('/inspections?limit=50'), api<any>('/production-areas')]);
      setItems(insp.data ?? insp ?? []); const a: Area[] = ars.data ?? ars ?? []; setAreas(a); setJSON(KEYS.refCache, { areas: a }); setOffline(false);
    } catch (e: any) {
      if (isNetworkError(e)) { setOffline(true); const cache = await getJSON<any>(KEYS.refCache, {}); setAreas(cache.areas ?? []); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const today = items.filter((i) => i.created_at && new Date(i.created_at).toDateString() === new Date().toDateString());
  const doneToday = today.filter((i) => ['APPROVED', 'REJECTED', 'UNDER_REVIEW'].includes(i.status)).length;
  const queued = pendingCount(outbox);
  return (
    <Screen>
      <OfflineBanner queued={queued} />
      <FlatList
        data={items.slice(0, 10)} keyExtractor={(i) => i.id}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
        contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}
        ListHeaderComponent={<>
          <Text style={{ color: C.muted, fontSize: 14 }}>Hello,</Text>
          <Text style={{ color: C.text, fontSize: 26, fontWeight: '900' }}>{user?.full_name || user?.username} 👋</Text>
          <Text style={{ color: C.cyan, fontWeight: '700', marginTop: 2 }}>{(user?.roles ?? []).join(' · ') || 'Inspector'}</Text>
          {offline ? <Card style={{ marginTop: S.md, borderColor: C.amber + '66' }}><Text style={{ color: C.amber, fontWeight: '700' }}>📴 Offline — showing cached areas. Drafts save locally and sync later.</Text></Card> : null}
          {error ? <View style={{ marginTop: S.md }}><ErrorBox message={error} onRetry={load} /></View> : null}
          <Card style={{ marginTop: S.md, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <ProgressRing done={doneToday} total={Math.max(today.length, doneToday)} />
            <View style={{ flex: 1 }}>
              <Text style={{ color: C.text, fontSize: 17, fontWeight: '800' }}>Today's inspections</Text>
              <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{today.length} started · {doneToday} submitted{'\n'}{drafts.length} local draft(s) · {queued} pending sync</Text>
              <Pressable onPress={() => router.push('/offline-drafts')}><Text style={{ color: C.cyan, fontWeight: '800', marginTop: 8 }}>View drafts & sync →</Text></Pressable>
            </View>
          </Card>
          <Pressable onPress={() => router.push('/scan-qr')} accessibilityRole="button" accessibilityLabel="Scan machine QR" style={({ pressed }) => ({ marginTop: S.md, opacity: pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.985 : 1 }] })}>
            <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ borderRadius: 22, padding: S.lg, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <Text style={{ fontSize: 38 }}>▦</Text>
              <View style={{ flex: 1 }}><Text style={{ color: '#fff', fontSize: 20, fontWeight: '900' }}>Scan Machine QR</Text><Text style={{ color: 'rgba(255,255,255,0.85)' }}>Start a new FPA inspection in seconds</Text></View>
              <Text style={{ color: '#fff', fontSize: 24, fontWeight: '900' }}>›</Text>
            </LinearGradient>
          </Pressable>
          <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.sm }}>
            <View style={{ flex: 1 }}><PrimaryButton title="Browse areas" onPress={() => router.push('/areas')} /></View>
            {isReviewer ? <View style={{ flex: 1 }}><PrimaryButton title="Review queue" onPress={() => router.push('/(tabs)/pending')} /></View> : null}
          </View>
          <Text style={{ color: C.text, fontSize: 18, fontWeight: '800', marginTop: S.lg, marginBottom: S.sm }}>Production areas</Text>
          {loading && !areas.length ? <><Skeleton height={72} /><Skeleton height={72} /></> :
            areas.length ? <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm }}>
              {areas.map((a) => (
                <Pressable key={a.id} onPress={() => router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } })} style={{ width: '48%' }}>
                  <Card><Text style={{ fontSize: 24 }}>🏭</Text><Text style={{ color: C.text, fontWeight: '800', fontSize: 16, marginTop: 6 }}>{a.name}</Text>
                  <Text style={{ color: C.muted }}>{a.machine_count != null ? `${a.machine_count} machines` : a.code || ''}</Text></Card>
                </Pressable>))}
            </View> : <EmptyState glyph="🏭" title="No areas loaded" hint="Connect to the server or check server URL in Settings." actionTitle="Retry" onAction={load} />}
          <Text style={{ color: C.text, fontSize: 18, fontWeight: '800', marginTop: S.lg, marginBottom: S.sm }}>Recent inspections</Text>
          {loading && !items.length ? <><Skeleton /><Skeleton /></> : null}
        </>}
        ListEmptyComponent={!loading ? <EmptyState glyph="📋" title="No inspections yet" hint="Scan a machine QR to start your first FPA." actionTitle="Scan Machine QR" onAction={() => router.push('/scan-qr')} /> : null}
        renderItem={({ item }) => (
          <Card onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{item.inspection_number || item.id.slice(0, 8)}</Text>
              <StatusPill status={item.status} />
            </View>
            <Text style={{ color: C.muted, marginTop: 4 }}>{item.machine_name || ''} {item.batch_lot ? `· Lot ${item.batch_lot}` : ''}</Text>
          </Card>
        )}
      />
    </Screen>
  );
}
