/** Screen 24 — Inspection detail: checkpoints, barcodes, photos, reviews */
import React, { useCallback, useState } from 'react';
import { FlatList, Image, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';

export default function Detail() {
  const { id } = useLocalSearchParams<{ id: string }>(); const router = useRouter();
  const [insp, setInsp] = useState<Inspection | null>(null); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [base, setBase] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError(''); setBase(await getBase());
    try { setInsp(await api<Inspection>(`/inspections/${id}`)); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  if (loading && !insp) return <Screen><View style={{ padding: S.md }}><Skeleton height={120} /><Skeleton /><Skeleton /></View></Screen>;
  if (!insp) return <Screen><View style={{ padding: S.md }}>{error ? <ErrorBox message={error} onRetry={load} /> : null}<EmptyState glyph="📋" title="Inspection not found" /></View></Screen>;
  const resultOf = (cpId: string) => insp.results?.find((r) => r.checkpoint_id === cpId);
  return (
    <Screen><FlatList data={insp.checkpoints ?? []} keyExtractor={(c) => c.checkpoint_id} contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
      ListHeaderComponent={<>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={{ color: C.text, fontSize: 21, fontWeight: '900' }}>{insp.inspection_number || insp.id.slice(0, 8)}</Text>
          <StatusPill status={insp.status} />
        </View>
        <Text style={{ color: C.muted, marginTop: 4 }}>{insp.machine_name || ''}{insp.batch_lot ? ` · Lot ${insp.batch_lot}` : ''}{insp.inspector_name ? ` · ${insp.inspector_name}` : ''}</Text>
        {(insp.status_reasons ?? []).map((r) => <Text key={r} style={{ color: C.amber, marginTop: 4 }}>• {r}</Text>)}
        {(insp.barcodes ?? []).length ? <Card style={{ marginTop: S.md }}>
          <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Barcodes</Text>
          {(insp.barcodes ?? []).map((b, i) => <Text key={i} style={{ color: C.muted, marginTop: 3, fontVariant: ['tabular-nums'] }}>{b.barcode_type}: {b.value} ({b.scan_source}){b.validation_status ? ` · ${b.validation_status}` : ''}</Text>)}
        </Card> : null}
        {(insp.photos ?? []).length ? <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: S.md }}>
          {(insp.photos ?? []).map((p) => {
            const uri = p.url ? (p.url.startsWith('http') ? p.url : `${base}${p.url}`) : `${base}/photos/${p.id}/content`;
            return <Pressable key={p.id} onPress={() => router.push({ pathname: '/image-preview', params: { uri, title: p.photo_type } })}>
              <Image source={{ uri }} style={{ width: 104, height: 104, borderRadius: 14, backgroundColor: C.card2 }} /></Pressable>;
          })}
        </View> : null}
        <Text style={{ color: C.text, fontSize: 17, fontWeight: '800', marginTop: S.lg, marginBottom: S.sm }}>Checkpoints</Text>
      </>}
      ListEmptyComponent={<EmptyState glyph="🧾" title="No checkpoints recorded" />}
      ListFooterComponent={(insp.reviews ?? []).length ? <Card style={{ marginTop: S.md }}>
        <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Reviews</Text>
        {(insp.reviews ?? []).map((r) => <Text key={r.id} style={{ color: C.muted, marginTop: 4 }}>{r.action} — {r.reviewer_name || ''}{r.comment ? `: “${r.comment}”` : ''}</Text>)}
      </Card> : null}
      renderItem={({ item }) => {
        const r = resultOf(item.checkpoint_id);
        return <Card style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <Text style={{ fontSize: 20, color: r?.result_value === 'OK' ? C.ok : r?.result_value === 'NG' ? C.ng : C.faint, fontWeight: '900' }}>{r?.result_value === 'OK' ? '✓' : r?.result_value === 'NG' ? '✕' : '○'}</Text>
          <View style={{ flex: 1 }}><Text style={{ color: C.text, fontWeight: '700' }}>{item.code} — {item.label}</Text>
            {r?.remark ? <Text style={{ color: C.muted, marginTop: 2 }}>“{r.remark}”</Text> : null}</View>
          {r?.result_value ? <StatusPill status={r.result_value} /> : null}
        </Card>;
      }} /></Screen>
  );
}
