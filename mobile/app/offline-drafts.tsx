/** Screen 27 — Offline drafts + outbox queue (queued/failed/conflict, manual retry) */
import React, { useState } from 'react';
import { Alert, FlatList, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, SectionTitle, StatusPill } from '../src/components/ui';
import { C, S } from '../src/theme';
import { offlineDisplayStatus } from '../src/lib/outbox';
import { missingItems } from '../src/lib/completeness';
import { formatDateTimeIST } from '../src/lib/dates';
import { draftLabel } from '../src/lib/draftLabel';

export default function OfflineDrafts() {
  const { drafts, outbox, syncNow, retryOutboxOp, setDraft, canInspect } = useApp(); const router = useRouter();
  const [busy, setBusy] = useState(false);
  const sync = async () => { setBusy(true); const r = await syncNow(); setBusy(false); Alert.alert('Sync', r.message); };
  return (
    <Screen><FlatList data={drafts} keyExtractor={(d) => d.localId} contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}
      ListHeaderComponent={<>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4 }}>Offline drafts & sync</Text>
        <Text style={{ color: C.muted, marginVertical: 6, lineHeight: 20 }}>Drafts live on this device. Queued submissions are <Text style={{ color: C.amberDark, fontWeight: '800' }}>never approved</Text> until the server confirms.</Text>
        <PrimaryButton title={busy ? 'Syncing…' : `Sync now (${outbox.length} queued)`} icon="sync" onPress={sync} loading={busy} />
        {outbox.length ? <Card style={{ marginTop: S.md }}>
          <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Sync queue</Text>
          {outbox.map((op) => (
            <View key={op.id} style={{ paddingVertical: 8, borderTopWidth: 1, borderColor: C.border }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <Text style={{ color: C.text, fontWeight: '700' }}>{op.kind.replace(/_/g, ' ')}</Text>
                <StatusPill status={op.state === 'queued' ? 'QUEUED' : op.state.toUpperCase()} />
              </View>
              <Text style={{ color: C.muted, fontSize: 12, marginTop: 3 }}>Attempts {op.attempts}{op.lastError ? ` · ${op.lastError}` : ''}</Text>
              {(op.state === 'failed' || op.state === 'conflict') ? <View style={{ marginTop: 6 }}><GhostButton title="Retry this item" icon="sync" onPress={() => retryOutboxOp(op.id)} /></View> : null}
            </View>))}
        </Card> : null}
        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>Drafts on this device ({drafts.length})</SectionTitle>
      </>}
      ListEmptyComponent={<EmptyState icon="wifiOff" title="No local drafts" hint={canInspect ? 'Start an inspection — it auto-saves here while you work.' : 'No drafts on this device.'} actionTitle={canInspect ? 'Scan machine QR' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} />}
      renderItem={({ item }) => (
        <Card style={{ marginBottom: S.sm }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Text style={{ color: C.text, fontWeight: '800', flex: 1 }} numberOfLines={2} ellipsizeMode="tail">{draftLabel(item)}</Text>
            <StatusPill status={item.queuedSubmit ? 'QUEUED' : 'DRAFT'} />
          </View>
          <Text style={{ color: item.queuedSubmit ? C.amberDark : C.muted, fontWeight: '700', marginTop: 4, fontSize: 12 }}>{offlineDisplayStatus(!!item.queuedSubmit)}</Text>
          <Text style={{ color: C.muted, marginTop: 3 }}>Lot {item.batchLot || '—'} · {Object.keys(item.results).length} checkpoint(s) · {item.photoUris.length} photo(s) · {formatDateTimeIST(item.updatedAt)}</Text>
          {missingItems(item).length ? <Text style={{ color: C.amberDark, fontWeight: '600', marginTop: 4, fontSize: 12, lineHeight: 17 }}>Missing: {missingItems(item).join(', ')}</Text> : null}
          <View style={{ marginTop: S.sm }}><GhostButton title="Resume draft" icon="arrowRight" onPress={() => { setDraft(item); router.push(item.serverId ? '/summary' : '/part-info'); }} /></View>
        </Card>)} /></Screen>
  );
}
