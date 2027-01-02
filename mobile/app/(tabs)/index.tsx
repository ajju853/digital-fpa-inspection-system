/** Screen 5 — FPA Hub (Obsidian Lime): title + real today ring count,
 * 5 circular filter orbs (lime active, the single filter row), status-honest
 * Obsidian hero for the latest real inspection matching the filter.
 * Real data only — meta cells render only when the payload carries them,
 * and never duplicate the status/machine/area already in the header. */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import Svg, { Circle } from 'react-native-svg';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Area, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, OfflineBanner, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon, IconName, areaIcon } from '../../src/components/icons';
import { C, FONT, R, S } from '../../src/theme';
import { statusLabelI18n } from '../../src/i18n';
import type { TranslationKey, Translator } from '../../src/i18n';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { pendingCount } from '../../src/lib/outbox';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST, formatDateShortIST } from '../../src/lib/dates';
import { formatDateWithYearIST, formatRoles, greetingDisplayName, greetingIST } from '../../src/lib/format';
import { can, canInspectIqc, canReceiveGrn, canViewContainment, canViewSqmReports, canViewCopq, canViewChangeover, canViewNcr, canViewPatrol, canViewReviewQueue, isAdminOnly } from '../../src/lib/roles';
import { KEYS, getJSON, setJSON } from '../../src/lib/storage';
import { cleanMachineName, compactDraftLabel, draftLabel } from '../../src/lib/draftLabel';
import { useTheme } from '../../src/lib/themeContext';
import { CopilotEntry } from '../../src/ai/CopilotSheet';

interface ShopFloorArea {
  area_code?: string; area_name?: string; machine_total?: number;
  machine_status_counts?: Record<string, number>;
}

const norm = (v?: string | null) => (v ?? '').trim().toUpperCase();

const ORBS: { value: string; labelKey: TranslationKey; icon: IconName }[] = [
  { value: 'ALL', labelKey: 'shared.all', icon: 'dashboard' },
  { value: 'APPROVED', labelKey: 'status.APPROVED', icon: 'checkCircle' },
  { value: 'UNDER_REVIEW', labelKey: 'home.filterInReview', icon: 'clock' },
  { value: 'REJECTED', labelKey: 'status.REJECTED', icon: 'xCircle' },
  { value: 'DRAFT', labelKey: 'status.DRAFT', icon: 'clipboard' },
];

const DONE_STATUSES = new Set(['APPROVED', 'REJECTED', 'UNDER_REVIEW']);
const REVIEW_STATUSES = new Set(['UNDER_REVIEW', 'SUBMITTED', 'PENDING']);
const keyExtractor = (i: Inspection) => i.id;

/** Recent-inspection row. Memoized so secondary-feed arrivals
 * (reviewCount / shopFloor / loading) do not re-render every row when
 * `rest` and `renderItem` are stable. Subscribes to the theme context
 * because the live C palette is mutated in place on a mode switch —
 * without it a memoized row would keep the previous theme's colours. */
const RecentRow = React.memo(function RecentRow({ item, onOpen, t, lang }: { item: Inspection; onOpen: (id: string) => void; t: Translator; lang: 'en' | 'hi' | 'mr' }) {
  useTheme();
  const title = item.inspection_number || compactDraftLabel(item as any);
  const meta = [item.machine?.code || cleanMachineName(item.machine?.name || item.machine_name), item.batch_lot || ''].filter(Boolean).join(' · ');
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={t('home.openInspectionA11y', { title, status: statusLabelI18n(lang, item.status) })}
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
  const { user, outbox, drafts, isReviewer, canInspect, online, setOnline, t, lang } = useApp(); const { mode: themeMode } = useTheme(); const queueView = canViewReviewQueue(user); const canReadInspections = can(user, 'inspections:read'); const canReadMachines = can(user, 'machines:read'); const router = useRouter(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<Inspection[]>([]); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [offline, setOffline] = useState(false);
  const [filter, setFilter] = useState('ALL');
  // Real review-queue count (reviewers only); null = unknown / fetch
  // failed, in which case the badge is omitted rather than guessed.
  const [reviewCount, setReviewCount] = useState<string | null>(null);
  const [shopFloor, setShopFloor] = useState<ShopFloorArea[] | null>(null);
  // Patrol due/missed counts (Phase 4); null = unknown, badge omitted.
  const [patrolDue, setPatrolDue] = useState<{ due: number; missed: number } | null>(null);
  const inFlight = useRef<{ key: string; promise: Promise<void> } | null>(null);
  const load = useCallback(() => {
    // Focus + pull-to-refresh can race: share one in-flight load instead
    // of firing the same four requests twice. Keyed by queueView +
    // inspections:read so a role change never reuses a load started for
    // the previous role (e.g. Store Receiver has no inspections:read).
    const flightKey = `${queueView}:${canReadInspections}`;
    if (inFlight.current?.key === flightKey) return inFlight.current.promise;
    const promise = (async () => {
    setLoading(true); setError('');
    // Secondary, best-effort feeds: failures omit their UI, never block
    // or error the Home screen itself.
    if (queueView) {
      api<any>('/reviews/queue')
        .then((d) => {
          const n = Array.isArray(d?.data) ? d.data.length : Array.isArray(d) ? d.length : null;
          const total = typeof d?.total === 'number' ? d.total : null;
          setReviewCount(total != null ? `${total}` : n == null ? null : d?.has_more ? t('home.reviewCountShown', { count: n }) : `${n}`);
        })
        .catch(() => setReviewCount(null));
    } else setReviewCount(null);
    if (canViewPatrol(user)) {
      api<any>('/patrol/my-due')
        .then((d) => setPatrolDue(typeof d?.due_count === 'number'
          ? { due: d.due_count, missed: d.missed_count ?? 0 } : null))
        .catch(() => setPatrolDue(null));
    } else setPatrolDue(null);
    if (canReadInspections) {
      api<any>('/dashboard/shop-floor')
        .then((d) => setShopFloor(Array.isArray(d?.areas) ? d.areas : null))
        .catch(() => setShopFloor(null));
    } else setShopFloor(null);
    try {
      if (!canReadInspections) {
        // Store Receiver (no inspections:read): never call /inspections
        // or shop-floor — backend 403 is correct, UI must not surface it.
        setItems([]); setError('');
        if (canReadMachines) {
          const ars = await api<any>('/production-areas');
          const a: Area[] = ars.data ?? ars ?? []; setAreas(a); setOffline(false); setOnline(true);
          try { await setJSON(KEYS.refCache, { areas: a }); } catch { /* cache best-effort */ }
        } else setAreas([]);
      } else {
        const [insp, ars] = await Promise.all([api<any>('/inspections?limit=50'), api<any>('/production-areas')]);
        setItems(insp.data ?? insp ?? []); const a: Area[] = ars.data ?? ars ?? []; setAreas(a); setOffline(false); setOnline(true);
        try { await setJSON(KEYS.refCache, { areas: a }); }
        catch (e: any) { setError(t('home.areasCacheError', { reason: String(e?.message ?? e) })); }
      }
    } catch (e: any) {
      if (isNetworkError(e)) { setOffline(true); setOnline(false); const cache = await getJSON<any>(KEYS.refCache, {}); setAreas(canReadInspections || canReadMachines ? cache.areas ?? [] : []); }
      else if (canReadInspections) setError(safeErrorMessage(e));
    } finally { setLoading(false); }
    })();
    inFlight.current = { key: flightKey, promise };
    // Clear only our own entry so the next focus/refresh refetches.
    const clear = () => { if (inFlight.current?.promise === promise) inFlight.current = null; };
    void promise.then(clear, clear);
    return promise;
  }, [queueView, canReadInspections, canReadMachines, setOnline, user, t]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Derived data is memoized on its real inputs: secondary feeds
  // (reviewCount/shopFloor) and loading toggles re-render Home several
  // times per focus, and none of them should recompute these or hand
  // FlatList a fresh `rest` array (which re-rendered every row).
  const { today, doneToday } = useMemo(() => {
    const todayStr = formatDateIST(Date.now()); // IST calendar day, computed once
    const todays: Inspection[] = []; let done = 0;
    for (const i of items) {
      if (i.created_at && formatDateIST(i.created_at) === todayStr) {
        todays.push(i);
        if (DONE_STATUSES.has(i.status)) done += 1;
      }
    }
    return { today: todays, doneToday: done };
  }, [items]);
  const queued = useMemo(() => pendingCount(outbox), [outbox]);
  const isOffline = offline || !online;
  const roleLabel = useMemo(() => formatRoles(user?.roles ?? []) || t('home.roleNotAssigned'), [user, t]);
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
    { label: t('home.stripStarted'), value: today.length },
    { label: t('common.done'), value: doneToday },
    { label: queued ? t('home.stripDraftsSync', { count: queued }) : t('home.stripDraftsOffline'), value: drafts.length },
  ], [today.length, doneToday, queued, drafts.length, t]);
  // Hero checkpoint stats + non-redundant meta strip: real payload
  // fields only. The list endpoint returns checkpoints/photos empty, so
  // stats are omitted rather than invented (no fake 20/19/1). The strip
  // NEVER repeats Status/Machine/Area — those are already in the header
  // pill/title. themeMode is a dependency because the status tone embeds
  // live-palette colours.
  const { heroStats, heroMachine, shortArea, heroMeta, heroTone } = useMemo(() => {
    const heroRows: any[] = hero ? [...(hero.checkpoints ?? []), ...(hero.results ?? [])] : [];
    let ok = 0; let ng = 0;
    for (const r of heroRows) {
      const v = r?.result_value || r?.verdict;
      if (v === 'OK') ok += 1; else if (v === 'NG') ng += 1;
    }
    const stats = heroRows.length ? { ok, ng, total: heroRows.length } : null;
    const heroMachine = hero ? cleanMachineName(hero.machine?.code || hero.machine?.name || hero.machine_name || '') : '';
    // "Firewall Inspection" -> "Firewall" when paired with a machine code.
    const shortArea = (hero?.area_name ?? '').replace(/\s+inspection\s*$/i, '').trim();
    const revRaw = (hero?.part?.revision_code ?? '').trim();
    const revLabel = revRaw ? (/^rev\b/i.test(revRaw) ? revRaw : t('home.rev', { rev: revRaw })) : '';
    const partValue = hero?.part?.part_number ?? '';
    const partLabel = revLabel ? t('home.partRevLabel', { rev: revLabel.toUpperCase() }) : t('home.partRev');
    const inspectorValue = hero?.inspector?.full_name || hero?.inspector_name || '';
    const dateValue = hero?.created_at ? formatDateWithYearIST(hero.created_at) : '';
    const meta: { kind: 'part' | 'inspector' | 'date'; label: string; value: string; mono?: boolean }[] = [
      ...(partValue ? [{ kind: 'part' as const, label: partLabel, value: partValue, mono: true }] : []),
      ...(inspectorValue ? [{ kind: 'inspector' as const, label: t('home.inspector'), value: inspectorValue }] : []),
      ...(dateValue ? [{ kind: 'date' as const, label: t('home.dateIst'), value: dateValue, mono: true }] : []),
    ];
    const st = norm(hero?.status);
    const tone = st === 'APPROVED' ? '#4ADE80'
      : st === 'REJECTED' ? '#FF8A80'
      : st === 'UNDER_REVIEW' || st === 'PENDING' || st === 'SUBMITTED' ? '#FBBF24'
      : '#9CA39C'; // DRAFT / CLOSED — calm grey, never lime
    return { heroStats: stats, heroMachine, shortArea, heroMeta: meta, heroTone: tone };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- themeMode busts colour-bearing memo on palette swap
  }, [hero, themeMode, t]);
  const openInspection = useCallback((id: string) => router.push({ pathname: '/detail/[id]', params: { id } }), [router]);
  const renderItem = useCallback(({ item }: { item: Inspection }) => <RecentRow item={item} onOpen={openInspection} t={t} lang={lang} />, [openInspection, t, lang]);
  const contentContainerStyle = useMemo(() => ({ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const }), [insets.top, tabBarInset]);
  const refreshControl = useMemo(
    () => <RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- themeMode busts tint colour on palette swap
    [loading, load, themeMode]);
  const greetingRaw = greetingIST();
  const greeting = greetingRaw === 'Good morning' ? t('home.goodMorning') : greetingRaw === 'Good afternoon' ? t('home.goodAfternoon') : t('home.goodEvening');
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
              <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>{t('home.title')}</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 3 }}>
                <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>
                  {greeting}, {greetingDisplayName(user?.full_name, user?.username, roleLabel)}
                </Text>
                <View accessible accessibilityLabel={isOffline ? t('home.offline') : t('home.live')}
                  style={{ flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 0, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                  <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: isOffline ? C.amber : C.ok }} />
                  <Text style={{ color: isOffline ? C.amberDark : C.okDark, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{isOffline ? t('home.offline') : t('home.live')}</Text>
                </View>
              </View>
            </View>
            {canReadInspections ? <View accessible accessibilityLabel={t('home.todayA11y', { done: doneToday, total: today.length })}
              style={{ width: 58, height: 58, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <Svg width={58} height={58} style={{ position: 'absolute', transform: [{ rotate: '-90deg' }] }}>
                <Circle cx={29} cy={29} r={ringR} stroke={C.card2} strokeWidth={4.2} fill="none" />
                <Circle cx={29} cy={29} r={ringR} stroke={C.ok} strokeWidth={4.2} fill="none" strokeLinecap="round"
                  strokeDasharray={`${ringCirc}`} strokeDashoffset={ringCirc * (1 - ringPct)} />
              </Svg>
              <Text maxFontSizeMultiplier={1.2} style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'], lineHeight: 14 }}>{doneToday}/{today.length}</Text>
              <Text maxFontSizeMultiplier={1.2} style={{ color: C.muted, fontSize: 7.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4, lineHeight: 9 }}>{t('home.today')}</Text>
            </View> : null}
          </View>
          {!canReadInspections ? (
            <View accessible accessibilityLabel={roleLabel}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 11, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 14, padding: 12, marginBottom: S.sm }}>
              <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Icon name="part" size={17} color={C.neutralIcon} />
              </View>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text numberOfLines={1} style={{ color: C.text, fontSize: 14.5, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 19, includeFontPadding: false }}>{roleLabel}</Text>
                <Text numberOfLines={2} style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', marginTop: 1, lineHeight: 17, includeFontPadding: false }}>{t('home.receiveGrnSub')}</Text>
              </View>
            </View>) : null}
          {/* 5 circular filter orbs — lime active, charcoal inactive. */}
          {canReadInspections ? <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginBottom: S.sm }}>
            {ORBS.map((o) => {
              const selected = filter === o.value;
              return (
                <Pressable key={o.value} accessibilityRole="button" accessibilityLabel={t('shared.filter', { label: t(o.labelKey) })}
                  accessibilityState={{ selected }} onPress={() => setFilter(o.value)}
                  style={({ pressed }) => ({ minHeight: 48, alignItems: 'center', gap: 5, opacity: pressed ? 0.85 : 1 })}>
                  <View style={{ width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center', backgroundColor: selected ? C.primary : C.card, borderWidth: 1, borderColor: selected ? C.primary : C.border }}>
                    <Icon name={o.icon} size={24} color={selected ? C.onPrimary : C.muted} />
                  </View>
                  <Text maxFontSizeMultiplier={1.2} style={{ color: selected ? C.text : C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{t(o.labelKey)}</Text>
                </Pressable>);
            })}
          </View> : null}
          {offline && canReadInspections ? <Card style={{ marginBottom: S.md, borderColor: C.amber, backgroundColor: C.card, flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}><Icon name="wifiOff" size={20} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{t('home.offlineCached')}</Text></Card> : null}
          {error && canReadInspections ? <View style={{ marginBottom: S.md }}><ErrorBox message={error} onRetry={load} /></View> : null}
          {canReadInspections && loading && !hero ? <Skeleton height={190} /> : canReadInspections && hero ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={t('home.openLatestA11y', { title: hero.inspection_number || draftLabel(hero as any), status: statusLabelI18n(lang, hero.status) })}
              onPress={() => router.push({ pathname: '/detail/[id]', params: { id: hero.id } })}
              style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.94 : 1 })}>
              <View style={{ backgroundColor: themeMode === 'daylight' ? '#121412' : '#171A17', borderWidth: 1, borderColor: themeMode === 'daylight' ? '#121412' : '#262B26', borderRadius: 18, paddingVertical: 14, paddingHorizontal: S.md }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
                      <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ color: '#9CA39C', fontSize: 10.5, fontFamily: FONT.monoSemibold, letterSpacing: 1, textTransform: 'uppercase', fontVariant: ['tabular-nums'], flexShrink: 1, lineHeight: 14, includeFontPadding: false }}>{hero.inspection_number || t('home.latestInspection')}</Text>
                      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, backgroundColor: '#232823', borderWidth: 1, borderColor: '#2E332E', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 3, flexShrink: 0 }}>
                        <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: heroTone }} />
                        <Text maxFontSizeMultiplier={1.25} style={{ color: heroTone, fontSize: 9.5, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.6, lineHeight: 12, includeFontPadding: false }}>{statusLabelI18n(lang, hero.status).toUpperCase()}</Text>
                      </View>
                    </View>
                    <Text style={{ color: '#FFFFFF', fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 25, marginTop: 4, includeFontPadding: false }} numberOfLines={1} ellipsizeMode="tail">
                      {heroMachine || shortArea || t('home.latestInspection')}{heroMachine && shortArea ? <Text style={{ color: '#9CA39C', fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600' }}>{` · ${shortArea}`}</Text> : null}
                    </Text>
                  </View>
                  <View style={{ width: 38, height: 38, borderRadius: 12, backgroundColor: '#DCFF00', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <Icon name="arrowRight" size={18} color="#121412" />
                  </View>
                </View>
                {heroMeta.length ? (
                  <View style={{ flexDirection: 'row', gap: 8, borderTopWidth: 1, borderTopColor: '#242924', marginTop: 12, paddingTop: 10 }}>
                    {heroMeta.map((cell) => (
                      <View key={cell.kind} style={{ flex: cell.kind === 'part' ? 1.25 : cell.kind === 'inspector' ? 1.1 : 1.05, minWidth: 0 }}>
                        <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ color: '#8A918A', fontSize: 9.5, fontFamily: FONT.monoSemibold, letterSpacing: 0.8, lineHeight: 13, includeFontPadding: false }}>{cell.label}</Text>
                        <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25} style={{ color: '#FFFFFF', fontSize: 11.5, fontFamily: cell.mono ? FONT.monoSemibold : FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], marginTop: 2, lineHeight: 17, includeFontPadding: false }}>{cell.value}</Text>
                      </View>))}
                  </View>) : null}
                {heroStats || hero.batch_lot ? (
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, backgroundColor: '#1A1E1A', borderWidth: 1, borderColor: '#262C26', borderRadius: 10, paddingHorizontal: 11, paddingVertical: 8, marginTop: 11 }}>
                    {heroStats ? (
                      <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ flex: 1, color: '#C9CFC9', fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], lineHeight: 17, includeFontPadding: false }}>
                        {`${heroStats.ok} OK · `}<Text style={{ color: heroStats.ng ? '#FF8A80' : '#C9CFC9' }}>{`${heroStats.ng} NG`}</Text>{t('home.checksSuffix', { total: heroStats.total })}
                      </Text>
                    ) : (
                      <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25} style={{ flex: 1, color: '#9CA39C', fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', lineHeight: 17, includeFontPadding: false }}>
                        {t('home.batchLot')}<Text style={{ color: '#FFFFFF', fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'] }}>{hero.batch_lot}</Text>
                      </Text>
                    )}
                    <Text maxFontSizeMultiplier={1.25} style={{ color: '#DCFF00', fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.6, flexShrink: 0, lineHeight: 14, includeFontPadding: false }}>{t('home.open')}</Text>
                  </View>) : null}
              </View>
            </Pressable>) : null}
          {canInspect ? <Pressable accessibilityRole="button" accessibilityLabel={t('shared.scanMachineQr')} onPress={() => router.push('/(tabs)/scan')}
            style={({ pressed }) => ({ marginTop: S.md, minHeight: 60, borderRadius: 999, backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, flexDirection: 'row', alignItems: 'center', gap: 10, paddingLeft: 20, paddingRight: 8, opacity: pressed ? 0.9 : 1 })}>
            <Icon name="qr" size={24} color={C.onNested} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.onNested, fontSize: 16.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('home.scanTitle')}</Text>
              <Text style={{ color: C.onNestedMuted, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('home.scanSubtitle')}</Text>
            </View>
            <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
              <Icon name="arrowRight" size={19} color={C.white} />
            </View>
          </Pressable> : !canReadInspections ? null : (
            <View accessible accessibilityLabel={isAdminOnly(user) ? t('home.readOnlyAdminA11y') : t('home.readOnlyRoleA11y')}
              style={{ marginTop: S.md, flexDirection: 'row', alignItems: 'center', gap: 11, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 14, padding: 12 }}>
              <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Icon name="lock" size={17} color={C.neutralIcon} />
              </View>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text numberOfLines={1} style={{ color: C.text, fontSize: 14.5, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 19, includeFontPadding: false }}>{t('home.readOnly')}</Text>
                <Text numberOfLines={2} style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', marginTop: 1, lineHeight: 17, includeFontPadding: false }}>{isAdminOnly(user) ? t('home.readOnlyAdmin') : t('home.readOnlyRole')}</Text>
              </View>
              <View style={{ backgroundColor: '#121412', borderRadius: 999, paddingHorizontal: 9, paddingVertical: 4, flexShrink: 0 }}>
                <Text maxFontSizeMultiplier={1.25} style={{ color: '#DCFF00', fontSize: 9.5, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.7, lineHeight: 12, includeFontPadding: false }}>{isAdminOnly(user) ? t('home.adminBadge') : t('home.viewOnlyBadge')}</Text>
              </View>
            </View>)}
          {/* Direct AI Copilot entry (all roles incl. Store Receiver;
              server SQL pre-filter scopes answers). Self-hides when
              AI_ENABLED=0 — zero dead buttons. */}
          <View style={{ marginTop: S.sm }}>
            <CopilotEntry variant="banner" />
          </View>
          {queueView ? (
            <Card accessibilityLabel={reviewCount != null ? `${t('shared.reviewQueue')}, ${isReviewer ? t('home.reviewQueueAwaiting', { count: reviewCount }) : t('home.reviewQueueAwaitingReadOnly', { count: reviewCount })}` : t('shared.reviewQueue')}
              onPress={() => router.push('/(tabs)/pending')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="review" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2 }}>{t('shared.reviewQueue')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>{isReviewer ? t('home.reviewQueueSubtitleReviewer') : t('home.reviewQueueSubtitleReadOnly')}</Text>
              </View>
              {reviewCount != null ? (
                <View style={{ flexShrink: 0, backgroundColor: reviewCount ? C.amberBg : C.surfaceMuted, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: reviewCount ? C.amberDark : C.muted, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{reviewCount}</Text>
                </View>
              ) : null}
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewContainment(user) ? (
            <Card accessibilityLabel={t('home.containmentA11y')}
              onPress={() => router.push('/containment')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="lock" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.containment')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.containmentSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewNcr(user) ? (
            <Card accessibilityLabel={t('home.ncrA11y')}
              onPress={() => router.push('/ncr')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="clipboard" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.ncr')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.ncrSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewPatrol(user) ? (
            <Card accessibilityLabel={patrolDue != null ? t('home.patrolA11y', { due: patrolDue.due, missed: patrolDue.missed }) : t('home.patrol')}
              onPress={() => router.push('/patrol')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="clock" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.patrol')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{patrolDue != null ? `${t('home.patrolDue', { due: patrolDue.due })}${patrolDue.missed ? t('home.patrolMissed', { missed: patrolDue.missed }) : ''}` : t('home.patrolSub')}</Text>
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
            <Card accessibilityLabel={t('home.changeover')}
              onPress={() => router.push('/changeover')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="change4m" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.changeover')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.changeoverSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canReceiveGrn(user) ? (
            <Card accessibilityLabel={t('home.receiveGrnA11y')}
              onPress={() => router.push('/grn-receive')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="part" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.receiveGrn')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.receiveGrnSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canInspectIqc(user) ? (
            <Card accessibilityLabel={t('home.iqcA11y')}
              onPress={() => router.push('/iqc')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="checkCircle" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.iqc')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.iqcSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewSqmReports(user) ? (
            <Card accessibilityLabel={t('home.scorecardA11y')}
              onPress={() => router.push('/supplier-scorecard')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="analytics" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.scorecard')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.scorecardSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canViewCopq(user) ? (
            <Card accessibilityLabel={t('home.copqA11y')}
              onPress={() => router.push('/copq-summary')}
              style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
              <IconTile name="analytics" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, includeFontPadding: false }}>{t('home.copq')}</Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18, includeFontPadding: false }}>{t('home.copqSub')}</Text>
              </View>
              <Icon name="chevronRight" size={20} color={C.faint} />
            </Card>
          ) : null}
          {canReadInspections ? <>
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, marginTop: S.md }}>{t('home.today')}</Text>
          <Pressable accessibilityRole="button" accessibilityLabel={t('home.draftsA11y', { started: today.length, done: doneToday, drafts: drafts.length, queued })}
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
          </> : null}
          {canReadInspections || canReadMachines ? <>
          <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.lg, marginBottom: S.sm }}>{t('home.productionAreas')}</Text>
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
                      <Pressable key={a.id} accessibilityRole="button" accessibilityLabel={canInspect ? t('home.browseMachines', { area: a.name }) : a.name} accessibilityState={{ disabled: !canInspect }} disabled={!canInspect} onPress={() => router.push({ pathname: '/machines', params: { areaId: a.id, areaName: a.name } })} style={{ flex: 1, minHeight: 48 }}>
                        <Card style={{ flex: 1, minHeight: 148, backgroundColor: C.card, borderColor: C.border }}>
                          <IconTile name={areaIcon(a)} size={40} iconSize={20} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
                          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, lineHeight: 19, letterSpacing: -0.2, marginTop: 10, flex: 1 }} numberOfLines={3}>{a.name}</Text>
                          <Text style={{ color: C.muted, marginTop: 4 }}>{machineCount != null ? t('home.machinesCount', { count: machineCount }) : a.code || ''}</Text>
                          {health ? <>
                            <View accessible accessibilityLabel={t('home.machineHealthA11y', { approved: health.approved, pending: health.pending, rejected: health.rejected })}
                              style={{ flexDirection: 'row', height: 6, borderRadius: 3, overflow: 'hidden', backgroundColor: C.card2, marginTop: 10 }}>
                              {health.approved ? <View style={{ flex: health.approved, backgroundColor: C.ok }} /> : null}
                              {health.pending ? <View style={{ flex: health.pending, backgroundColor: C.amber }} /> : null}
                              {health.rejected ? <View style={{ flex: health.rejected, backgroundColor: C.ng }} /> : null}
                              {health.rest ? <View style={{ flex: health.rest, backgroundColor: 'transparent' }} /> : null}
                            </View>
                            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 7 }}>
                              {([['ok', 'status.APPROVED', health.approved], ['amber', 'status.PENDING', health.pending], ['ng', 'status.REJECTED', health.rejected]] as const).map(([tone, labelKey, n]) => (
                                <View key={tone} style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
                                  <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C[tone] }} />
                                  <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{t(labelKey)} {n}</Text>
                                </View>
                              ))}
                            </View>
                          </> : null}
                        </Card>
                      </Pressable>);
                  })}
                  {row.length === 1 ? <View style={{ flex: 1 }} /> : null}
                </View>))}
            </View> : error && canReadInspections ? null : <EmptyState icon="area" title={t('home.noAreas')} hint={t('home.noAreasHint')} actionTitle={t('common.retry')} onAction={load} />}
          </> : null}
          {/* Clearance so the last area row is never under the tab pill
              when Recent is empty/short. */}
          <View style={{ height: 8 }} />
          {canReadInspections ? <>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginTop: S.lg, marginBottom: S.sm }}>
            <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', flex: 1 }}>{t('home.recentInspections')}</Text>
            <Pressable accessibilityRole="button" accessibilityLabel={t('home.seeAllA11y')} hitSlop={8}
              onPress={() => router.push('/(tabs)/history')}
              style={({ pressed }) => ({ minHeight: 32, paddingHorizontal: 12, borderRadius: 999, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.8 : 1 })}>
              <Text style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{t('home.seeAll')}</Text>
            </Pressable>
          </View>
          {loading && !items.length ? <><Skeleton /><Skeleton /></> : null}
          </> : null}
        </>}
        ListEmptyComponent={canReadInspections && !loading && !hero && !error ? (items.length
          ? <EmptyState icon="inspections" title={t('shared.noFilteredInspections', { filter: t(ORBS.find((o) => o.value === filter)?.labelKey ?? 'shared.all') })} hint={t('home.tryAnotherFilter')} actionTitle={t('shared.showAll')} onAction={() => setFilter('ALL')} />
          : <EmptyState icon="inspections" title={t('home.noInspections')} hint={canInspect ? t('home.noInspectionsHintInspect') : t('home.noInspectionsHintReadOnly')} actionTitle={canInspect ? t('home.scanTitle') : undefined} onAction={canInspect ? () => router.push('/(tabs)/scan') : undefined} />) : null}
        ListFooterComponent={filtered.length > rest.length ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 10, marginTop: 2 }}>
            <Text style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1, lineHeight: 17 }}>
              {t('home.showingLatest', { shown: rest.length, total: filtered.length })}
            </Text>
            <Pressable accessibilityRole="button" accessibilityLabel={t('home.openHistory')} hitSlop={8}
              onPress={() => router.push('/(tabs)/history')}
              style={({ pressed }) => ({ minHeight: 32, paddingHorizontal: 14, borderRadius: 999, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.85 : 1 })}>
              <Text style={{ color: C.bg, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{t('home.historyBtn')}</Text>
            </Pressable>
          </View>
        ) : null}
        renderItem={renderItem}
      />
    </Screen>
  );
}
