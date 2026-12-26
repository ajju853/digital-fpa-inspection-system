/** Screen 23 — Inspection history (cursor pagination, status filter) */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';

const FILTERS = ['ALL', 'DRAFT', 'APPROVED', 'REJECTED', 'UNDER_REVIEW'];
export default function History() {
  const router = useRouter(); const { canInspect } = useApp();
  const [items, setItems] = useState<Inspection[]>([]); const [filter, setFilter] = useState('ALL');
  const [cursor, setCursor] = useState<string | null>(null); const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async (f: string, cur?: string | null) => {
    if (!cur) setLoading(true); setError('');
    try {
      const q = new URLSearchParams({ limit: '30' });
      if (f !== 'ALL') q.set('status', f);
      if (cur) q.set('cursor', cur);
      const d = await api<any>(`/inspections?${q.toString()}`);
      setItems((prev) => (cur ? [...prev, ...(d.data ?? [])] : d.data ?? []));
      setCursor(d.next_cursor ?? null); setHasMore(!!d.has_more);
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(filter); }, [load, filter]));
  return (
    <Screen>
      <View style={{ flexDirection: 'row', gap: 8, padding: S.md, flexWrap: 'wrap' }}>
        {FILTERS.map((f) => (
          <Pressable key={f} accessibilityRole="button" accessibilityLabel={`Filter ${f.replace('_', ' ')}`} accessibilityState={{ selected: filter === f }} onPress={() => setFilter(f)}
            style={{ paddingHorizontal: 16, minHeight: 48, justifyContent: 'center', borderRadius: 999, backgroundColor: filter === f ? C.primary : C.card, borderWidth: 1, borderColor: filter === f ? C.primary : C.border }}>
            <Text style={{ color: filter === f ? '#fff' : C.muted, fontWeight: '800', fontSize: 13 }}>{f.replace('_', ' ')}</Text>
          </Pressable>))}
      </View>
      {error ? <View style={{ paddingHorizontal: S.md }}><ErrorBox message={error} onRetry={() => load(filter)} /></View> : null}
      <FlatList data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md, paddingTop: 0 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={() => load(filter)} tintColor={C.primary} />}
        onEndReached={() => { if (hasMore && cursor && !loading) load(filter, cursor); }} onEndReachedThreshold={0.4}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /><Skeleton /></> : <EmptyState icon="history" title="Nothing here" hint={canInspect ? 'Inspections you create will appear here.' : 'No inspections match this filter.'} actionTitle={canInspect ? 'Start inspection' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} />}
        renderItem={({ item }) => (
          <Card accessibilityLabel={`Open inspection ${item.inspection_number || item.id.slice(0, 8)}, status ${item.status}`} onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name="history" size={44} iconSize={22} />
            <View style={{ flex: 1 }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
                <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'], flexShrink: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.inspection_number || item.id.slice(0, 8)}</Text><StatusPill status={item.status} />
              </View>
              <Text style={{ color: C.muted, marginTop: 3 }} numberOfLines={1} ellipsizeMode="tail">{item.machine?.name || item.machine_name || ''}{item.batch_lot ? ` · Lot ${item.batch_lot}` : ''}{item.created_at ? ` · ${new Date(item.created_at).toLocaleDateString()}` : ''}</Text>
            </View>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Card>)} />
    </Screen>
  );
}
