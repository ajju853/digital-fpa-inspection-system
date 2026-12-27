/** Screen 24 — Inspection detail: checkpoints, barcodes, photos, reviews */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, IconTile, Screen, SectionTitle, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { AuthImage } from '../../src/components/AuthImage';
import { validUuidParam } from '../../src/lib/deeplink';

export default function Detail() {
  const params = useLocalSearchParams<{ id: string }>(); const router = useRouter();
  // SEC-FPA-030: id is interpolated into the API path — UUID only.
  const id = validUuidParam(params.id);
  const [insp, setInsp] = useState<Inspection | null>(null); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [base, setBase] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError(''); setBase(await getBase());
    if (!id) { setError('Invalid inspection link.'); setLoading(false); return; }
    try { setInsp(await api<Inspection>(`/inspections/${id}`)); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  if (loading && !insp) return <Screen><View style={{ padding: S.md }}><Skeleton height={120} /><Skeleton /><Skeleton /></View></Screen>;
  if (!insp) return <Screen><View style={{ padding: S.md }}>{error ? <ErrorBox message={error} onRetry={load} /> : null}<EmptyState icon="clipboard" title="Inspection not found" /></View></Screen>;
  // Backend returns result_value/remark on each checkpoint (no separate
  // results[] array) — read them from the checkpoint itself (QA-06).
  const resultOf = (cpId: string) => insp.checkpoints?.find((c) => c.checkpoint_id === cpId);
  return (
    <Screen><FlatList data={(insp.checkpoints ?? []).filter((c) => c.is_enabled !== false)} keyExtractor={(c) => c.checkpoint_id} contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
      ListHeaderComponent={<>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
          <Text style={{ color: C.text, fontSize: 22, fontWeight: '700', letterSpacing: -0.4, lineHeight: 27, fontVariant: ['tabular-nums'], flex: 1 }} numberOfLines={2} ellipsizeMode="tail">{insp.inspection_number || insp.id.slice(0, 8)}</Text>
          <StatusPill status={insp.status} />
        </View>
        <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{insp.machine?.name || insp.machine_name || ''}{insp.area_name ? ` · ${insp.area_name}` : ''}{insp.batch_lot ? ` · Lot ${insp.batch_lot}` : ''}{(insp.inspector?.full_name || insp.inspector_name) ? ` · ${insp.inspector?.full_name || insp.inspector_name}` : ''}</Text>
        {(insp.status_reasons ?? []).map((r, i) => (
          <View key={`${r.code}-${i}`} style={{ flexDirection: 'row', gap: 7, marginTop: 6, alignItems: 'flex-start' }}>
            <Icon name="alert" size={16} color={C.amberDark} />
            <Text style={{ color: C.amberDark, fontWeight: '600', flex: 1, lineHeight: 19 }}>{r.message}</Text>
          </View>))}
        {(insp.barcodes ?? []).length ? <Card style={{ marginTop: S.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <Icon name="barcode" size={19} color={C.primary} />
            <Text style={{ color: C.text, fontWeight: '800' }}>Barcodes</Text>
          </View>
          {(insp.barcodes ?? []).map((b, i) => <Text key={i} style={{ color: C.muted, marginTop: 4, lineHeight: 19, fontVariant: ['tabular-nums'] }}>{b.barcode_type}: {b.value} ({b.scan_source}){b.validation_status ? ` · ${b.validation_status}` : ''}</Text>)}
        </Card> : null}
        {(insp.photos ?? []).length ? <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: S.md }}>
          {(insp.photos ?? []).map((p) => {
            const uri = p.url ? (p.url.startsWith('http') ? p.url : `${base}${p.url}`) : `${base}/photos/${p.id}/content`;
            return <Pressable key={p.id} accessibilityRole="button" accessibilityLabel={`Open photo, ${p.photo_type}`} style={{ width: '31.5%', minWidth: 48, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri, title: p.photo_type } })}>
              <AuthImage uri={uri} style={{ width: '100%', aspectRatio: 1, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} /></Pressable>;
          })}
        </View> : null}
        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>Checkpoints</SectionTitle>
      </>}
      ListEmptyComponent={<EmptyState icon="file" title="No checkpoints recorded" />}
      ListFooterComponent={(insp.reviews ?? []).length ? <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}><Icon name="shieldCheck" size={19} color={C.primary} /><Text style={{ color: C.text, fontWeight: '800' }}>Reviews</Text></View>
        {(insp.reviews ?? []).map((r) => <Text key={r.id} style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{r.action} — {r.reviewer_name || ''}{r.comment ? `: “${r.comment}”` : ''}</Text>)}
      </Card> : null}
      renderItem={({ item }) => {
        const r = resultOf(item.checkpoint_id);
        return <Card style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <IconTile name={r?.result_value === 'OK' ? 'checkCircle' : r?.result_value === 'NG' ? 'xCircle' : 'circle'} size={42} iconSize={21}
            bg={r?.result_value === 'OK' ? C.okBg : r?.result_value === 'NG' ? C.ngBg : C.surfaceMuted}
            color={r?.result_value === 'OK' ? C.ok : r?.result_value === 'NG' ? C.ng : C.faint} />
          <View style={{ flex: 1 }}><Text style={{ color: C.text, fontWeight: '700', lineHeight: 20 }} numberOfLines={3} ellipsizeMode="tail">{item.code} — {item.label}</Text>
            {r?.remark ? <Text style={{ color: C.muted, marginTop: 2, lineHeight: 19 }}>“{r.remark}”</Text> : null}</View>
          {r?.result_value ? <StatusPill status={r.result_value} /> : null}
        </Card>;
      }} /></Screen>
  );
}
