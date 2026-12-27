/** Screen 23 — Inspection history (cursor pagination, status filter) */
import React, { useCallback, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, IconTile, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { offlineDisplayStatus } from '../../src/lib/outbox';
import { formatDateTimeIST } from '../../src/lib/dates';
import { Icon } from '../../src/components/icons';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateIST } from '../../src/lib/dates';
import { draftLabel } from '../../src/lib/draftLabel';

const FILTERS = ['ALL', 'DRAFT', 'APPROVED', 'REJECTED', 'UNDER_REVIEW'];
export default function History() {
  const router = useRouter(); const { canInspect, drafts, outbox, setDraft } = useApp();
  const [items, setItems] = useState<Inspection[]>([]); const [filter, setFilter] = useState('ALL');
  const [cursor, setCursor] = useState<string | null>(null); const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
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
  return (
    <Screen>
      {/* One horizontal scroll row — filters never wrap to two lines. */}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ flexGrow: 0, flexShrink: 0, height: 80 }}
        contentContainerStyle={{ flexDirection: 'row', gap: 8, padding: S.md, paddingRight: S.lg, alignItems: 'center' }}>
        {FILTERS.map((f) => (
          <Pressable key={f} accessibilityRole="button" accessibilityLabel={`Filter ${f.replace('_', ' ')}`} accessibilityState={{ selected: filter === f }} onPress={() => setFilter(f)}
            style={{ paddingHorizontal: 16, minHeight: 48, justifyContent: 'center', borderRadius: 999, backgroundColor: filter === f ? C.primary : C.card, borderWidth: 1, borderColor: filter === f ? C.primary : C.border }}>
            <Text style={{ color: filter === f ? '#fff' : C.muted, fontWeight: '800', fontSize: 13 }}>{f.replace('_', ' ')}</Text>
          </Pressable>))}
      </ScrollView>
      {error ? <View style={{ paddingHorizontal: S.md }}><ErrorBox message={error} onRetry={() => load(filter)} /></View> : null}
      <FlatList data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md, paddingTop: 0, paddingBottom: 104 }}
        ListHeaderComponent={drafts.length ? (
          <View style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: S.sm }}>
              <Text style={{ color: C.text, fontSize: 16, fontWeight: '900', letterSpacing: -0.2 }}>
                Drafts on this device ({drafts.length})
              </Text>
              <GhostButton size="small" title={outbox.length ? `Sync queue (${outbox.length})` : 'Sync queue'} icon="sync"
                onPress={() => router.push('/offline-drafts')} />
            </View>
            {drafts.map((d) => (
              <Card key={d.localId} accessibilityLabel={`Resume draft ${draftLabel(d)}`}
                onPress={() => { setDraft(d); router.push(d.part && d.revision ? '/summary' : '/part-info'); }}
                style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md, borderColor: '#FEDF89', backgroundColor: C.amberBg }}>
                <IconTile name="wifiOff" size={42} iconSize={21} bg="#FEF0C7" color={C.amberDark} />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: C.text, fontWeight: '800' }} numberOfLines={2} ellipsizeMode="tail">{draftLabel(d)}</Text>
                  <Text style={{ color: C.amberDark, fontWeight: '700', fontSize: 12, marginTop: 2 }}>
                    {offlineDisplayStatus(!!d.queuedSubmit)} · {formatDateTimeIST(d.updatedAt)}
                  </Text>
                </View>
                <View style={{ flexShrink: 0 }}><StatusPill status={d.queuedSubmit ? 'QUEUED' : 'DRAFT'} /></View>
                <Icon name="chevronRight" size={20} color={C.faint} />
              </Card>
            ))}
            <Text style={{ color: C.text, fontSize: 16, fontWeight: '900', letterSpacing: -0.2, marginTop: S.sm }}>All inspections</Text>
          </View>
        ) : null}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={() => load(filter)} tintColor={C.primary} />}
        onEndReached={() => { if (hasMore && cursor && !loading) load(filter, cursor); }} onEndReachedThreshold={0.4}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /><Skeleton /></> : <EmptyState icon="history" title="Nothing here" hint={canInspect ? 'Inspections you create will appear here.' : 'No inspections match this filter.'} actionTitle={canInspect ? 'Start inspection' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} />}
        renderItem={({ item }) => (
          <Card accessibilityLabel={`Open inspection ${item.inspection_number || draftLabel(item as any)}, status ${item.status}`} onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name="history" size={44} iconSize={22} />
            <View style={{ flex: 1 }}>
              {/* Reference gets the full row width; the pill sits on the
                  machine line. Sharing one row truncated BOTH at 390px
                  ("FPA-DEMO-000…" / "APPROV…"), hiding the reference
                  number the row exists for. */}
              <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{item.inspection_number || draftLabel(item as any)}</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginTop: 4 }}>
                {/* Machine code (MLD-23), not the long display name: the
                    name ellipsized away lot + date beside the pill. */}
                <Text style={{ color: C.muted, fontSize: 13, flex: 1, minWidth: 0 }} numberOfLines={3} ellipsizeMode="tail">{item.machine?.code || item.machine?.name || item.machine_name || ''}{item.batch_lot ? ` · ${item.batch_lot}` : ''}{item.created_at ? ` · ${formatDateIST(item.created_at)}` : ''}</Text>
                <View style={{ flexShrink: 0 }}><StatusPill status={item.status} /></View>
              </View>
            </View>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Card>)} />
    </Screen>
  );
}
