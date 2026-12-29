/** Screen 5 — FPA Hub (Obsidian Lime): title + real today ring count,
 * 5 circular filter orbs (lime active, the single filter row), lime hero for the latest real inspection matching the
 * filter with a 2x2 white bento. Real data only — checkpoint stats and
 * bento cells render only when the payload actually carries them. */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import Svg, { Circle } from 'react-native-svg';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Area, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, OfflineBanner, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon, IconName, areaIcon } from '../../src/components/icons';
import { C, FONT, R, S, statusLabel } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { pendingCount } from '../../src/lib/outbox';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST, formatDateShortIST } from '../../src/lib/dates';
import { formatDateWithYearIST, formatRoles, greetingDisplayName, greetingIST } from '../../src/lib/format';
import { canInspectIqc, canReceiveGrn, canViewSqmReports, canViewChangeover, canViewNcr, canViewPatrol, canViewReviewQueue, isAdminOnly } from '../../src/lib/roles';
import { KEYS, getJSON, setJSON } from '../../src/lib/storage';
import { cleanMachineName, compactDraftLabel, draftLabel } from '../../src/lib/draftLabel';
import { useTheme } from '../../src/lib/themeContext';

interface ShopFloorArea {
  area_code?: string; area_name?: string; machine_total?: number;
  machine_status_counts?: Record<string, number>;
}

const norm = (v?: string | null) => (v ?? '').trim().toUpperCase();

const ORBS: { value: string; label: string; icon: IconName }[] = [
  { value: 'ALL', label: 'All', icon: 'dashboard' },
  { value: 'APPROVED', label: 'Approved', icon: 'checkCircle' },
  { value: 'UNDER_REVIEW', label: 'In Review', icon: 'clock' },
  { value: 'REJECTED', label: 'Rejected', icon: 'xCircle' },
  { value: 'DRAFT', label: 'Draft', icon: 'clipboard' },
];

const DONE_STATUSES = new Set(['APPROVED', 'REJECTED', 'UNDER_REVIEW']);
const REVIEW_STATUSES = new Set(['UNDER_REVIEW', 'SUBMITTED', 'PENDING']);
const keyExtractor = (i: Inspection) => i.id;

/** Recent-inspection row. Memoized so secondary-feed arrivals
 * (reviewCount / shopFloor / loading) do not re-render every row when
 * `rest` and `renderItem` are stable. Subscribes to the theme context
 * because the live C palette is mutated in place on a mode switch —
 * without it a memoized row would keep the previous theme's colours. */
const RecentRow = React.memo(function RecentRow({ item, onOpen }: { item: Inspection; onOpen: (id: string) => void }) {
  useTheme();
  const title = item.inspection_number || compactDraftLabel(item as any);
  const meta = [item.machine?.code || cleanMachineName(item.machine?.name || item.machine_name), item.batch_lot || ''].filter(Boolean).join(' · ');
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Open inspection ${title}, status ${statusLabel(item.status)}`}
      onPress={() => onOpen(item.id)}
      style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.92 : 1 })}>
      <View style={{ marginBottom: S.sm, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: 12, minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
        <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Icon name={areaIcon({ code: item.machine?.code, name: item.area_name })} size={18} color={C.neutralIcon} />
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
            <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.text, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'], flex: 1, lineHeight: 18, includeFontPadding: false }}>{title}</Text>
            <View style={{ flexShrink: 0 }}><StatusPill status={item.status} /></View>
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginTop: 2 }}>
            <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1, lineHeight: 17, includeFontPadding: false }}>{meta}</Text>
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', fontVariant: ['tabular-nums'], flexShrink: 0, includeFontPadding: false }}>{formatDateShortIST(item.created_at)}</Text>
          </View>
        </View>
        <Icon name="chevronRight" size={15} color={C.faint} />
      </View>
    </Pressable>);
});

export default function Home() {
  const { user, outbox, drafts, isReviewer, canInspect, online, setOnline } = useApp(); const { mode: themeMode } = useTheme(); const queueView = canViewReviewQueue(user); const router = useRouter(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<Inspection[]>([]); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [offline, setOffline] = useState(false);
  const [filter, setFilter] = useState('ALL');
  // Real review-queue count (reviewers only); null = unknown / fetch
  // failed, in which case the badge is omitted rather than guessed.
  const [reviewCount, setReviewCount] = useState<string | null>(null);
  const [shopFloor, setShopFloor] = useState<ShopFloorArea[] | null>(null);
  // Patrol due/missed counts (Phase 4); null = unknown, badge omitted.
  const [patrolDue, setPatrolDue] = useState<{ due: number; missed: number } | null>(null);
  const inFlight = useRef<{ queueView: boolean; promise: Promise<void> } | null>(null);
  const load = useCallback(() => {
    // Focus + pull-to-refresh can race: share one in-flight load instead
    // of firing the same four requests twice. Keyed by queueView so a
    // role change never reuses a load started for the previous role.
    if (inFlight.current?.queueView === queueView) return inFlight.current.promise;
    const promise = (async () => {
    setLoading(true); setError('');
    // Secondary, best-effort feeds: failures omit their UI, never block
    // or error the Home screen itself.
    if (queueView) {
      api<any>('/reviews/queue')
        .then((d) => {
          const n = Array.isArray(d?.data) ? d.data.length : Array.isArray(d) ? d.length : null;
          const total = typeof d?.total === 'number' ? d.total : null;
          setReviewCount(total != null ? `${total}` : n == null ? null : d?.has_more ? `${n}+ shown` : `${n}`);
        })
        .catch(() => setReviewCount(null));
    } else setReviewCount(null);
    if (canViewPatrol(user)) {
      api<any>('/patrol/my-due')
        .then((d) => setPatrolDue(typeof d?.due_count === 'number'
          ? { due: d.due_count, missed: d.missed_count ?? 0 } : null))
        .catch(() => setPatrolDue(null));
    } else setPatrolDue(null);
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
    })();
    inFlight.current = { queueView, promise };
    // Clear only our own entry so the next focus/refresh refetches.
    const clear = () => { if (inFlight.current?.promise === promise) inFlight.current = null; };
    void promise.then(clear, clear);
    return promise;
  }, [queueView, setOnline, user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Derived data is memoized on its real inputs: secondary feeds
  // (reviewCount/shopFloor) and loading toggles re-render Home several
  // times per focus, and none of them should recompute these or hand
  // FlatList a fresh `rest` array (which re-rendered every row).
  const { today, doneToday } = useMemo(() => {
    const todayStr = formatDateIST(Date.now()); // IST calendar day, computed once
    const t: Inspection[] = []; let done = 0;
    for (const i of items) {
      if (i.created_at && formatDateIST(i.created_at) === todayStr) {
        t.push(i);
        if (DONE_STATUSES.has(i.status)) done += 1;
      }
    }
    return { today: t, doneToday: done };
  }, [items]);
  const queued = useMemo(() => pendingCount(outbox), [outbox]);
  const isOffline = offline || !online;
  const roleLabel = useMemo(() => formatRoles(user?.roles ?? []) || 'Role not assigned — contact Admin', [user]);
  const { filtered, hero, rest } = useMemo(() => {
    const f = filter === 'ALL' ? items : items.filter((i) => filter === 'UNDER_REVIEW'
      ? REVIEW_STATUSES.has(norm(i.status)) : norm(i.status) === filter);
    return { filtered: f, hero: f[0] ?? null, rest: f.slice(1, 10) };
  }, [items, filter]);
  // Area health keyed by area id. Shop-floor rows are indexed once by
  // normalised code/name (first index wins, matching the previous
  // linear find's first-match-by-either-key semantics) instead of a
  // find + norm() scan per area on every render.
  const healthByArea = useMemo(() => {
    const byCode = new Map<string, number>(); const byName = new Map<string, number>();
    (shopFloor ?? []).forEach((sf, idx) => {
      const code = norm(sf.area_code); if (!byCode.has(code)) byCode.set(code, idx);
      const name = norm(sf.area_name); if (!byName.has(name)) byName.set(name, idx);
    });
    const out = new Map<string, { approved: number; pending: number; rejected: number; rest: number; machineTotal?: number } | null>();
    for (const a of areas) {
      const codeIdx = a.code ? byCode.get(norm(a.code)) : undefined;
      const nameIdx = byName.get(norm(a.name));
      const idx = codeIdx == null ? nameIdx : nameIdx == null ? codeIdx : Math.min(codeIdx, nameIdx);
      const match = idx == null ? undefined : (shopFloor ?? [])[idx];
      if (!match?.machine_status_counts) { out.set(a.id, null); continue; }
      const c = match.machine_status_counts;
      const approved = c.APPROVED ?? 0;
      const pending = (c.PENDING ?? 0) + (c.UNDER_REVIEW ?? 0) + (c.UNDER_INSPECTION ?? 0);
      const rejected = c.REJECTED ?? 0;
      const total = match.machine_total ?? a.machine_count ?? (approved + pending + rejected);
      out.set(a.id, !total || approved + pending + rejected === 0 ? null
        : { approved, pending, rejected, rest: Math.max(0, total - approved - pending - rejected), machineTotal: match.machine_total });
    }
    return out;
  }, [areas, shopFloor]);
  const areaRows = useMemo(
    () => Array.from({ length: Math.ceil(areas.length / 2) }, (_, r) => areas.slice(r * 2, r * 2 + 2)),
    [areas]);
  const strip: { label: string; value: number }[] = useMemo(() => [
    { label: 'Started', value: today.length },
    { label: 'Done', value: doneToday },
    { label: queued ? `Drafts · ${queued} to sync` : 'Drafts offline', value: drafts.length },
  ], [today.length, doneToday, queued, drafts.length]);
  // Hero checkpoint stats + bento: real payload fields only. The list
  // endpoint returns checkpoints/photos empty, so stats are omitted
  // rather than invented (no fake 20/19/1). themeMode is a dependency
  // because the bento/stats embed live-palette colours.
  const { heroStats, heroMachine, heroTitle, bentoRows } = useMemo(() => {
    const heroRows: any[] = hero ? [...(hero.checkpoints ?? []), ...(hero.results ?? [])] : [];
    let ok = 0; let ng = 0;
    for (const r of heroRows) {
      const v = r?.result_value || r?.verdict;
      if (v === 'OK') ok += 1; else if (v === 'NG') ng += 1;
    }
    const stats = heroRows.length ? [
      { label: 'Checkpoints', value: heroRows.length, color: C.onPrimary },
      { label: 'OK Passed', value: ok, color: C.onPrimary },
      { label: 'NG Found', value: ng, color: '#9E1B22' }, // dark red on lime hero (both themes)
    ] : null;
    const heroMachine = hero ? cleanMachineName(hero.machine?.code || hero.machine?.name || hero.machine_name || '') : '';
    // "Firewall Inspection" -> "Firewall" when paired with a machine code.
    const shortArea = (hero?.area_name ?? '').replace(/\s+inspection\s*$/i, '').trim();
    const heroTitle = heroMachine && shortArea ? `${heroMachine} · ${shortArea}` : heroMachine || shortArea || 'Latest inspection';
    const bento: { icon: IconName; iconColor: string; label: string; value: string }[] = hero ? [
      {
        icon: (norm(hero.status) === 'APPROVED' ? 'checkCircle' : norm(hero.status) === 'REJECTED' ? 'xCircle' : norm(hero.status) === 'DRAFT' ? 'clipboard' : 'clock') as IconName,
        iconColor: norm(hero.status) === 'APPROVED' ? C.ok : norm(hero.status) === 'REJECTED' ? C.ng : norm(hero.status) === 'DRAFT' ? C.onNestedMuted : '#B45309', // dark amber icon on nested-white bento (both themes)
        label: 'Status', value: statusLabel(hero.status),
      },
      ...(heroMachine ? [{ icon: 'machine' as IconName, iconColor: C.onNested, label: 'Machine', value: heroMachine }] : []),
      ...(hero.area_name
        ? [{ icon: areaIcon({ name: hero.area_name, code: heroMachine }), iconColor: C.onNested, label: 'Area', value: shortArea }]
        : hero.batch_lot ? [{ icon: 'part' as IconName, iconColor: C.onNested, label: 'Batch lot', value: hero.batch_lot }] : []),
      ...(hero.created_at
        ? [{ icon: 'calendar' as IconName, iconColor: C.onNested, label: 'Date', value: formatDateWithYearIST(hero.created_at) }]
        : hero.inspector?.full_name || hero.inspector_name
          ? [{ icon: 'profile' as IconName, iconColor: C.onNested, label: 'Inspector', value: hero.inspector?.full_name || hero.inspector_name || '' }] : []),
    ].slice(0, 4) : [];
    return {
      heroStats: stats, heroMachine, heroTitle,
      bentoRows: Array.from({ length: Math.ceil(bento.length / 2) }, (_, r) => bento.slice(r * 2, r * 2 + 2)),
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- themeMode busts colour-bearing memo on palette swap
  }, [hero, themeMode]);
  const openInspection = useCallback((id: string) => router.push({ pathname: '/detail/[id]', params: { id } }), [router]);
  const renderItem = useCallback(({ item }: { item: Inspection }) => <RecentRow item={item} onOpen={openInspection} />, [openInspection]);
  const contentContainerStyle = useMemo(() => ({ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const }), [insets.top, tabBarInset]);
  const refreshControl = useMemo(
    () => <RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- themeMode busts tint colour on palette swap
    [loading, load, themeMode]);
  const ringR = 24; const ringCirc = 2 * Math.PI * ringR;
  const ringPct = today.length ? Math.min(1, doneToday / today.length) : 0;
  return (
    <Screen>
      <OfflineBanner queued={queued} />
      <FlatList
        data={rest} keyExtractor={keyExtractor}
        refreshControl={refreshControl}
        contentContainerStyle={contentContainerStyle}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.md }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>FPA Hub</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 3 }}>
                <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>
                  {greetingIST()}, {greetingDisplayName(user?.full_name, user?.username, roleLabel)}
                </Text>
                <View accessible accessibilityLabel={isOffline ? 'Offline' : 'Live'}
                  style={{ flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 0, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                  <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: isOffline ? C.amber : C.ok }} />
                  <Text style={{ color: isOffline ? C.amberDark : C.okDark, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{isOffline ? 'Offline' : 'Live'}</Text>
                </View>
              </View>
            </View>
            <View accessible accessibilityLabel={`${doneToday} of ${today.length} inspections completed today`}
              style={{ width: 58, height: 58, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <Svg width={58} height={58} style={{ position: 'absolute', transform: [{ rotate: '-90deg' }] }}>
                <Circle cx={29} cy={29} r={ringR} stroke={C.card2} strokeWidth={4.2} fill="none" />
                <Circle cx={29} cy={29} r={ringR} stroke={C.ok} strokeWidth={4.2} fill="none" strokeLinecap="round"
                  strokeDasharray={`${ringCirc}`} strokeDashoffset={ringCirc * (1 - ringPct)} />
              </Svg>
              <Text maxFontSizeMultiplier={1.2} style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'], lineHeight: 14 }}>{doneToday}/{today.length}</Text>
              <Text maxFontSizeMultiplier={1.2} style={{ color: C.muted, fontSize: 7.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4, lineHeight: 9 }}>TODAY</Text>
            </View>
          </View>
          {/* 5 circular filter orbs — lime active, charcoal inactive. */}
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginBottom: S.sm }}>
            {ORBS.map((o) => {
              const selected = filter === o.value;
              return (
                <Pressable key={o.value} accessibilityRole="button" accessibilityLabel={`Filter ${o.label}`}
                  accessibilityState={{ selected }} onPress={() => setFilter(o.value)}
                  style={({ pressed }) => ({ minHeight: 48, alignItems: 'center', gap: 5, opacity: pressed ? 0.85 : 1 })}>
                  <View style={{ width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center', backgroundColor: selected ? C.primary : C.card, borderWidth: 1, borderColor: selected ? C.primary : C.border }}>
                    <Icon name={o.icon} size={24} color={selected ? C.onPrimary : C.muted} />
                  </View>
                  <Text maxFontSizeMultiplier={1.2} style={{ color: selected ? C.text : C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{o.label}</Text>
                </Pressable>);
            })}
          </View>
          {offline ? <Card style={{ marginBottom: S.md, borderColor: C.amber, backgroundColor: C.card, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}><Icon name="wifiOff" size={20} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>Offline — showing cached areas. Drafts save locally and sync later.</Text></Card> : null}
          {error ? <View style={{ marginBottom: S.md }}><ErrorBox message={error} onRetry={load} /></View> : null}
          {loading && !hero ? <Skeleton height={190} /> : hero ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={`Open latest inspection ${hero.inspection_number || draftLabel(hero as any)}, status ${statusLabel(hero.status)}`}
              onPress={() => router.push({ pathname: '/detail/[id]', params: { id: hero.id } })}
              style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.94 : 1 })}>
              <View style={{ backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 14, paddingHorizontal: S.md }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
                      <Text numberOfLines={1} style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], flexShrink: 1 }}>{hero.inspection_number || 'Latest inspection'}</Text>
                      <View style={{ backgroundColor: C.obsidian, borderRadius: 999, paddingHorizontal: 7, paddingVertical: 2, flexShrink: 0 }}>
                        <Text style={{ color: C.primary, fontSize: 9, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.6, includeFontPadding: false }}>{statusLabel(hero.status).toUpperCase()}</Text>
                      </View>
                    </View>
                    <Text style={{ color: C.onPrimary, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 24, marginTop: 3 }} numberOfLines={1} ellipsizeMode="tail">
                      {heroTitle}
                    </Text>
                  </View>
                  <View style={{ width: 38, height: 38, borderRadius: 19, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <Icon name="arrowRight" size={18} color={C.lime} />
                  </View>
                </View>
                {heroStats ? (
                  <View style={{ flexDirection: 'row', gap: S.lg, marginTop: 12 }}>
                    {heroStats.map((s) => (
                      <View key={s.label}>
                        <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{s.label}</Text>
                        <Text style={{ color: s.color, fontSize: 21, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'], marginTop: 1 }}>{s.value}</Text>
                      </View>))}
                  </View>) : null}
                {/* 2x2 white bento — real fields only. */}
                <View style={{ gap: 8, marginTop: 10 }}>
                  {bentoRows.map((row, r) => (
                    <View key={r} style={{ flexDirection: 'row', gap: 8, alignItems: 'stretch' }}>
                      {row.map((cell) => (
                        <View key={cell.label} style={{ flex: 1, backgroundColor: C.nested, borderRadius: 16, paddingVertical: 10, paddingHorizontal: 11, minHeight: 64 }}>
                          <Icon name={cell.icon} size={19} color={cell.iconColor} />
                          <Text style={{ color: C.onNested, fontSize: 15, fontFamily: FONT.heading, fontWeight: '700', marginTop: 5, lineHeight: 18 }} numberOfLines={1}>{cell.value}</Text>
                          <Text style={{ color: C.onNestedMuted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 1 }}>{cell.label}</Text>
                        </View>))}
                      {row.length === 1 ? <View style={{ flex: 1 }} /> : null}
                    </View>))}
                </View>
              </View>
            </Pressable>) : null}
          {canInspect ? <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR" onPress={() => router.push('/(tabs)/scan')}
            style={({ pressed }) => ({ marginTop: S.md, minHeight: 60, borderRadius: 999, backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, flexDirection: 'row', alignItems: 'center', gap: 10, paddingLeft: 20, paddingRight: 8, opacity: pressed ? 0.9 : 1 })}>
            <Icon name="qr" size={24} color={C.onNested} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.onNested, fontSize: 16.5, fontFamily: FONT.semibold, fontWeight: '600' }}>Scan Machine QR</Text>
              <Text style={{ color: C.onNestedMuted, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600' }}>Start a new FPA inspection</Text>
            </View>
            <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
              <Icon name="arrowRight" size={19} color={C.white} />
            </View>
          </Pressable> : <Card style={{ marginTop: S.md, backgroundColor: C.card, borderColor: C.border }}><Text style={{ color: C.muted, lineHeight: 20 }}>{isAdminOnly(user) ? 'Administrator account: user & system management is on the web portal. Inspection creation is for Inspector / QE / QM, and review is QE / QM only.' : 'Inspection creation is not enabled for your account. Creation is for Inspector / QE / QM with create permission; review is QE / QM only.'}</Text></Card>}
          {queueView ? (
            <Card accessibilityLabel={reviewCount != null ? `Review queue, ${reviewCount} ${isReviewer ? 'awaiting your decision' : 'awaiting QE/QM decision (read-only)'}` : 'Review queue'}
              onPress={() => router.push('/(tabs)/pending')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="review" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2 }}>Review queue</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>{isReviewer ? 'Rejected + under review awaiting your decision' : 'Read-only — awaiting QE/QM decision'}</Text>
              </View>
              {reviewCount != null ? (
                <View style={{ flexShrink: 0, backgroundColor: reviewCount ? C.amberBg : C.surfaceMuted, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: reviewCount ? C.amberDark : C.muted, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{reviewCount}</Text>
                </View>
              ) : null}
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewNcr(user) ? (
            <Card accessibilityLabel="NCR CAPA actions"
              onPress={() => router.push('/ncr')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="clipboard" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>NCR / CAPA actions</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>My assigned actions · photo proof · offline-safe</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewPatrol(user) ? (
            <Card accessibilityLabel={patrolDue != null ? `Patrol inspection, ${patrolDue.due} due, ${patrolDue.missed} missed` : 'Patrol inspection'}
              onPress={() => router.push('/patrol')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="clock" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Patrol inspection</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{patrolDue != null ? `${patrolDue.due} patrols due${patrolDue.missed ? ` · ${patrolDue.missed} missed` : ''}` : '2-hourly checks on running machines'}</Text>
              </View>
              {patrolDue != null && patrolDue.due > 0 ? (
                <View style={{ flexShrink: 0, backgroundColor: C.amberBg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: C.amberDark, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{patrolDue.due}</Text>
                </View>
              ) : null}
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewChangeover(user) ? (
            <Card accessibilityLabel="Changeover clearance"
              onPress={() => router.push('/changeover')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="change4m" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Changeover clearance</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Anti-mix barcode guard · four-eyes sign-off</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canReceiveGrn(user) ? (
            <Card accessibilityLabel="Receive GRN material"
              onPress={() => router.push('/grn-receive')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="part" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Receive GRN</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Supplier material · lot pending IQC</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canInspectIqc(user) ? (
            <Card accessibilityLabel="Incoming inspection IQC"
              onPress={() => router.push('/iqc')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="checkCircle" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Incoming IQC</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Scan lot QR · checklist · verdict</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewSqmReports(user) ? (
            <Card accessibilityLabel="Supplier scorecard and SCARs"
              onPress={() => router.push('/supplier-scorecard')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="analytics" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Supplier scorecard</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Tier · PPM · open SCARs</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, marginTop: S.md }}>TODAY</Text>
          <Pressable accessibilityRole="button" accessibilityLabel={`View drafts and sync. ${today.length} started today, ${doneToday} done, ${drafts.length} drafts on this device, ${queued} pending sync`}
            onPress={() => router.push('/offline-drafts')}
            style={({ pressed }) => ({ marginTop: S.sm, minHeight: 48, opacity: pressed ? 0.88 : 1 })}>
            <View style={{ flexDirection: 'row', backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, paddingVertical: 12, paddingHorizontal: S.md }}>
              {strip.map((s, idx) => (
                <View key={s.label} style={{ flex: 1, alignItems: idx === 0 ? 'flex-start' : idx === strip.length - 1 ? 'flex-end' : 'center', borderLeftWidth: idx ? 1 : 0, borderLeftColor: C.border }}>
                  <Text style={{ color: C.text, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{s.value}</Text>
                  <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 1, textAlign: idx === 0 ? 'left' : idx === strip.length - 1 ? 'right' : 'center' }}>{s.label}</Text>
                </View>
              ))}
            </View>
          </Pressable>
          {canInspectIqc(user) ? (
            <Card accessibilityLabel="Incoming inspection IQC"
              onPress={() => router.push('/iqc')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="checkCircle" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Incoming IQC</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Scan lot QR · checklist · verdict</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.lg, marginBottom: S.sm }}>Production areas</Text>
          {loading && !areas.length ? <><Skeleton height={72} /><Skeleton height={72} /></> :
            areas.length ? <View style={{ gap: S.sm }}>
              {/* Rows of two with flex:1 + stretch: equal-height cards,
                  full area names wrap, odd last card keeps half width
                  via the spacer. */}
              {areaRows.map((row, r) => (
                <View key={r} style={{ flexDirection: 'row', gap: S.sm, alignItems: 'stretch' }}>
                  {row.map((a) => {
                    const health = healthByArea.get(a.id) ?? null;
                    const machineCount = a.machine_count ?? health?.machineTotal;
                    return (
                      <Pressable key={a.id} accessibilityRole="button" accessibilityLabel={canInspect ? `Browse machines in ${a.name}` : a.name} accessibilityState={{ disabled: !canInspect }} disabled={!canInspect} onPress={() => router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } })} style={{ flex: 1, minHeight: 48 }}>
                        <Card style={{ flex: 1, minHeight: 148, backgroundColor: C.card, borderColor: C.border }}>
                          <IconTile name={areaIcon(a)} size={40} iconSize={20} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
                          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, lineHeight: 19, letterSpacing: -0.2, marginTop: 10, flex: 1 }} numberOfLines={3}>{a.name}</Text>
                          <Text style={{ color: C.muted, marginTop: 4 }}>{machineCount != null ? `${machineCount} machines` : a.code || ''}</Text>
                          {health ? <>
                            <View accessible accessibilityLabel={`Machine health: ${health.approved} approved, ${health.pending} pending, ${health.rejected} rejected`}
                              style={{ flexDirection: 'row', height: 6, borderRadius: 3, overflow: 'hidden', backgroundColor: C.card2, marginTop: 10 }}>
                              {health.approved ? <View style={{ flex: health.approved, backgroundColor: C.ok }} /> : null}
                              {health.pending ? <View style={{ flex: health.pending, backgroundColor: C.amber }} /> : null}
                              {health.rejected ? <View style={{ flex: health.rejected, backgroundColor: C.ng }} /> : null}
                              {health.rest ? <View style={{ flex: health.rest, backgroundColor: 'transparent' }} /> : null}
                            </View>
                            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 7 }}>
                              {([['ok', 'Approved', health.approved], ['amber', 'Pending', health.pending], ['ng', 'Rejected', health.rejected]] as const).map(([tone, label, n]) => (
                                <View key={tone} style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
                                  <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C[tone] }} />
                                  <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{label} {n}</Text>
                                </View>
                              ))}
                            </View>
                          </> : null}
                        </Card>
                      </Pressable>);
                  })}
                  {row.length === 1 ? <View style={{ flex: 1 }} /> : null}
                </View>))}
            </View> : error ? null : <EmptyState icon="area" title="No areas loaded" hint="Connect to the server or check server URL in Settings." actionTitle="Retry" onAction={load} />}
          {/* Clearance so the last area row is never under the tab pill
              when Recent is empty/short. */}
          <View style={{ height: 8 }} />
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginTop: S.lg, marginBottom: S.sm }}>
            {canInspectIqc(user) ? (
            <Card accessibilityLabel="Incoming inspection IQC"
              onPress={() => router.push('/iqc')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="checkCircle" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>Incoming IQC</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>Scan lot QR · checklist · verdict</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', flex: 1 }}>Recent inspections</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="See all inspections in History" hitSlop={8}
              onPress={() => router.push('/(tabs)/history')}
              style={({ pressed }) => ({ minHeight: 32, paddingHorizontal: 12, borderRadius: 999, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.8 : 1 })}>
              <Text style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>See all ›</Text>
            </Pressable>
          </View>
          {loading && !items.length ? <><Skeleton /><Skeleton /></> : null}
        </>}
        ListEmptyComponent={!loading && !hero && !error ? (items.length
          ? <EmptyState icon="inspections" title={`No ${ORBS.find((o) => o.value === filter)?.label ?? ''} inspections`} hint="Try another filter above." actionTitle="Show all" onAction={() => setFilter('ALL')} />
          : <EmptyState icon="inspections" title="No inspections yet" hint={canInspect ? 'Scan a machine QR to start your first FPA.' : 'Inspections created by Inspector / QE / QM will appear here.'} actionTitle={canInspect ? 'Scan Machine QR' : undefined} onAction={canInspect ? () => router.push('/(tabs)/scan') : undefined} />) : null}
        ListFooterComponent={filtered.length > rest.length ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 10, marginTop: 2 }}>
            <Text style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1, lineHeight: 17 }}>
              Showing latest {rest.length} of {filtered.length} loaded inspections
            </Text>
            <Pressable accessibilityRole="button" accessibilityLabel="Open History" hitSlop={8}
              onPress={() => router.push('/(tabs)/history')}
              style={({ pressed }) => ({ minHeight: 32, paddingHorizontal: 14, borderRadius: 999, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.85 : 1 })}>
              <Text style={{ color: C.bg, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>History ›</Text>
            </Pressable>
          </View>
        ) : null}
        renderItem={renderItem}
      />
    </Screen>
  );
}
