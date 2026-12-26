/** Screen 5 — Home: progress ring, Scan QR CTA, area tiles, sync status */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Area, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, OfflineBanner, PrimaryButton, ProgressRing, Screen, SectionTitle, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, GRAD, GRAD_HERO, S } from '../../src/theme';
import { pendingCount } from '../../src/lib/outbox';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST } from '../../src/lib/dates';
import { KEYS, getJSON, setJSON } from '../../src/lib/storage';

export default function Home() {
  const { user, outbox, drafts, isReviewer, canInspect } = useApp(); const router = useRouter();
  const [items, setItems] = useState<Inspection[]>([]); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [offline, setOffline] = useState(false);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [insp, ars] = await Promise.all([api<any>('/inspections?limit=50'), api<any>('/production-areas')]);
      setItems(insp.data ?? insp ?? []); const a: Area[] = ars.data ?? ars ?? []; setAreas(a); setOffline(false);
      try { await setJSON(KEYS.refCache, { areas: a }); }
      catch (e: any) { setError(`Areas could not be cached for offline use: ${e?.message ?? e}`); }
    } catch (e: any) {
      if (isNetworkError(e)) { setOffline(true); const cache = await getJSON<any>(KEYS.refCache, {}); setAreas(cache.areas ?? []); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const today = items.filter((i) => i.created_at && formatDateIST(i.created_at) === formatDateIST(Date.now())); // IST calendar day
  const doneToday = today.filter((i) => ['APPROVED', 'REJECTED', 'UNDER_REVIEW'].includes(i.status)).length;
  const queued = pendingCount(outbox);
  return (
    <Screen>
      <OfflineBanner queued={queued} />
      <FlatList
        data={items.slice(0, 10)} keyExtractor={(i) => i.id}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
        contentContainerStyle={{ padding: S.md, paddingBottom: 104 }}
        ListHeaderComponent={<>
          <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
            style={{ borderRadius: 24, padding: S.lg, shadowColor: '#07182E', shadowOpacity: 0.3, shadowRadius: 20, shadowOffset: { width: 0, height: 10 }, elevation: 6 }}>
            <Text style={{ color: 'rgba(255,255,255,0.7)', fontSize: 13, fontWeight: '600' }}>Hello,</Text>
            <Text style={{ color: '#fff', fontSize: 26, fontWeight: '900', letterSpacing: -0.5, marginTop: 2 }} numberOfLines={1} ellipsizeMode="tail">{user?.full_name || user?.username || '—'}</Text>
            <View style={{ flexDirection: 'row', marginTop: 8 }}>
              <View style={{ backgroundColor: 'rgba(45,212,191,0.16)', borderWidth: 1, borderColor: 'rgba(45,212,191,0.45)', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                <Text style={{ color: '#5EEAD4', fontWeight: '800', fontSize: 11, letterSpacing: 0.6 }}>{((user?.roles ?? []).join(' · ') || 'Role not assigned — contact Admin').toUpperCase()}</Text>
              </View>
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md, marginTop: S.md, borderTopWidth: 1, borderTopColor: 'rgba(255,255,255,0.14)', paddingTop: S.md }}>
              <ProgressRing dark done={doneToday} total={Math.max(today.length, doneToday)} size={104} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: '#fff', fontSize: 16, fontWeight: '800' }}>Today's inspections</Text>
                <Text style={{ color: 'rgba(255,255,255,0.75)', marginTop: 4, lineHeight: 20, fontVariant: ['tabular-nums'] }}>{today.length} started · {doneToday} submitted{'\n'}{drafts.length} local draft(s) · {queued} pending sync</Text>
                <Pressable accessibilityRole="button" accessibilityLabel="View drafts and sync" onPress={() => router.push('/offline-drafts')} style={{ flexDirection: 'row', alignItems: 'center', gap: 5, minHeight: 48 }}>
                  <Text style={{ color: '#5EEAD4', fontWeight: '800' }}>View drafts & sync</Text>
                  <Icon name="arrowRight" size={16} color="#5EEAD4" strokeWidth={2.2} />
                </Pressable>
              </View>
            </View>
          </LinearGradient>
          {offline ? <Card style={{ marginTop: S.md, borderColor: '#FEDF89', backgroundColor: C.amberBg, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}><Icon name="wifiOff" size={20} color={C.amberDark} /><Text style={{ color: C.amberDark, fontWeight: '700', flex: 1, lineHeight: 20 }}>Offline — showing cached areas. Drafts save locally and sync later.</Text></Card> : null}
          {error ? <View style={{ marginTop: S.md }}><ErrorBox message={error} onRetry={load} /></View> : null}
          {canInspect ? <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR" onPress={() => router.push('/scan-qr')} style={({ pressed }) => ({ marginTop: S.md, opacity: pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.985 : 1 }] })}>
            <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ borderRadius: 22, padding: S.lg, flexDirection: 'row', alignItems: 'center', gap: S.md, shadowColor: C.primary, shadowOpacity: 0.32, shadowRadius: 18, shadowOffset: { width: 0, height: 8 }, elevation: 6 }}>
              <View style={{ width: 56, height: 56, borderRadius: 17, backgroundColor: 'rgba(255,255,255,0.18)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.35)', alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="qr" size={30} color="#fff" strokeWidth={1.9} />
              </View>
              <View style={{ flex: 1 }}><Text style={{ color: '#fff', fontSize: 20, fontWeight: '900', letterSpacing: -0.3 }}>Scan Machine QR</Text><Text style={{ color: 'rgba(255,255,255,0.88)', marginTop: 2 }}>Start a new FPA inspection in seconds</Text></View>
              <Icon name="chevronRight" size={24} color="#fff" strokeWidth={2.2} />
            </LinearGradient>
          </Pressable> : <Card style={{ marginTop: S.md }}><Text style={{ color: C.muted, lineHeight: 20 }}>Administrator account: user & system management is on the web portal. Inspection creation is for Inspector / QE / QM, and review is QE / QM only.</Text></Card>}
          {/* No "Browse areas" button: the Production areas cards below are
              the single area entry point (one tap straight to machines). */}
          {isReviewer ? <View style={{ marginTop: S.sm }}><PrimaryButton title="Review queue" icon="shieldCheck" onPress={() => router.push('/(tabs)/pending')} /></View> : null}
          <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>Production areas</SectionTitle>
          {loading && !areas.length ? <><Skeleton height={72} /><Skeleton height={72} /></> :
            areas.length ? <View style={{ gap: S.sm }}>
              {/* Rows of two with flex:1 + stretch: equal-height cards,
                  full area names wrap (never truncated), odd last card
                  keeps half width via the spacer. */}
              {Array.from({ length: Math.ceil(areas.length / 2) }, (_, r) => areas.slice(r * 2, r * 2 + 2)).map((row, r) => (
                <View key={r} style={{ flexDirection: 'row', gap: S.sm, alignItems: 'stretch' }}>
                  {row.map((a) => (
                    <Pressable key={a.id} accessibilityRole="button" accessibilityLabel={canInspect ? `Browse machines in ${a.name}` : a.name} accessibilityState={{ disabled: !canInspect }} disabled={!canInspect} onPress={() => router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } })} style={{ flex: 1 }}>
                      <Card style={{ flex: 1, minHeight: 148 }}><IconTile name="factory" size={44} iconSize={22} />
                        <Text style={{ color: C.text, fontWeight: '800', fontSize: 15, lineHeight: 19, letterSpacing: -0.2, marginTop: 10, flex: 1 }} numberOfLines={3}>{a.name}</Text>
                        <Text style={{ color: C.muted, marginTop: 4 }} numberOfLines={1}>{a.machine_count != null ? `${a.machine_count} machines` : a.code || ''}</Text>
                      </Card>
                    </Pressable>))}
                  {row.length === 1 ? <View style={{ flex: 1 }} /> : null}
                </View>))}
            </View> : <EmptyState icon="factory" title="No areas loaded" hint="Connect to the server or check server URL in Settings." actionTitle="Retry" onAction={load} />}
          <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>Recent inspections</SectionTitle>
          {loading && !items.length ? <><Skeleton /><Skeleton /></> : null}
        </>}
        ListEmptyComponent={!loading ? <EmptyState icon="clipboard" title="No inspections yet" hint={canInspect ? 'Scan a machine QR to start your first FPA.' : 'Inspections created by Inspector / QE / QM will appear here.'} actionTitle={canInspect ? 'Scan Machine QR' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} /> : null}
        renderItem={({ item }) => (
          <Card accessibilityLabel={`Open inspection ${item.inspection_number || item.id.slice(0, 8)}, status ${item.status}`} onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name="clipboard" size={44} iconSize={22} />
            <View style={{ flex: 1 }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
                <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'], flexShrink: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.inspection_number || item.id.slice(0, 8)}</Text>
                <StatusPill status={item.status} />
              </View>
              <Text style={{ color: C.muted, marginTop: 3 }} numberOfLines={1} ellipsizeMode="tail">{item.machine?.name || item.machine_name || ''} {item.batch_lot ? `· Lot ${item.batch_lot}` : ''}</Text>
            </View>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Card>
        )}
      />
    </Screen>
  );
}
