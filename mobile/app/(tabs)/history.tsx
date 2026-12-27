/** Screen 23 — Inspection history (cursor pagination, status filter).
 * Daylight/Obsidian: left title + count, search, scrollable pill chips,
 * clean 2-line cards with zone icons. */
import React, { useCallback, useMemo, useRef, useState } from 'react';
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
  | { type: 'item'; key: string; item: Inspection; first: boolean; last: boolean };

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
  const load = useCallback(async (f: string, cur?: string | null) => {
    if (cur && loadingRef.current) return; // duplicate page append
    const generation = cur ? generationRef.current : ++generationRef.current;
    loadingRef.current = true;
    if (!cur) setLoading(true); setError('');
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
    } catch (e: any) {
      if (generation === generationRef.current) setError(safeErrorMessage(e));
    } finally {
      if (generation === generationRef.current) {
        loadingRef.current = false; setLoading(false);
      }
    }
  }, []);
  useFocusEffect(useCallback(() => { load(filter); }, [load, filter]));
  // Client-side search over loaded items only — zero API change.
  const visibleItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((i) => [i.inspection_number, i.machine?.code, i.machine?.name, i.machine_name, i.part?.part_number, i.batch_lot]
      .some((v) => (v ?? '').toLowerCase().includes(q)));
  }, [items, query]);
  // Consecutive date groups (list arrives newest-first): TODAY /
  // YESTERDAY / calendar date via dateGroupLabel.
  const rows = useMemo<Row[]>(() => {
    const out: Row[] = [];
    visibleItems.forEach((item, idx) => {
      const label = item.created_at ? dateGroupLabel(item.created_at) : '';
      const prevLabel = idx && visibleItems[idx - 1].created_at ? dateGroupLabel(visibleItems[idx - 1].created_at!) : null;
      const nextLabel = idx + 1 < visibleItems.length && visibleItems[idx + 1].created_at ? dateGroupLabel(visibleItems[idx + 1].created_at!) : null;
      if (label && label !== prevLabel) out.push({ type: 'header', key: `h-${label}-${item.id}`, label });
      out.push({ type: 'item', key: item.id, item, first: !label || label !== prevLabel, last: !label || label !== nextLabel });
    });
    return out;
  }, [visibleItems]);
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
          {FILTERS.map((f) => {
            const selected = filter === f.value;
            const activeBg = isDaylight ? '#121412' : '#FFFFFF';
            const activeText = isDaylight ? '#FFFFFF' : '#121412';
            return (
              <Pressable key={f.value} accessibilityRole="button" accessibilityLabel={`Filter ${f.label}`} accessibilityState={{ selected }} onPress={() => setFilter(f.value)}
                hitSlop={{ top: 6, bottom: 6 }}
                style={({ pressed }) => ({ height: 36, paddingHorizontal: 14, flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: 7, borderRadius: 999, borderWidth: 1, borderColor: selected ? activeBg : C.border, backgroundColor: selected ? activeBg : C.card, opacity: pressed ? 0.85 : 1 })}>
                {!selected && f.value !== 'ALL' ? <View style={{ width: 6.5, height: 6.5, borderRadius: 4, backgroundColor: dotColor(f.value) }} /> : null}
                <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: selected ? activeText : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, includeFontPadding: false }}>{f.label}</Text>
                {selected && visibleItems.length > 0 ? (
                  <View style={{ backgroundColor: '#DCFF00', borderRadius: 999, paddingHorizontal: 6, paddingVertical: 1 }}>
                    <Text style={{ color: '#121412', fontFamily: FONT.monoSemibold, fontWeight: '600', fontSize: 10.5, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{visibleItems.length}</Text>
                  </View>
                ) : null}
              </Pressable>);
          })}
        </ScrollView>
      </View>
      {error ? <View style={{ paddingHorizontal: S.md, width: '100%', maxWidth: 760, alignSelf: 'center' }}><ErrorBox message={error} onRetry={() => load(filter)} /></View> : null}
      <FlatList data={rows} keyExtractor={(r) => r.key} contentContainerStyle={{ padding: S.md, paddingTop: 0, paddingBottom: tabBarInset, width: '100%', maxWidth: 760, alignSelf: 'center' }}
        ListHeaderComponent={drafts.length ? (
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
        ) : null}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={() => load(filter)} tintColor={C.muted} />}
        onEndReached={() => { if (hasMore && cursor && !loading) load(filter, cursor); }} onEndReachedThreshold={0.4}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /><Skeleton /></> : error ? null : query.trim() ? <EmptyState icon="search" title="No matches" hint={`Nothing loaded matches “${query.trim()}”.`} actionTitle="Clear search" onAction={() => setQuery('')} /> : filter !== 'ALL'
          ? <EmptyState icon="history" title={`No ${FILTERS.find((f) => f.value === filter)?.label ?? ''} inspections`} hint="Nothing matches this filter yet — pending and submitted inspections appear under Review." actionTitle="Show all" onAction={() => setFilter('ALL')} />
          : <EmptyState icon="history" title="Nothing here" hint={canInspect ? 'Inspections you create will appear here.' : 'No inspections match this filter.'} actionTitle={canInspect ? 'Start inspection' : undefined} onAction={canInspect ? () => router.push('/(tabs)/scan') : undefined} />}
        renderItem={({ item: row }) => {
          if (row.type === 'header') {
            return <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.1, textTransform: 'uppercase', marginTop: S.md, marginBottom: S.sm }}>{row.label}</Text>;
          }
          const item = row.item;
          const machineCode = item.machine?.code || cleanLabel(item.machine?.name || item.machine_name);
          const partNumber = item.part?.part_number;
          const title = item.inspection_number || [machineCode, partNumber].filter(Boolean).join(' · ') || compactDraftLabel(item as any);
          const counts = [item.checkpoints?.length ? `${item.checkpoints.length} checkpoints` : '', item.photos?.length ? `${item.photos.length} photos` : ''].filter(Boolean).join(' · ');
          return (
            <Pressable accessibilityRole="button" accessibilityLabel={`Open inspection ${title}, status ${item.status}`}
              onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })}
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
        }} />
    </Screen>
  );
}
