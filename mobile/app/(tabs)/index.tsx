/** Screen 5 — Home: progress ring, Scan QR CTA, area tiles, sync status */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Area, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, OfflineBanner, ProgressRing, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, GRAD, S } from '../../src/theme';
import { pendingCount } from '../../src/lib/outbox';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST } from '../../src/lib/dates';
import { formatRoles, greetingIST } from '../../src/lib/format';
import { KEYS, getJSON, setJSON } from '../../src/lib/storage';

interface ShopFloorArea {
  area_code?: string; area_name?: string; machine_total?: number;
  machine_status_counts?: Record<string, number>;
}

const norm = (v?: string | null) => (v ?? '').trim().toUpperCase();

export default function Home() {
  const { user, outbox, drafts, isReviewer, canInspect, online, setOnline } = useApp(); const router = useRouter();
  const [items, setItems] = useState<Inspection[]>([]); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [offline, setOffline] = useState(false);
  // Real review-queue count (reviewers only); null = unknown / fetch
  // failed, in which case the badge is omitted rather than guessed.
  const [reviewCount, setReviewCount] = useState<string | null>(null);
  const [shopFloor, setShopFloor] = useState<ShopFloorArea[] | null>(null);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    // Secondary, best-effort feeds: failures omit their UI, never block
    // or error the Home screen itself.
    if (isReviewer) {
      api<any>('/reviews/queue')
        .then((d) => {
          const n = Array.isArray(d?.data) ? d.data.length : Array.isArray(d) ? d.length : null;
          setReviewCount(n == null ? null : d?.has_more ? `${n}+` : `${n}`);
        })
        .catch(() => setReviewCount(null));
    } else setReviewCount(null);
    api<any>('/dashboard/shop-floor')
      .then((d) => setShopFloor(Array.isArray(d?.areas) ? d.areas : null))
      .catch(() => setShopFloor(null));
    try {
      const [insp, ars] = await Promise.all([api<any>('/inspections?limit=50'), api<any>('/production-areas')]);
      setItems(insp.data ?? insp ?? []); const a: Area[] = ars.data ?? ars ?? []; setAreas(a); setOffline(false); setOnline(true);
      try { await setJSON(KEYS.refCache, { areas: a }); }
      catch (e: any) { setError(`Areas could not be cached for offline use: ${e?.message ?? e}`); }
    } catch (e: any) {
      if (isNetworkError(e)) { setOffline(true); setOnline(false); const cache = await getJSON<any>(KEYS.refCache, {}); setAreas(cache.areas ?? []); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, [isReviewer, setOnline]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const today = items.filter((i) => i.created_at && formatDateIST(i.created_at) === formatDateIST(Date.now())); // IST calendar day
  const doneToday = today.filter((i) => ['APPROVED', 'REJECTED', 'UNDER_REVIEW'].includes(i.status)).length;
  const queued = pendingCount(outbox);
  const isOffline = offline || !online;
  const roleLabel = formatRoles(user?.roles ?? []) || 'Role not assigned — contact Admin';
  const healthFor = (a: Area) => {
    const match = (shopFloor ?? []).find((s) =>
      (a.code && norm(s.area_code) === norm(a.code)) || norm(s.area_name) === norm(a.name));
    if (!match?.machine_status_counts) return null;
    const c = match.machine_status_counts;
    const approved = c.APPROVED ?? 0;
    const pending = (c.PENDING ?? 0) + (c.UNDER_REVIEW ?? 0) + (c.UNDER_INSPECTION ?? 0);
    const rejected = c.REJECTED ?? 0;
    const total = match.machine_total ?? a.machine_count ?? (approved + pending + rejected);
    if (!total || approved + pending + rejected === 0) return null;
    return { approved, pending, rejected, rest: Math.max(0, total - approved - pending - rejected), machineTotal: match.machine_total };
  };
  const strip: { label: string; value: number }[] = [
    { label: 'Started', value: today.length },
    { label: 'Done', value: doneToday },
    { label: queued ? `Drafts · ${queued} to sync` : 'Drafts offline', value: drafts.length },
  ];
  return (
    <Screen>
      <OfflineBanner queued={queued} />
      <FlatList
        data={items.slice(0, 10)} keyExtractor={(i) => i.id}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
        contentContainerStyle={{ padding: S.md, paddingBottom: 120 }}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, marginBottom: S.md }}>
            <Text accessibilityRole="header" style={{ color: C.text, fontSize: 30, fontWeight: '700', letterSpacing: -0.6, flexShrink: 1 }}>Home</Text>
            <View accessible accessibilityLabel={isOffline ? 'Offline' : 'Live'}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 0, backgroundColor: isOffline ? C.amberBg : C.okBg, borderWidth: 1, borderColor: isOffline ? '#FEDF89' : '#ABEFC6', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6 }}>
              <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: isOffline ? C.amber : C.ok }} />
              <Text style={{ color: isOffline ? C.amberDark : C.okDark, fontSize: 13, fontWeight: '800' }}>{isOffline ? 'Offline' : 'Live'}</Text>
            </View>
          </View>
          <LinearGradient colors={['#071326', '#0E2D5C']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
            style={{ borderRadius: 24, padding: S.lg, shadowColor: '#071326', shadowOpacity: 0.3, shadowRadius: 20, shadowOffset: { width: 0, height: 10 }, elevation: 6 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: 'rgba(255,255,255,0.72)', fontSize: 14, fontWeight: '600' }}>{greetingIST()},</Text>
                {/* Full name wraps — never truncated. */}
                <Text style={{ color: '#fff', fontSize: 24, fontWeight: '800', letterSpacing: -0.4, lineHeight: 29, marginTop: 2 }}>{user?.full_name || user?.username || '—'}</Text>
                <View style={{ flexDirection: 'row', marginTop: 10 }}>
                  <View style={{ backgroundColor: 'rgba(45,212,191,0.16)', borderWidth: 1, borderColor: 'rgba(45,212,191,0.45)', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 1 }}>
                    <Text style={{ color: '#5EEAD4', fontWeight: '800', fontSize: 11, letterSpacing: 0.6 }}>{roleLabel}</Text>
                  </View>
                </View>
                <Text style={{ color: 'rgba(255,255,255,0.72)', fontSize: 13, marginTop: 12, lineHeight: 18 }}>Today's inspections</Text>
              </View>
              <View style={{ flexShrink: 0 }}>
                <ProgressRing dark done={doneToday} total={Math.max(today.length, doneToday)} size={96} />
              </View>
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel={`View drafts and sync. ${today.length} started, ${doneToday} done, ${drafts.length} drafts on this device, ${queued} pending sync`}
              onPress={() => router.push('/offline-drafts')}
              style={({ pressed }) => ({ marginTop: S.md, minHeight: 48, opacity: pressed ? 0.85 : 1 })}>
              <View style={{ flexDirection: 'row', backgroundColor: 'rgba(255,255,255,0.09)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.16)', borderRadius: 16, paddingVertical: 12, paddingHorizontal: S.md }}>
                {strip.map((s, idx) => (
                  <View key={s.label} style={{ flex: 1, alignItems: idx === 0 ? 'flex-start' : idx === strip.length - 1 ? 'flex-end' : 'center', borderLeftWidth: idx ? 1 : 0, borderLeftColor: 'rgba(255,255,255,0.14)' }}>
                    <Text style={{ color: '#fff', fontSize: 19, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{s.value}</Text>
                    <Text style={{ color: 'rgba(255,255,255,0.7)', fontSize: 11.5, fontWeight: '600', marginTop: 1, textAlign: idx === 0 ? 'left' : idx === strip.length - 1 ? 'right' : 'center' }}>{s.label}</Text>
                  </View>
                ))}
              </View>
            </Pressable>
          </LinearGradient>
          {offline ? <Card style={{ marginTop: S.md, borderColor: '#FEDF89', backgroundColor: C.amberBg, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}><Icon name="wifiOff" size={20} color={C.amberDark} /><Text style={{ color: C.amberDark, fontWeight: '700', flex: 1, lineHeight: 20 }}>Offline — showing cached areas. Drafts save locally and sync later.</Text></Card> : null}
          {error ? <View style={{ marginTop: S.md }}><ErrorBox message={error} onRetry={load} /></View> : null}
          {canInspect ? <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR" onPress={() => router.push('/scan-qr')} style={({ pressed }) => ({ marginTop: S.md, minHeight: 48, opacity: pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.985 : 1 }] })}>
            <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ borderRadius: 22, padding: S.lg, flexDirection: 'row', alignItems: 'center', gap: S.md, shadowColor: C.primary, shadowOpacity: 0.32, shadowRadius: 18, shadowOffset: { width: 0, height: 8 }, elevation: 6 }}>
              <View style={{ width: 56, height: 56, borderRadius: 17, backgroundColor: 'rgba(255,255,255,0.18)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.35)', alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="qr" size={30} color="#fff" strokeWidth={1.9} />
              </View>
              <View style={{ flex: 1 }}><Text style={{ color: '#fff', fontSize: 20, fontWeight: '800', letterSpacing: -0.3 }}>Scan Machine QR</Text><Text style={{ color: 'rgba(255,255,255,0.88)', marginTop: 2, lineHeight: 19 }}>Start a new FPA inspection in seconds</Text></View>
              <Icon name="chevronRight" size={24} color="#fff" strokeWidth={2.2} />
            </LinearGradient>
          </Pressable> : <Card style={{ marginTop: S.md }}><Text style={{ color: C.muted, lineHeight: 20 }}>Administrator account: user & system management is on the web portal. Inspection creation is for Inspector / QE / QM, and review is QE / QM only.</Text></Card>}
          {/* No "Browse areas" button: the Production areas cards below are
              the single area entry point (one tap straight to machines). */}
          {isReviewer ? (
            <Card accessibilityLabel={reviewCount != null ? `Review queue, ${reviewCount} awaiting your decision` : 'Review queue'}
              onPress={() => router.push('/(tabs)/pending')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48 }}>
              <IconTile name="shieldCheck" size={44} iconSize={22} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontWeight: '800', letterSpacing: -0.2 }}>Review queue</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>Rejected + under review awaiting your decision</Text>
              </View>
              {reviewCount != null ? (
                <View style={{ flexShrink: 0, backgroundColor: C.primaryTint, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: C.primaryDeep, fontSize: 13, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{reviewCount}</Text>
                </View>
              ) : null}
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontWeight: '800', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.lg, marginBottom: S.sm }}>Production areas</Text>
          {loading && !areas.length ? <><Skeleton height={72} /><Skeleton height={72} /></> :
            areas.length ? <View style={{ gap: S.sm }}>
              {/* Rows of two with flex:1 + stretch: equal-height cards,
                  full area names wrap, odd last card keeps half width
                  via the spacer. */}
              {Array.from({ length: Math.ceil(areas.length / 2) }, (_, r) => areas.slice(r * 2, r * 2 + 2)).map((row, r) => (
                <View key={r} style={{ flexDirection: 'row', gap: S.sm, alignItems: 'stretch' }}>
                  {row.map((a) => {
                    const health = healthFor(a);
                    const machineCount = a.machine_count ?? health?.machineTotal;
                    return (
                      <Pressable key={a.id} accessibilityRole="button" accessibilityLabel={canInspect ? `Browse machines in ${a.name}` : a.name} accessibilityState={{ disabled: !canInspect }} disabled={!canInspect} onPress={() => router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } })} style={{ flex: 1, minHeight: 48 }}>
                        <Card style={{ flex: 1, minHeight: 148 }}><IconTile name="factory" size={44} iconSize={22} />
                          <Text style={{ color: C.text, fontWeight: '800', fontSize: 15, lineHeight: 19, letterSpacing: -0.2, marginTop: 10, flex: 1 }} numberOfLines={3}>{a.name}</Text>
                          <Text style={{ color: C.muted, marginTop: 4 }}>{machineCount != null ? `${machineCount} machines` : a.code || ''}</Text>
                          {health ? <>
                            <View accessible accessibilityLabel={`Machine health: ${health.approved} approved, ${health.pending} pending, ${health.rejected} rejected`}
                              style={{ flexDirection: 'row', height: 6, borderRadius: 3, overflow: 'hidden', backgroundColor: C.card2, marginTop: 10 }}>
                              {health.approved ? <View style={{ flex: health.approved, backgroundColor: C.ok }} /> : null}
                              {health.pending ? <View style={{ flex: health.pending, backgroundColor: C.amber }} /> : null}
                              {health.rejected ? <View style={{ flex: health.rejected, backgroundColor: C.ng }} /> : null}
                              {health.rest ? <View style={{ flex: health.rest, backgroundColor: 'transparent' }} /> : null}
                            </View>
                            <View style={{ flexDirection: 'row', gap: 10, marginTop: 7 }}>
                              {([['ok', health.approved], ['amber', health.pending], ['ng', health.rejected]] as const).map(([tone, n]) => (
                                <View key={tone} style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
                                  <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C[tone] }} />
                                  <Text style={{ color: C.muted, fontSize: 12, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{n}</Text>
                                </View>
                              ))}
                            </View>
                          </> : null}
                        </Card>
                      </Pressable>);
                  })}
                  {row.length === 1 ? <View style={{ flex: 1 }} /> : null}
                </View>))}
            </View> : <EmptyState icon="factory" title="No areas loaded" hint="Connect to the server or check server URL in Settings." actionTitle="Retry" onAction={load} />}
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontWeight: '800', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.lg, marginBottom: S.sm }}>Recent inspections</Text>
          {loading && !items.length ? <><Skeleton /><Skeleton /></> : null}
        </>}
        ListEmptyComponent={!loading ? <EmptyState icon="clipboard" title="No inspections yet" hint={canInspect ? 'Scan a machine QR to start your first FPA.' : 'Inspections created by Inspector / QE / QM will appear here.'} actionTitle={canInspect ? 'Scan Machine QR' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} /> : null}
        renderItem={({ item }) => (
          <Card accessibilityLabel={`Open inspection ${item.inspection_number || item.id.slice(0, 8)}, status ${item.status}`} onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48 }}>
            <IconTile name="clipboard" size={44} iconSize={22} />
            <View style={{ flex: 1, minWidth: 0 }}>
              {/* Zero truncation: ID wraps beside a flexShrink:0 pill. */}
              <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: S.sm }}>
                <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'], flex: 1 }}>{item.inspection_number || item.id.slice(0, 8)}</Text>
                <View style={{ flexShrink: 0 }}><StatusPill status={item.status} /></View>
              </View>
              <Text style={{ color: C.muted, marginTop: 3, lineHeight: 19 }}>{[item.machine?.code || item.machine?.name || item.machine_name, item.batch_lot ? `Lot ${item.batch_lot}` : '', item.created_at ? formatDateIST(item.created_at) : ''].filter(Boolean).join(' · ')}</Text>
            </View>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Card>
        )}
      />
    </Screen>
  );
}
