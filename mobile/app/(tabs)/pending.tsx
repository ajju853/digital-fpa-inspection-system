/** Screen 25 — Pending: inspector drafts / QE-QM review queue with approve/reject */
import React, { useCallback, useState } from 'react';
import { Alert, FlatList, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';

export default function Pending() {
  const { isReviewer, drafts } = useApp(); const router = useRouter();
  const [items, setItems] = useState<Inspection[]>([]); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [comment, setComment] = useState<Record<string, string>>({});
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const d = isReviewer ? await api<any>('/reviews/queue') : await api<any>('/inspections?status=DRAFT&limit=50');
      setItems(d.data ?? d ?? []);
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [isReviewer]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const review = async (id: string, action: string) => {
    const c = (comment[id] || '').trim();
    if (!c) return Alert.alert('Comment required', 'Review actions need a comment (audit trail).');
    try { await api(`/inspections/${id}/reviews`, { method: 'POST', body: { action, comment: c } }); Alert.alert('Done', `Review recorded: ${action}`); load(); }
    catch (e: any) { Alert.alert('Review failed', safeErrorMessage(e)); }
  };
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
        ListHeaderComponent={<>
          <Text style={{ color: C.text, fontSize: 20, fontWeight: '900', marginBottom: 4 }}>{isReviewer ? 'Review queue' : 'Pending drafts'}</Text>
          <Text style={{ color: C.muted, marginBottom: S.md }}>{isReviewer ? 'REJECTED + UNDER REVIEW awaiting your decision. You cannot review your own inspection.' : `${drafts.length} local draft(s) on this device.`}</Text>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
          {!isReviewer ? <View style={{ marginBottom: S.md }}><GhostButton title="Offline drafts & sync queue" onPress={() => router.push('/offline-drafts')} /></View> : null}
        </>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : <EmptyState glyph="✅" title={isReviewer ? 'Queue clear' : 'No pending drafts'} hint={isReviewer ? 'Nothing waiting for review.' : 'Start a new inspection from Home.'} />}
        renderItem={({ item }) => (
          <Card style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
              <Text style={{ color: C.text, fontWeight: '800' }}>{item.inspection_number || item.id.slice(0, 8)}</Text><StatusPill status={item.status} />
            </View>
            <Text style={{ color: C.muted, marginTop: 4 }}>{item.machine_name || ''}{item.inspector_name ? ` · by ${item.inspector_name}` : ''}{item.created_at ? ` · ${new Date(item.created_at).toLocaleString()}` : ''}</Text>
            <View style={{ marginTop: S.sm }}><GhostButton title="Open detail" onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} /></View>
            {isReviewer ? <>
              <View style={{ marginTop: S.sm }}><Field label="Review comment (required)" value={comment[item.id] || ''} onChangeText={(t: string) => setComment({ ...comment, [item.id]: t })} placeholder="Reason for decision…" /></View>
              <View style={{ flexDirection: 'row', gap: S.sm }}>
                <View style={{ flex: 1 }}><PrimaryButton title="Approve" onPress={() => review(item.id, 'APPROVE')} /></View>
                <View style={{ flex: 1 }}><PrimaryButton title="Request revision" danger onPress={() => review(item.id, 'REQUEST_REVISION')} /></View>
              </View>
              <View style={{ marginTop: S.sm }}><GhostButton title="Confirm rejection" onPress={() => review(item.id, 'REJECT_CONFIRM')} /></View>
            </> : null}
          </Card>)} />
    </Screen>
  );
}
