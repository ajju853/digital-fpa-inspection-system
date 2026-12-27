/** Screen 25 — Pending: inspector drafts / QE-QM review queue with approve/reject */
import React, { useCallback, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useFocusEffect, useNavigation, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';
import { draftLabel } from '../../src/lib/draftLabel';

export default function Pending() {
  const { isReviewer, canInspect, drafts, user } = useApp(); const router = useRouter(); const navigation = useNavigation();
  const [items, setItems] = useState<Inspection[]>([]); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [comment, setComment] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!isReviewer && !canInspect) { setItems([]); setLoading(false); return; }
    setLoading(true); setError('');
    try {
      const d = isReviewer ? await api<any>('/reviews/queue') : await api<any>('/inspections?status=DRAFT&limit=50');
      setItems(d.data ?? d ?? []);
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [isReviewer, canInspect]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Header carries the title — no duplicate heading in the body.
  useFocusEffect(useCallback(() => {
    navigation.setOptions({ title: isReviewer ? 'Review queue' : 'Pending drafts' });
  }, [navigation, isReviewer]));
  const review = async (id: string, action: string) => {
    const c = (comment[id] || '').trim();
    if (!c) return showAlert('Comment required', 'Review actions need a comment (audit trail).');
    if (busyId) return; setBusyId(id);
    try { await api(`/inspections/${id}/reviews`, { method: 'POST', body: { action, comment: c } }); showAlert('Done', `Review recorded: ${action}`); load(); }
    catch (e: any) { showAlert('Review failed', safeErrorMessage(e)); }
    finally { setBusyId(null); }
  };
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md, paddingBottom: 104 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
        ListHeaderComponent={<>
          <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>{isReviewer ? 'REJECTED + UNDER REVIEW awaiting your decision. You cannot review your own inspection.' : canInspect ? `${drafts.length} local draft(s) on this device.` : 'Administrator accounts do not create or review inspections. User & system management is on the web portal.'}</Text>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
          {!isReviewer ? <View style={{ marginBottom: S.md, alignSelf: 'flex-start' }}><GhostButton size="small" title="Offline drafts & sync queue" icon="wifiOff" onPress={() => router.push('/offline-drafts')} /></View> : null}
        </>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : <EmptyState icon="checkCircle" title={isReviewer ? 'Queue clear' : 'No pending drafts'} hint={isReviewer ? 'Nothing waiting for review.' : 'Start a new inspection from Home.'} />}
        renderItem={({ item }) => (
          <Card style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
              <Text style={{ color: C.text, fontWeight: '800', fontVariant: ['tabular-nums'], flexShrink: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.inspection_number || draftLabel(item as any)}</Text><StatusPill status={item.status} />
            </View>
            <Text style={{ color: C.muted, marginTop: 4 }} numberOfLines={2} ellipsizeMode="tail">{item.machine?.name || item.machine_name || ''}{(item.inspector?.full_name || item.inspector_name) ? ` · by ${item.inspector?.full_name || item.inspector_name}` : ''}{item.created_at ? ` · ${formatDateTimeIST(item.created_at)}` : ''}</Text>
            <View style={{ marginTop: S.sm, alignSelf: 'flex-start' }}><GhostButton size="small" title="Open detail" icon="file" onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} /></View>
            {isReviewer && item.inspector?.id && user?.id && item.inspector.id === user.id ?
              <Text style={{ color: C.amberDark, fontWeight: '700', marginTop: S.sm }}>Your own inspection — another QE/QM must review it (four-eyes).</Text> : null}
            {isReviewer && !(item.inspector?.id && user?.id && item.inspector.id === user.id) ? <>
              <View style={{ marginTop: S.sm }}><Field label="Review comment (required)" value={comment[item.id] || ''} onChangeText={(t: string) => setComment({ ...comment, [item.id]: t })} placeholder="Reason for decision…" /></View>
              <View style={{ flexDirection: 'row', gap: S.sm }}>
                <View style={{ flex: 1 }}><PrimaryButton title="Approve" icon="check" loading={busyId === item.id} disabled={!!busyId} onPress={() => review(item.id, 'APPROVE')} /></View>
                <View style={{ flex: 1 }}><PrimaryButton title="Request revision" icon="sync" danger disabled={!!busyId} onPress={() => review(item.id, 'REQUEST_REVISION')} /></View>
              </View>
              <View style={{ marginTop: S.sm }}><GhostButton title="Confirm rejection" icon="x" danger onPress={() => review(item.id, 'REJECT_CONFIRM')} /></View>
            </> : null}
          </Card>)} />
    </Screen>
  );
}
