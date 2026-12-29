/** Screen 20 — Submit confirmation: Idempotency-Key, 422 missing[], offline queue.
 * Obsidian & Acid-Lime: lime send squircle, Lock & Submit, dark detail
 * card with real counts, lime Submit, outline back. */
import React, { useRef, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { hardMissingItems } from '../src/lib/completeness';
import { safeErrorMessage } from '../src/lib/validate';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { blockerAction } from '../src/lib/submitBlocker';
import { goBackOrHome } from '../src/lib/navigation';

export default function Submit() {
  const { draft, queueSubmit, submitDraft } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  const submittingRef = useRef(false); // synchronous double-tap guard (busy state lags a tick)
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  // Items sync itself resolves (server creation, uploading an already
  // captured photo) are not blockers — the complete sync sequence
  // handles them before submit. Everything else is a HARD gate
  // (hardMissingItems): never-captured photo_required / NG defect
  // photos included. There is no "submit anyway" bypass for hard
  // items — the server 422s them, and queueing a doomed submit would
  // only surface later as a sync conflict.
  const missing = hardMissingItems(draft);
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG');
  const okCount = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'OK').length;
  // Unmarked checkpoints are pending — never claim "All OK" while any
  // checkpoint has no verdict (0 OK · 0 NG is not all-OK).
  const pendingCount = draft.checkpoints.length - okCount - ng.length;
  const confirmSubmit = () => {
    const photoSteps = barcodePhotoStatus(draft.photoUris);
    const photoMissing = photoSteps.filter((s) => !s.present);
    if (photoMissing.length) return showAlert('Barcode photos required',
      `Capture a photo of each barcode label before submitting. Missing: ${photoMissing.map((s) => s.title).join(', ')}.`,
      [{ text: 'Capture now', onPress: () => router.push('/barcode-photos') }, { text: 'Cancel', style: 'cancel' }]);
    // Captured-but-not-uploaded barcode photos no longer block: the sync
    // sequence uploads them before submitting (online now, or queued
    // offline). Only never-captured photos block above.
    if (missing.length) return showAlert('Complete missing items',
      `${missing.join('\n')}\n\nThese must be completed before submit — the server rejects an incomplete inspection (422).`,
      [{ text: 'Go back & complete', style: 'cancel' }]);
    doSubmit();
  };
  const doSubmit = async () => {
    if (submittingRef.current) return;
    submittingRef.current = true; setBusy(true);
    try {
      // Same complete sequence as offline sync: create (if offline-created)
      // → checkpoints → barcodes → grade → photos → submit. Server alone
      // decides APPROVED / REJECTED / UNDER REVIEW.
      const res = await submitDraft(draft);
      // NG list travels in params: submitDraft already removed the
      // draft from the store, so the rejection screen cannot read it
      // back from `draft` (it rendered an empty NG list). Bounded
      // one line per NG checkpoint; rejection re-bounds on read.
      const ngParam = ng.map((c) => {
        const remark = draft.results[c.checkpoint_id]?.remark?.trim();
        return `${c.code} — ${c.label}${remark ? `: “${remark}”` : ''}`.slice(0, 240);
      }).join('\n');
      const params = { number: res.inspectionNumber || '', status: res.serverStatus || '', reasons: (res.statusReasons ?? []).map((r: any) => (typeof r === 'string' ? r : r.message || r.code || '')).join('\n'), ng: ngParam,
        // Phase 2 containment prefill: rejected lot identity travels
        // to rejection.tsx -> containment.tsx (bounded on read).
        inspectionId: res.draft?.serverId || draft.serverId || draft.clientInspectionId || '',
        machineId: draft.machine?.id || '', machineCode: draft.machine?.code || '',
        partId: draft.part?.id || '', partNumber: draft.part?.part_number || '',
        partRevisionId: draft.revision?.id || '', batchLot: draft.batchLot || '' };
      if ((res.serverStatus || '').toUpperCase() === 'REJECTED') router.replace({ pathname: '/rejection', params });
      else router.replace({ pathname: '/success', params });
    } catch (e: any) {
      if (isNetworkError(e)) {
        queueSubmit(draft);
        showAlert('Queued for sync', 'No connection. The full inspection (creation, checkpoints, barcodes, grade, photos, submission) is queued and will sync automatically. It is NOT approved until the server confirms.', [
          { text: 'View sync queue', onPress: () => router.replace('/offline-drafts') }]);
      } else if (e?.status === 409) {
        showAlert('Sync conflict', `${safeErrorMessage(e)}\n\nYour local draft is kept on this device — review it in Offline drafts.`,
          [{ text: 'View offline drafts', onPress: () => router.replace('/offline-drafts') }, { text: 'OK', style: 'cancel' }]);
      } else if (e?.status === 422) {
        const miss: string[] = e.details?.missing ?? [];
        showAlert('Inspection incomplete', miss.length ? `Missing:\n• ${miss.join('\n• ')}` : safeErrorMessage(e));
      } else showAlert('Submit failed', safeErrorMessage(e));
    } finally { submittingRef.current = false; setBusy(false); }
  };
  const photoMissing = barcodePhotoStatus(draft.photoUris).filter((s) => !s.present);
  const blockedReason = photoMissing.length
    ? `Blocked: capture ${photoMissing.map((s) => s.title.toLowerCase()).join(', ')} photo(s) first.`
    : missing.length ? `Still missing: ${missing.join(' · ')} — complete before submit.` : '';
  // Never a dead end: the footer leads with the direct fix for the
  // first blocker instead of only a disabled Submit.
  const fix = blockerAction(photoMissing.map((s) => s.title), missing);
  const detailRow = (k: string, v: string) => (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.md, paddingVertical: 8 }}>
      <Text style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{k}</Text>
      <Text style={{ color: C.text, fontSize: 14, fontFamily: FONT.heading, fontWeight: '700', flex: 1, textAlign: 'right', lineHeight: 19, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{v}</Text>
    </View>);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 32, alignItems: 'center' }}>
      <IconTile name="send" size={68} iconSize={32} radius={18} bg={C.surfaceMuted} color={C.text} />
      <Text style={{ color: C.text, fontSize: 28, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, lineHeight: 37, marginTop: S.md, textAlign: 'center' }}>Lock &amp; Submit?</Text>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 21, textAlign: 'center' }}>Backend calculates final status. Submitted records are audit-locked.</Text>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch' }}>
        {detailRow('Machine', draft.machine?.name || '—')}
        {detailRow('Part / lot', `${draft.part?.part_number || '—'} · Lot ${draft.batchLot || '—'}`)}
        {detailRow('Checkpoints', `${okCount} OK · ${ng.length} NG${pendingCount ? ` · ${pendingCount} pending` : ''}`)}
        {detailRow('Evidence', `${draft.barcodes.length} barcode(s) + ${draft.photoUris.length} photo(s)`)}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 8, borderTopWidth: 1, borderTopColor: C.border, paddingTop: 12 }}>
          <Icon name={ng.length ? 'xCircle' : pendingCount ? 'clock' : 'checkCircle'} size={18} color={ng.length ? C.ng : pendingCount ? C.amberDark : C.ok} />
          <Text style={{ color: ng.length ? C.ngDark : pendingCount ? C.amberDark : C.okDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{ng.length ? `${ng.length} NG checkpoint(s) — likely rejection / review` : pendingCount ? `${pendingCount} checkpoint(s) not marked yet` : 'All checkpoints OK'}</Text>
        </View>
      </Card>
      {missing.length ? <Card style={{ marginTop: S.md, alignSelf: 'stretch', borderColor: C.amber, backgroundColor: C.amberBg }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="alertTriangle" size={19} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>Still missing</Text></View>
        {missing.map((m) => <Text key={m} style={{ color: C.amberDark, marginTop: 6, lineHeight: 19 }}>• {m}</Text>)}
      </Card> : null}
    </ScrollView>
    {/* Sticky footer: submit action + blocked reason always visible. */}
    <StickyFooter>
      {blockedReason ? (
        <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13, lineHeight: 18, marginBottom: 8 }}>{blockedReason}</Text>
      ) : null}
      <View style={{ gap: S.sm }}>
        {blockedReason && fix ? <PrimaryButton title={fix.title} icon={fix.icon as any} onPress={() => router.push(fix.route as any)} /> : null}
        <PrimaryButton title="Submit now" icon="send" onPress={confirmSubmit} loading={busy} disabled={!!blockedReason} />
        <GhostButton title="Back to summary" icon="arrowLeft" onPress={() => goBackOrHome(router, '/summary')} />
      </View>
    </StickyFooter>
    </Screen>
  );
}
