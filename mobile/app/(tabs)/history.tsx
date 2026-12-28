/** Screen 23 — Inspection history (cursor pagination, status filter).
 * Daylight/Obsidian: left title + count, search, scrollable pill chips,
 * clean 2-line cards with zone icons.
 * Perf: memoized rows/chips (theme-subscribed, since C.* mutates on
 * theme switch), stable FlatList callbacks, precomputed search
 * haystacks + deferred query, single-pass date grouping, in-flight
 * dedupe + silent/TTL-guarded refetch-on-focus. No getItemLayout:
 * header rows and font-scaled card text make heights variable. */
import React, { useCallback, useDeferredValue, useMemo, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, IconTile, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { offlineDisplayStatus } from '../../src/lib/outbox';
import { formatDateTimeIST } from '../../src/lib/dates';
import { dateGroupLabel } from '../../src/lib/format';
import { Icon, areaIcon } from '../../src/components/icons';
import { useTheme } from '../../src/lib/themeContext';
import { C, FONT, S } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST } from '../../src/lib/dates';
import { compactDraftLabel, draftLabel } from '../../src/lib/draftLabel';

const FILTERS: { value: string; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'DRAFT', label: 'Draft' },
  { value: 'APPROVED', label: 'Approved' },
  { value: 'REJECTED', label: 'Rejected' },
  { value: 'UNDER_REVIEW,SUBMITTED,PENDING', label: 'Review' },
];

/** Display-only cleanup: strip raw plant placeholder noise from labels
 * (never mutates server data). */
const cleanLabel = (v?: string | null) =>
  (v ?? '').replace(/\s*\[[^\]]*TO CONFIRM[^\]]*\]/gi, '').replace(/\s{2,}/g, ' ').trim();
/** Zone subtitle from real area/machine fields only. */
const zoneLabel = (item: Inspection) => {
  const area = cleanLabel(item.area_name);
  if (area) return area;
  const code = (item.machine?.code ?? '').toUpperCase();
  if (code.startsWith('FWL')) return 'Firewall Inspection';
  if (code.startsWith('ASM')) return 'Assembly Online';
  if (code.startsWith('MLD')) return 'Moulding';
  return cleanLabel(item.machine?.name || item.machine_name) || 'Inspection';
};
const dotColor = (value: string) =>
  value === 'DRAFT' ? C.slate : value === 'APPROVED' ? C.ok : value === 'REJECTED' ? C.ng : C.amber;

type Row =
  | { type: 'header'; key: string; label: string }
  | { type: 'item'; key: string; item: Inspection };

const keyExtractor = (r: Row) => r.key;
/** Tab-bounce guard: a same-filter refocus within this window reuses
 * the just-loaded page instead of refetching (explicit refresh/retry
 * and filter changes always fetch). */
const FOCUS_REFETCH_TTL_MS = 5000;

/** Memoized so search typing / loading toggles don't re-render every
 * visible card. useTheme() subscription is load-bearing: C.* is a
 * mutated global palette, so without it a theme switch would leave
 * memoized rows in the old colours. */
const HistoryHeaderRow = React.memo(function HistoryHeaderRow({ label }: { label: string }) {
  useTheme();
  return <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.md, marginBottom: S.sm }}>{label}</Text>;
});

const HistoryRow = React.memo(function HistoryRow({ item, onOpen }: { item: Inspection; onOpen: (id: string) => void }) {
  useTheme();
  const machineCode = item.machine?.code || cleanLabel(item.machine?.name || item.machine_name);
  const partNumber = item.part?.part_number;
  const title = item.inspection_number || [machineCode, partNumber].filter(Boolean).join(' · ') || compactDraftLabel(item as any);
  const counts = [item.checkpoints?.length ? `${item.checkpoints.length} checkpoints` : '', item.photos?.length ? `${item.photos.length} photos` : ''].filter(Boolean).join(' · ');
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Open inspection ${title}, status ${item.status}`}
      onPress={() => onOpen(item.id)}
      style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.92 : 1 })}>
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 18, marginBottom: 9, padding: 12 }}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 12 }}>
          <View style={{ width: 38, height: 38, borderRadius: 11, backgroundColor: C.slateBg, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Icon name={areaIcon({ code: item.machine?.code, name: item.area_name })} size={20} color={C.text} />
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
              <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.text, fontFamily: FONT.monoSemibold, fontWeight: '600', fontSize: 14.5, fontVariant: ['tabular-nums'], flex: 1, lineHeight: 20, includeFontPadding: false }}>{title}</Text>
              <View style={{ flexShrink: 0 }}><StatusPill status={item.status} /></View>
            </View>
            <Text numberOfLines={1} ellipsizeMode="tail" style={{ color: C.muted, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12.5, marginTop: 2, lineHeight: 17, includeFontPadding: false }}>{zoneLabel(item)}{item.batch_lot ? ` · Lot ${item.batch_lot.replace(/^LOT-/i, '')}` : ' · No lot yet'}</Text>
          </View>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, borderTopWidth: 1, borderTopColor: C.border, marginTop: 10, paddingTop: 9 }}>
          <Text numberOfLines={1} style={{ color: C.muted, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, flex: 1, includeFontPadding: false }}>{item.created_at ? formatDateIST(item.created_at) : ''}{counts ? ` · ${counts}` : ''}</Text>
          <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, flexShrink: 0, includeFontPadding: false }}>{item.status === 'DRAFT' ? 'Resume ›' : 'View ›'}</Text>
        </View>
      </View>
    </Pressable>);
});

/** Memoized chip: count is only passed to the selected chip so a
 * changing result count re-renders one chip, not all five. */
const FilterChip = React.memo(function FilterChip({ value, label, selected, count, onSelect }:
  { value: string; label: string; selected: boolean; count: number; onSelect: (value: string) => void }) {
  const { isDaylight } = useTheme();
  const activeBg = isDaylight ? '#121412' : '#FFFFFF';
  const activeText = isDaylight ? '#FFFFFF' : '#121412';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Filter ${label}`} accessibilityState={{ selected }} onPress={() => onSelect(value)}
      hitSlop={{ top: 6, bottom: 6 }}
      style={({ pressed }) => ({ height: 36, paddingHorizontal: 14, flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: 7, borderRadius: 999, borderWidth: 1, borderColor: selected ? activeBg : C.border, backgroundColor: selected ? activeBg : C.card, opacity: pressed ? 0.85 : 1 })}>
      {!selected && value !== 'ALL' ? <View style={{ width: 6.5, height: 6.5, borderRadius: 4, backgroundColor: dotColor(value) }} /> : null}
      <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: selected ? activeText : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, includeFontPadding: false }}>{label}</Text>
      {selected && count > 0 ? (
        <View style={{ backgroundColor: '#DCFF00', borderRadius: 999, paddingHorizontal: 6, paddingVertical: 1 }}>
          <Text style={{ color: '#121412', fontFamily: FONT.monoSemibold, fontWeight: '600', fontSize: 10.5, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{count}</Text>
        </View>
      ) : null}
    </Pressable>);
});

export default function History() {
  const router = useRouter(); const { canInspect, drafts, outbox, setDraft } = useApp(); const { isDaylight } = useTheme(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<Inspection[]>([]); const [filter, setFilter] = useState('ALL');
  const [cursor, setCursor] = useState<string | null>(null); const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [query, setQuery] = useState('');
  // Ref guard (not state): onEndReached can fire twice before the
  // loading state/cursor update renders, appending the same cursor
  // page twice (duplicate rows / duplicate FlatList keys).
  const loadingRef = useRef(false);
  const generationRef = useRef(0);
  const inFlightRef = useRef<string | null>(null);
  const loadedFilterRef = useRef<string | null>(null);
  const lastFetchRef = useRef<{ filter: string; at: number } | null>(null);
  const load = useCallback(async (f: string, cur?: string | null, force = false) => {
    const key = `${f}|${cur ?? ''}`;
    if (inFlightRef.current === key) return; // identical request already running
    // Refocus bounce: same filter's page was just loaded — reuse it.
    // Filter changes (loadedFilterRef mismatch) always fetch.
    if (!cur && !force && loadedFilterRef.current === f && lastFetchRef.current?.filter === f
      && Date.now() - lastFetchRef.current.at < FOCUS_REFETCH_TTL_MS) return;
    const generation = cur ? generationRef.current : ++generationRef.current;
    inFlightRef.current = key;
    loadingRef.current = true;
    // Silent background refetch when this filter's data is already on
    // screen (no spinner flash / skeleton churn on every tab focus);
    // first load, filter change and explicit refresh still show it.
    const silent = !cur && !force && loadedFilterRef.current === f;
    if (!cur && !silent) setLoading(true); setError('');
    try {
      const q = new URLSearchParams({ limit: '30' });
      if (f !== 'ALL') q.set('status', f);
      if (cur) q.set('cursor', cur);
      const d = await api<any>(`/inspections?${q.toString()}`);
      if (generation !== generationRef.current) return; // stale filter
      setItems((prev) => {
        if (!cur) return d.data ?? [];
        const seen = new Set(prev.map((i) => i.id));
        return [...prev, ...(d.data ?? []).filter((i: Inspection) => !seen.has(i.id))];
      });
      setCursor(d.next_cursor ?? null); setHasMore(!!d.has_more);
      if (!cur) { loadedFilterRef.current = f; lastFetchRef.current = { filter: f, at: Date.now() }; }
    } catch (e: any) {
      if (generation === generationRef.current) setError(safeErrorMessage(e));
    } finally {
      if (inFlightRef.current === key) inFlightRef.current = null;
      if (generation === generationRef.current) {
        loadingRef.current = false; setLoading(false);
      }
    }
  }, []);
  useFocusEffect(useCallback(() => { load(filter); }, [load, filter]));
  const onRefresh = useCallback(() => { load(filter, null, true); }, [load, filter]);
  const onEndReached = useCallback(() => {
    if (hasMore && cursor && !loading) load(filter, cursor);
  }, [hasMore, cursor, loading, filter, load]);
  const openInspection = useCallback((id: string) => {
    router.push({ pathname: '/detail/[id]', params: { id } });
  }, [router]);
  const selectFilter = useCallback((value: string) => setFilter(value), []);
  // Client-side search over loaded items only — zero API change.
  // Haystacks are lowercased once per page load (not per keystroke);
  // the deferred query keeps typing responsive while the list filters.
  const deferredQuery = useDeferredValue(query);
  const haystacks = useMemo(() => {
    const m = new Map<string, string>();
    for (const i of items) {
      m.set(i.id, [i.inspection_number, i.machine?.code, i.machine?.name, i.machine_name, i.part?.part_number, i.batch_lot]
        .map((v) => (v ?? '').toLowerCase()).join('\u0001'));
    }
    return m;
  }, [items]);
  const visibleItems = useMemo(() => {
    const q = deferredQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter((i) => (haystacks.get(i.id) ?? '').includes(q));
  }, [items, haystacks, deferredQuery]);
  // Consecutive date groups (list arrives newest-first): TODAY /
  // YESTERDAY / calendar date via dateGroupLabel. Single pass — the
  // label (Intl formatting) is computed once per item, not 3x.
  const rows = useMemo<Row[]>(() => {
    const out: Row[] = [];
    const labelCache = new Map<string, string>();
    let prevLabel: string | null = null;
    for (const item of visibleItems) {
      let label = '';
      if (item.created_at) {
        label = labelCache.get(item.created_at) ?? dateGroupLabel(item.created_at);
        labelCache.set(item.created_at, label);
      }
      if (label && label !== prevLabel) out.push({ type: 'header', key: `h-${label}-${item.id}`, label });
      out.push({ type: 'item', key: item.id, item });
      prevLabel = label || null;
    }
    return out;
  }, [visibleItems]);
  const renderItem = useCallback(({ item: row }: { item: Row }) =>
    row.type === 'header'
      ? <HistoryHeaderRow label={row.label} />
      : <HistoryRow item={row.item} onOpen={openInspection} />,
  [openInspection]);
  const contentContainerStyle = useMemo(() => ({
    padding: S.md, paddingTop: 0, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const,
  }), [tabBarInset]);
  const refreshControl = useMemo(() => (
    <RefreshControl refreshing={loading} onRefresh={onRefresh} tintColor={C.muted} />
  ), [loading, onRefresh, isDaylight]);
  const listHeader = useMemo(() => (drafts.length ? (
    <View style={{ marginBottom: S.md }}>
      <Card accessibilityLabel={`Drafts on this device, ${drafts.length}. Open drafts and sync queue`}
        onPress={() => router.push('/offline-drafts')}
        style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, borderStyle: 'dashed', borderColor: outbox.length ? C.amber : C.border, backgroundColor: C.card }}>
        <IconTile name="sync" size={44} iconSize={22} radius={12} bg={outbox.length ? C.amberBg : C.slateBg} color={outbox.length ? C.amberDark : C.muted} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2 }}>Offline drafts & sync</Text>
          <Text style={{ color: outbox.length ? C.amberDark : C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, marginTop: 2, lineHeight: 18 }}>
            {outbox.length ? `${outbox.length} item(s) in the sync queue — tap to review` : `Drafts on this device (${drafts.length}) — tap to inspect queued uploads or discard drafts.`}
          </Text>
        </View>
        <Icon name="chevronRight" size={20} color={C.faint} />
      </Card>
      {drafts.map((d) => (
        <Card key={d.localId} accessibilityLabel={`Resume draft ${compactDraftLabel(d as any)}`}
          onPress={() => { setDraft(d); router.push(d.part && d.revision ? '/summary' : '/part-info'); }}
          style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48, backgroundColor: C.card, borderColor: C.border }}>
          <IconTile name="inspections" size={42} iconSize={21} radius={12} bg={d.queuedSubmit ? C.amberBg : C.slateBg} color={d.queuedSubmit ? C.amber : C.muted} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20 }} numberOfLines={1}>{compactDraftLabel(d as any)}</Text>
            <Text style={{ color: C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, marginTop: 2, lineHeight: 17 }}>
              {offlineDisplayStatus(!!d.queuedSubmit)} · {formatDateTimeIST(d.updatedAt)}
            </Text>
          </View>
          <View style={{ flexShrink: 0 }}><StatusPill status={d.queuedSubmit ? 'QUEUED' : 'DRAFT'} /></View>
          <Icon name="chevronRight" size={20} color={C.faint} />
        </Card>
      ))}
      <View style={{ alignSelf: 'flex-start', marginTop: 2 }}>
        <GhostButton size="small" title={outbox.length ? `Sync queue (${outbox.length})` : 'Sync queue'} icon="sync"
          onPress={() => router.push('/offline-drafts')} />
      </View>
    </View>
  ) : null), [drafts, outbox, router, setDraft, isDaylight]);
  const listEmpty = useMemo(() => (loading ? <><Skeleton /><Skeleton /><Skeleton /></> : error ? null : query.trim() ? <EmptyState icon="search" title="No matches" hint={`Nothing loaded matches “${query.trim()}”.`} actionTitle="Clear search" onAction={() => setQuery('')} /> : filter !== 'ALL'
    ? <EmptyState icon="history" title={`No ${FILTERS.find((f) => f.value === filter)?.label ?? ''} inspections`} hint="Nothing matches this filter yet — pending and submitted inspections appear under Review." actionTitle="Show all" onAction={() => setFilter('ALL')} />
    : <EmptyState icon="history" title="Nothing here" hint={canInspect ? 'Inspections you create will appear here.' : 'No inspections match this filter.'} actionTitle={canInspect ? 'Start inspection' : undefined} onAction={canInspect ? () => router.push('/(tabs)/scan') : undefined} />),
  [loading, error, query, filter, canInspect, router, isDaylight]);
  return (
    <Screen>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, paddingHorizontal: S.md, paddingTop: insets.top + 8, width: '100%', maxWidth: 760, alignSelf: 'center' }}>
        <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: 8, flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, includeFontPadding: false }}>History</Text>
          <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', includeFontPadding: false }}>{`${visibleItems.length}${hasMore && !query ? '+' : ''} record${visibleItems.length === 1 ? '' : 's'}`}</Text>
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="Reset filter to All" onPress={() => setFilter('ALL')}
          style={({ pressed }) => ({ width: 48, height: 48, minHeight: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.85 : 1 })}>
          <Icon name="sliders" size={21} color={filter === 'ALL' ? C.muted : C.text} />
          {filter !== 'ALL' ? <View style={{ position: 'absolute', top: 9, right: 9, width: 8, height: 8, borderRadius: 4, backgroundColor: C.amber }} /> : null}
        </Pressable>
      </View>
      {/* Compact client-side search over loaded items (zero API change). */}
      <View style={{ width: '100%', maxWidth: 760, alignSelf: 'center', paddingHorizontal: S.md, paddingTop: S.md }}>
        <View style={{ height: 40, borderRadius: 12, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, gap: 8 }}>
          <Icon name="search" size={17} color={C.muted} />
          <TextInput value={query} onChangeText={setQuery} placeholder="Search FPA, machine or part…" placeholderTextColor={C.faint}
            accessibilityLabel="Search history" returnKeyType="search" autoCorrect={false}
            style={{ flex: 1, minWidth: 0, color: C.text, fontSize: 13.5, fontFamily: FONT.medium, fontWeight: '500', includeFontPadding: false, paddingVertical: 0 }} />
          {query ? (
            <Pressable accessibilityRole="button" accessibilityLabel="Clear search" onPress={() => setQuery('')} hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
              style={({ pressed }) => ({ width: 28, height: 28, borderRadius: 14, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.7 : 1 })}>
              <Icon name="x" size={15} color={C.muted} />
            </Pressable>
          ) : null}
        </View>
      </View>
      {/* Horizontal scrollable pill chips — never flex:1 eggs, never wrap.
          Active chip is high-contrast in both themes (never white-on-off-white). */}
      <View style={{ width: '100%', maxWidth: 760, alignSelf: 'center', paddingVertical: S.md }}>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: S.md, gap: 8 }}>
          {FILTERS.map((f) => (
            <FilterChip key={f.value} value={f.value} label={f.label} selected={filter === f.value}
              count={filter === f.value ? visibleItems.length : 0} onSelect={selectFilter} />
          ))}
        </ScrollView>
      </View>
      {error ? <View style={{ paddingHorizontal: S.md, width: '100%', maxWidth: 760, alignSelf: 'center' }}><ErrorBox message={error} onRetry={onRefresh} /></View> : null}
      <FlatList data={rows} keyExtractor={keyExtractor} contentContainerStyle={contentContainerStyle}
        ListHeaderComponent={listHeader}
        refreshControl={refreshControl}
        onEndReached={onEndReached} onEndReachedThreshold={0.4}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        ListEmptyComponent={listEmpty}
        renderItem={renderItem} />
    </Screen>
  );
}
