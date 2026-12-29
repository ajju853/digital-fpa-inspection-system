/** Screen 27 — Offline drafts + outbox queue (queued/failed/conflict, manual retry).
 * Obsidian & Acid-Lime: amber pending banner, white draft cards with
 * black Sync / red-outline Discard, lime Sync All. */
import React, { useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, GhostButton, Screen, SectionTitle, StatusPill } from '../src/components/ui';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import { C, FONT, R, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { offlineDisplayStatus } from '../src/lib/outbox';
import { missingItems } from '../src/lib/completeness';
import { formatDateTimeIST } from '../src/lib/dates';
import { draftLabel } from '../src/lib/draftLabel';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

export default function OfflineDrafts() {
  const { drafts, outbox, syncNow, retryOutboxOp, setDraft, canInspect, pendingSync, discardDraft, voiceQueue } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const { isDaylight } = useTheme();
  const pending = pendingSync.hasPending;
  // Per-draft busy: only the tapped draft (or Sync All) shows the
  // spinner/label; every other action disables so discard/resume can't
  // race a sync of the same draft.
  const [busyId, setBusyId] = useState<string | null>(null);
  const [discardingId, setDiscardingId] = useState<string | null>(null);
  const busy = busyId !== null;
  const sync = async (id: string) => {
    if (busyId || discardingId) return;
    setBusyId(id);
    try { const r = await syncNow(); showAlert('Sync', r.message); }
    finally { setBusyId(null); }
  };
  const confirmDiscard = (localId: string, label: string) => {
    if (busyId || discardingId) return;
    showAlert(
    'Discard this draft?',
    `${label}\n\nThis permanently deletes the local draft, its queued sync items and voice remarks from this device. Anything already on the server stays there.`,
    [{ text: 'Cancel', style: 'cancel' },
     { text: 'Discard draft', style: 'destructive', onPress: () => {
        setDiscardingId(localId);
        try { discardDraft(localId); } finally { setDiscardingId(null); }
      } }]);
  };
  const queuedDrafts = drafts.filter((d) => d.queuedSubmit);
  const plainDrafts = drafts.filter((d) => !d.queuedSubmit);
  type Row = { type: 'header'; key: string; label: string } | { type: 'draft'; key: string; item: typeof drafts[number] };
  const rows: Row[] = [
    ...(queuedDrafts.length ? [{ type: 'header' as const, key: 'h-queued', label: `Queued for sync (${queuedDrafts.length}) — not approved` },
      ...queuedDrafts.map((item) => ({ type: 'draft' as const, key: item.localId, item }))] : []),
    ...(plainDrafts.length ? [{ type: 'header' as const, key: 'h-drafts', label: `Drafts on this device (${plainDrafts.length}) — not queued` },
      ...plainDrafts.map((item) => ({ type: 'draft' as const, key: item.localId, item }))] : []),
  ];
  const counters = [
    { label: 'DRAFTS', value: pendingSync.drafts },
    { label: 'OUTBOX', value: pendingSync.outbox },
    { label: 'VOICE', value: pendingSync.voice },
  ];
  return (
    <Screen>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: S.md, paddingTop: insets.top + 8, paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel="Go back" hitSlop={6} onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38, borderRadius: 12, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1} style={{ color: C.text, fontFamily: FONT.heading, fontSize: 19, letterSpacing: -0.35, lineHeight: 24, includeFontPadding: false }}>Offline drafts</Text>
          <Text numberOfLines={1} style={{ color: C.muted, fontSize: 10.5, lineHeight: 14, includeFontPadding: false }}>Local vault & sync queue</Text>
        </View>
        <View accessible accessibilityLabel={pending ? `${pendingSync.total} pending sync, not approved` : 'Synced, nothing pending'}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 5, borderRadius: 999, borderWidth: 1, paddingHorizontal: 10, paddingVertical: 5,
            backgroundColor: pending ? C.amberBg : C.okBg, borderColor: pending ? C.amber : C.ok }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: pending ? C.amberDark : C.okDark }} />
          <Text style={{ color: pending ? C.amberDark : C.okDark, fontFamily: FONT.semibold, fontSize: 11.5, lineHeight: 15, includeFontPadding: false, fontVariant: ['tabular-nums'] }}>
            {pending ? `${pendingSync.total} pending` : 'Synced'}
          </Text>
        </View>
      </View>
      <FlatList data={rows} keyExtractor={(r) => r.key}
      initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
      updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: insets.bottom + 40 }}
      ListHeaderComponent={<>
        {/* Obsidian vault hero — real 3-queue counters, never "approved". */}
        <View accessible accessibilityLabel={pending
            ? `Pending sync, not approved. ${pendingSync.drafts} unsynced drafts, ${pendingSync.outbox} queued sync items, ${pendingSync.voice} voice remarks.`
            : 'Vault up to date. Nothing queued for upload.'}
          style={{ backgroundColor: isDaylight ? '#121412' : '#171A17', borderWidth: 1, borderColor: isDaylight ? '#121412' : '#262B26', borderRadius: 16, padding: 14, marginBottom: 10 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
            <View style={{ width: 36, height: 36, borderRadius: 10, alignItems: 'center', justifyContent: 'center', borderWidth: 1,
              backgroundColor: pending ? 'rgba(251,191,36,0.14)' : 'rgba(74,222,128,0.14)', borderColor: pending ? 'rgba(251,191,36,0.4)' : 'rgba(74,222,128,0.4)' }}>
              <Icon name={pending ? 'alertTriangle' : 'check'} size={18} color={pending ? '#FBBF24' : '#4ADE80'} />
            </View>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text numberOfLines={1} style={{ color: '#FFFFFF', fontFamily: FONT.heading, fontSize: 15.5, lineHeight: 20, includeFontPadding: false }}>
                {pending ? 'Pending sync — not approved' : 'Vault up to date'}
              </Text>
              <Text numberOfLines={1} style={{ color: '#9CA39C', fontSize: 11.5, lineHeight: 15, includeFontPadding: false }}>
                {pending ? 'Queued work waits for server confirmation' : 'Nothing queued for upload'}
              </Text>
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel={pending ? `Sync all now, ${pendingSync.total} pending` : 'Sync, nothing pending'}
              accessibilityState={{ disabled: !pending || busy, busy: busyId === 'all' }} disabled={!pending || busy} onPress={() => sync('all')}
              style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 48, borderRadius: 10, paddingHorizontal: 12,
                backgroundColor: pending ? '#DCFF00' : '#232823', borderWidth: 1, borderColor: pending ? '#DCFF00' : '#2E332E', opacity: pressed ? 0.85 : 1 })}>
              {busyId === 'all' ? <ActivityIndicator size="small" color="#121412" /> : <Icon name="sync" size={15} color={pending ? '#121412' : '#9CA39C'} />}
              <Text style={{ color: pending ? '#121412' : '#9CA39C', fontFamily: FONT.semibold, fontSize: 12.5, lineHeight: 16, includeFontPadding: false }}>
                {busyId === 'all' ? 'Syncing…' : pending ? 'Sync all' : 'Sync'}
              </Text>
            </Pressable>
          </View>
          <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
            {counters.map((c) => (
              <View key={c.label} accessible accessibilityLabel={`${c.label.toLowerCase()} ${c.value}`}
                style={{ flex: 1, borderRadius: 10, borderWidth: 1, borderColor: '#262B26', backgroundColor: '#1A1E1A', paddingHorizontal: 10, paddingVertical: 8 }}>
                <Text style={{ color: '#9CA39C', fontFamily: FONT.mono, fontSize: 9.5, letterSpacing: 0.8, lineHeight: 13, includeFontPadding: false }}>{c.label}</Text>
                <Text style={{ color: c.value > 0 ? '#FBBF24' : '#FFFFFF', fontFamily: FONT.heading, fontSize: 17, lineHeight: 22, includeFontPadding: false, fontVariant: ['tabular-nums'] }}>{c.value}</Text>
              </View>
            ))}
          </View>
        </View>
        <View style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 12, paddingHorizontal: 11, paddingVertical: 9, marginBottom: S.md }}>
          <Icon name="info" size={15} color={C.muted} />
          <Text style={{ flex: 1, color: C.muted, fontSize: 11.5, lineHeight: 16, includeFontPadding: false }}>
            Queued submissions stay <Text style={{ color: C.text, fontFamily: FONT.semibold }}>unapproved</Text> until the server confirms.
          </Text>
        </View>
        {outbox.length ? <Card style={{ marginTop: S.md }}>
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', marginBottom: 6 }}>Sync queue</Text>
          {outbox.map((op) => (
            <View key={op.id} style={{ paddingVertical: 8, borderTopWidth: 1, borderColor: C.border }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
                <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{op.kind.replace(/_/g, ' ')}</Text>
                <StatusPill status={op.state === 'queued' ? 'QUEUED' : op.state.toUpperCase()} />
              </View>
              <Text style={{ color: C.muted, fontSize: 12, marginTop: 3, lineHeight: 17 }}>Attempts {op.attempts}{op.lastError ? ` · ${op.lastError}` : ''}</Text>
              {(op.state === 'failed' || op.state === 'conflict') ? <View style={{ marginTop: 6, alignSelf: 'flex-start' }}><GhostButton size="small" title="Retry this item" icon="sync" onPress={() => retryOutboxOp(op.id)} /></View> : null}
            </View>))}
        </Card> : null}
      </>}
      ListEmptyComponent={
        <View accessible accessibilityLabel="Device queue is clear" style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, paddingHorizontal: 20, paddingVertical: 28, alignItems: 'center' }}>
          <View style={{ width: 52, height: 52, borderRadius: 14, backgroundColor: C.okBg, borderWidth: 1, borderColor: C.ok, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="checkCircle" size={26} color={C.okDark} />
          </View>
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontSize: 16, lineHeight: 21, includeFontPadding: false, marginTop: 14, textAlign: 'center' }}>Device queue is clear</Text>
          <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 18, includeFontPadding: false, marginTop: 5, textAlign: 'center' }}>
            In-progress inspections auto-save here so nothing is lost if signal drops.
          </Text>
          {canInspect ? (
            <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR" onPress={() => router.push('/(tabs)/scan')}
              style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 7, minHeight: 48, borderRadius: 12, backgroundColor: '#DCFF00', paddingHorizontal: 16, marginTop: 16, opacity: pressed ? 0.85 : 1 })}>
              <Icon name="qr" size={16} color="#121412" />
              <Text style={{ color: '#121412', fontFamily: FONT.semibold, fontSize: 13, lineHeight: 17, includeFontPadding: false }}>Scan machine QR</Text>
            </Pressable>
          ) : (
            <View style={{ borderRadius: 999, borderWidth: 1, borderColor: C.border, backgroundColor: C.surfaceMuted, paddingHorizontal: 12, paddingVertical: 6, marginTop: 16 }}>
              <Text style={{ color: C.muted, fontFamily: FONT.mono, fontSize: 10, letterSpacing: 0.6, lineHeight: 14, includeFontPadding: false }}>READ-ONLY ROLE · VIEW MODE</Text>
            </View>
          )}
        </View>}
      renderItem={({ item: row }) => row.type === 'header' ? (
        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>{row.label}</SectionTitle>
      ) : (() => { const item = row.item; return (
        <View style={{ marginBottom: S.sm, backgroundColor: C.card, borderRadius: 16, padding: S.lg, borderWidth: item.queuedSubmit ? 1.5 : 1, borderColor: item.queuedSubmit ? C.amber : C.border }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16, flex: 1, lineHeight: 21 }} numberOfLines={3} ellipsizeMode="tail">{draftLabel(item)}</Text>
            <StatusPill status={item.queuedSubmit ? 'QUEUED' : 'DRAFT'} />
          </View>
          <Text style={{ color: item.queuedSubmit ? C.orangeDark : C.muted, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 4, fontSize: 12 }}>{offlineDisplayStatus(!!item.queuedSubmit)}</Text>
          <Text style={{ color: C.muted, marginTop: 3, lineHeight: 20 }}>Lot {item.batchLot || '—'} · {Object.keys(item.results).length}/{item.checkpoints.length} checkpoint(s) · {item.photoUris.length} photo(s) ({item.photoUris.filter((p) => !p.serverPhotoId).length} local-only) · {formatDateTimeIST(item.updatedAt)}</Text>
          {item.syncConflict ? <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: 6, lineHeight: 18 }}>
            {`Sync conflict — draft kept on this device: ${item.syncConflict}`}
          </Text> : null}
          {missingItems(item).length ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8 }} accessibilityLabel={`Missing: ${missingItems(item).join(', ')}`}>
              {missingItems(item).slice(0, 3).map((m) => (
                <View key={m} style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, maxWidth: '100%' }}>
                  <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11.5, flexShrink: 1, lineHeight: 16 }}>Missing: {m}</Text>
                </View>))}
              {missingItems(item).length > 3 ? (
                <View style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
                  <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11.5, lineHeight: 16 }}>+{missingItems(item).length - 3} more missing</Text>
                </View>) : null}
            </View>) : null}
          <View style={{ marginTop: S.md, flexDirection: 'row', gap: S.sm }}>
            <Pressable accessibilityRole="button" accessibilityLabel={`Sync now, ${draftLabel(item)}`}
              accessibilityState={{ disabled: busy || !!discardingId, busy: busyId === item.localId }} disabled={busy || !!discardingId} onPress={() => sync(item.localId)}
              style={({ pressed }) => ({ flex: 1, minHeight: 48, borderRadius: R.pill, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, opacity: busy && busyId !== item.localId ? 0.5 : pressed ? 0.85 : 1 })}>
              {busyId === item.localId ? <><ActivityIndicator color={C.bg} /><Text numberOfLines={2} style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, flexShrink: 1, textAlign: 'center' }}>Syncing this draft…</Text></> : <>
                <Icon name="sync" size={16} color={C.bg} />
                <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{busy ? 'Syncing…' : 'Sync now'}</Text></>}
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel={`Discard draft, ${draftLabel(item)}`}
              accessibilityState={{ disabled: busy || !!discardingId, busy: discardingId === item.localId }}
              disabled={busy || !!discardingId}
              onPress={() => confirmDiscard(item.localId, draftLabel(item))}
              style={({ pressed }) => ({ minHeight: 48, borderRadius: R.pill, borderWidth: 1.5, borderColor: C.ng, paddingHorizontal: 18, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 6, opacity: busy || discardingId ? 0.5 : pressed ? 0.8 : 1 })}>
              {discardingId === item.localId ? <ActivityIndicator color={C.ngDark} /> : null}
              <Text style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{discardingId === item.localId ? 'Discarding…' : 'Discard'}</Text>
            </Pressable>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={`Resume draft, ${draftLabel(item)}`}
            accessibilityState={{ disabled: busy || !!discardingId }} disabled={busy || !!discardingId}
            onPress={() => { setDraft(item); router.push(item.part && item.revision ? '/summary' : '/part-info'); }}
            style={({ pressed }) => ({ minHeight: 48, marginTop: S.sm, borderRadius: R.pill, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, opacity: busy || discardingId ? 0.5 : pressed ? 0.8 : 1 })}>
            <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>Resume draft</Text>
            <Icon name="arrowRight" size={16} color={C.text} />
          </Pressable>
        </View>); })()} /></Screen>
  );
}
