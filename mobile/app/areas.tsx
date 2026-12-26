/** Screen 6 — Area selection (cached for offline) */
import React, { useCallback, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { Area } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, Screen, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { safeErrorMessage } from '../src/lib/validate';
import { useApp } from '../src/lib/store';

export default function Areas() {
  const router = useRouter(); const { canInspect } = useApp(); const [areas, setAreas] = useState<Area[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const d = await api<any>('/production-areas'); const a: Area[] = d.data ?? d ?? []; setAreas(a);
      try { await setJSON(KEYS.refCache, { areas: a }); }
      catch (e: any) { setError(`Areas could not be cached for offline use: ${e?.message ?? e}`); }
    }
    catch (e: any) {
      if (isNetworkError(e)) { const c = await getJSON<any>(KEYS.refCache, {}); setAreas(c.areas ?? []); if (!c.areas?.length) setError('Offline and no cached areas yet.'); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  if (!canInspect) return <Screen><EmptyState icon="lock" title="Not available for Administrator" hint="Inspection creation is for Inspector / QE / QM. Admin user & system management is on the web portal." actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  return (
    <Screen><FlatList data={areas} keyExtractor={(a) => a.id} contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
      ListHeaderComponent={error ? <ErrorBox message={error} onRetry={load} /> : null}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : <EmptyState icon="factory" title="No production areas" hint="Areas are created by Admin/QM on the web portal." actionTitle="Retry" onAction={load} />}
      renderItem={({ item }) => (
        <Card accessibilityLabel={`Browse machines in ${item.name}`} onPress={() => router.push({ pathname: '/machines', params: { areaId: item.id, areaName: item.name } })} style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <IconTile name="factory" size={52} iconSize={26} radius={16} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: C.text, fontSize: 17, lineHeight: 22, fontWeight: '800', letterSpacing: -0.2 }} numberOfLines={3} ellipsizeMode="tail">{item.name}</Text>
            <Text style={{ color: C.muted, fontSize: 13, fontWeight: '600', marginTop: 2 }}>{item.machine_count != null ? `${item.machine_count} machines` : item.code || ''}</Text>
          </View>
          <Icon name="chevronRight" size={21} color={C.faint} />
        </Card>)} /></Screen>
  );
}
