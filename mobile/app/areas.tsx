/** Screen 6 — Area selection (cached for offline) */
import React, { useCallback, useState } from 'react';
import { FlatList, RefreshControl, Text } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { Area } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, Skeleton } from '../src/components/ui';
import { C, S } from '../src/theme';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { safeErrorMessage } from '../src/lib/validate';

export default function Areas() {
  const router = useRouter(); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const d = await api<any>('/production-areas'); const a: Area[] = d.data ?? d ?? []; setAreas(a); setJSON(KEYS.refCache, { areas: a }); }
    catch (e: any) {
      if (isNetworkError(e)) { const c = await getJSON<any>(KEYS.refCache, {}); setAreas(c.areas ?? []); if (!c.areas?.length) setError('Offline and no cached areas yet.'); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <Screen><FlatList data={areas} keyExtractor={(a) => a.id} contentContainerStyle={{ padding: S.md }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
      ListHeaderComponent={error ? <ErrorBox message={error} onRetry={load} /> : null}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : <EmptyState glyph="🏭" title="No production areas" hint="Areas are created by Admin/QM on the web portal." actionTitle="Retry" onAction={load} />}
      renderItem={({ item }) => (
        <Card onPress={() => router.push({ pathname: '/machines', params: { areaId: item.id, areaName: item.name } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <Text style={{ fontSize: 30 }}>🏭</Text>
          <><Text style={{ color: C.text, fontSize: 18, fontWeight: '800', flex: 1 }}>{item.name}{item.machine_count != null ? `\n` : ''}<Text style={{ color: C.muted, fontSize: 13, fontWeight: '600' }}>{item.machine_count != null ? `${item.machine_count} machines` : item.code || ''}</Text></Text>
          <Text style={{ color: C.faint, fontSize: 22 }}>›</Text></>
        </Card>)} /></Screen>
  );
}
