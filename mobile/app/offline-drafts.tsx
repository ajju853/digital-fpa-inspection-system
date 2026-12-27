/** Screen 27 — Offline drafts + outbox queue (queued/failed/conflict, manual retry).
 * Obsidian & Acid-Lime: amber pending banner, white draft cards with
 * black Sync / red-outline Discard, lime Sync All. */
import React, { useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, SectionTitle, StatusPill } from '../src/components/ui';
import { C, R, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { offlineDisplayStatus } from '../src/lib/outbox';
import { missingItems } from '../src/lib/completeness';
import { formatDateTimeIST } from '../src/lib/dates';
import { draftLabel } from '../src/lib/draftLabel';

export default function OfflineDrafts() {
  const { drafts, outbox, syncNow, retryOutboxOp, setDraft, canInspect, pendingSync, discardDraft, voiceQueue } = useApp(); const router = useRouter();
  const [busy, setBusy] = useState(false);
  const sync = async () => { setBusy(true); const r = await syncNow(); setBusy(false); showAlert('Sync', r.message); };
  const confirmDiscard = (localId: string, label: string) => showAlert(
    'Discard this draft?',
    `${label}\n\nThis permanently deletes the local draft, its queued sync items and voice remarks from this device. Anything already on the server stays there.`,
    [{ text: 'Cancel', style: 'cancel' },
     { text: 'Discard draft', style: 'destructive', onPress: () => discardDraft(localId) }]);
  const queuedDrafts = drafts.filter((d) => d.queuedSubmit);
  const plainDrafts = drafts.filter((d) => !d.queuedSubmit);
  type Row = { type: 'header'; key: string; label: string } | { type: 'draft'; key: string; item: typeof drafts[number] };
  const rows: Row[] = [
    ...(queuedDrafts.length ? [{ type: 'header' as const, key: 'h-queued', label: `Queued for sync (${queuedDrafts.length}) — not approved` },
      ...queuedDrafts.map((item) => ({ type: 'draft' as const, key: item.localId, item }))] : []),
    ...(plainDrafts.length ? [{ type: 'header' as const, key: 'h-drafts', label: `Drafts on this device (${plainDrafts.length}) — not queued` },
      ...plainDrafts.map((item) => ({ type: 'draft' as const, key: item.localId, item }))] : []),
  ];
  return (
    <Screen><FlatList data={rows} keyExtractor={(r) => r.key} contentContainerStyle={{ padding: S.md, paddingBottom: 115 }}
      ListHeaderComponent={<>
        {/* Amber pending banner — real pending counts, never "approved". */}
        <View accessible accessibilityLabel={pendingSync.hasPending
            ? `Pending sync, not approved. ${pendingSync.drafts} unsynced drafts, ${pendingSync.outbox} queued sync items, ${pendingSync.voice} voice remarks.`
            : 'Nothing pending sync.'}
          style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, padding: S.md, marginBottom: S.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <Icon name="alert" size={18} color={C.amberDark} />
            <Text style={{ color: C.amberDark, fontWeight: '800', letterSpacing: 0.4, flex: 1 }}>
              {pendingSync.hasPending ? 'PENDING SYNC — NOT APPROVED' : 'ALL SYNCED'}
            </Text>
          </View>
          <Text style={{ color: C.amberDark, marginTop: 6, lineHeight: 20 }}>
            {pendingSync.hasPending
              ? `${pendingSync.drafts} unsynced draft(s) · ${pendingSync.outbox} queued sync item(s) · ${pendingSync.voice} voice remark(s). Queued submissions are never approved until the server confirms — logging out will warn before deleting these.`
              : 'Drafts live on this device. Queued submissions are never approved until the server confirms.'}
          </Text>
        </View>
        <PrimaryButton title={busy ? 'Syncing…' : `Sync All Now (${pendingSync.total} pending)`} icon="sync" onPress={sync} loading={busy} />
        {voiceQueue.length ? <Text style={{ color: C.muted, marginTop: 4 }}>{voiceQueue.length} voice remark(s) queued for sync.</Text> : null}
        {outbox.length ? <Card style={{ marginTop: S.md }}>
          <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Sync queue</Text>
          {outbox.map((op) => (
            <View key={op.id} style={{ paddingVertical: 8, borderTopWidth: 1, borderColor: C.border }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
                <Text style={{ color: C.text, fontWeight: '700', flex: 1, lineHeight: 20 }}>{op.kind.replace(/_/g, ' ')}</Text>
                <StatusPill status={op.state === 'queued' ? 'QUEUED' : op.state.toUpperCase()} />
              </View>
              <Text style={{ color: C.muted, fontSize: 12, marginTop: 3, lineHeight: 17 }}>Attempts {op.attempts}{op.lastError ? ` · ${op.lastError}` : ''}</Text>
              {(op.state === 'failed' || op.state === 'conflict') ? <View style={{ marginTop: 6, alignSelf: 'flex-start' }}><GhostButton size="small" title="Retry this item" icon="sync" onPress={() => retryOutboxOp(op.id)} /></View> : null}
            </View>))}
        </Card> : null}
      </>}
      ListEmptyComponent={<EmptyState icon="wifiOff" title="No local drafts" hint={canInspect ? 'Start an inspection — it auto-saves here while you work.' : 'No drafts on this device.'} actionTitle={canInspect ? 'Scan machine QR' : undefined} onAction={canInspect ? () => router.push('/scan-qr') : undefined} />}
      renderItem={({ item: row }) => row.type === 'header' ? (
        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>{row.label}</SectionTitle>
      ) : (() => { const item = row.item; return (
        <View style={{ marginBottom: S.sm, backgroundColor: '#FFFFFF', borderRadius: 24, padding: S.lg, borderWidth: item.queuedSubmit ? 1.5 : 1, borderColor: item.queuedSubmit ? C.amber : '#E3E5E0' }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
            <Text style={{ color: '#14161A', fontWeight: '800', fontSize: 16, flex: 1, lineHeight: 21 }} numberOfLines={3} ellipsizeMode="tail">{draftLabel(item)}</Text>
            <StatusPill status={item.queuedSubmit ? 'QUEUED' : 'DRAFT'} />
          </View>
          <Text style={{ color: item.queuedSubmit ? '#B54708' : '#4B524B', fontWeight: '700', marginTop: 4, fontSize: 12 }}>{offlineDisplayStatus(!!item.queuedSubmit)}</Text>
          <Text style={{ color: '#5A6577', marginTop: 3, lineHeight: 20 }}>Lot {item.batchLot || '—'} · {Object.keys(item.results).length}/{item.checkpoints.length} checkpoint(s) · {item.photoUris.length} photo(s) ({item.photoUris.filter((p) => !p.serverPhotoId).length} local-only) · {formatDateTimeIST(item.updatedAt)}</Text>
          {item.syncConflict ? <Text accessibilityLiveRegion="polite" style={{ color: '#B42318', fontWeight: '800', marginTop: 6, lineHeight: 18 }}>
            {`Sync conflict — draft kept on this device: ${item.syncConflict}`}
          </Text> : null}
          {missingItems(item).length ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8 }} accessibilityLabel={`Missing: ${missingItems(item).join(', ')}`}>
              {missingItems(item).map((m) => (
                <View key={m} style={{ backgroundColor: '#FEF3C7', borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
                  <Text style={{ color: '#92400E', fontWeight: '700', fontSize: 11.5 }}>Missing: {m}</Text>
                </View>))}
            </View>) : null}
          <View style={{ marginTop: S.md, flexDirection: 'row', gap: S.sm }}>
            <Pressable accessibilityRole="button" accessibilityLabel={`Sync now, ${draftLabel(item)}`}
              accessibilityState={{ disabled: busy }} disabled={busy} onPress={sync}
              style={({ pressed }) => ({ flex: 1, minHeight: 48, borderRadius: R.pill, backgroundColor: '#14161A', alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, opacity: busy ? 0.5 : pressed ? 0.85 : 1 })}>
              {busy ? <ActivityIndicator color="#FFFFFF" /> : <>
                <Icon name="sync" size={16} color="#FFFFFF" />
                <Text style={{ color: '#FFFFFF', fontWeight: '800', fontSize: 13 }}>Sync now</Text></>}
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel={`Discard draft, ${draftLabel(item)}`}
              onPress={() => confirmDiscard(item.localId, draftLabel(item))}
              style={({ pressed }) => ({ minHeight: 48, borderRadius: R.pill, borderWidth: 1.5, borderColor: C.ng, paddingHorizontal: 18, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
              <Text style={{ color: '#B42318', fontWeight: '800', fontSize: 13 }}>Discard</Text>
            </Pressable>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={`Resume draft, ${draftLabel(item)}`}
            onPress={() => { setDraft(item); router.push(item.part && item.revision ? '/summary' : '/part-info'); }}
            style={({ pressed }) => ({ minHeight: 48, marginTop: S.sm, borderRadius: R.pill, borderWidth: 1, borderColor: '#E5E9F2', alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, opacity: pressed ? 0.8 : 1 })}>
            <Text style={{ color: '#14161A', fontWeight: '800', fontSize: 13 }}>Resume draft</Text>
            <Icon name="arrowRight" size={16} color="#14161A" />
          </Pressable>
        </View>); })()} /></Screen>
  );
}
