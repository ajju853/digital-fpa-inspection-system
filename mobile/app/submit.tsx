/** Screen 20 — Submit confirmation: Idempotency-Key, 422 missing[], offline queue */
import React, { useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { missingItems } from '../src/lib/completeness';
import { safeErrorMessage } from '../src/lib/validate';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';

export default function Submit() {
  const { draft, queueSubmit, submitDraft } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  // Items sync itself resolves (server creation, photo uploads) are not
  // "missing" — the complete sync sequence handles them before submit.
  const missing = missingItems(draft).filter((m) =>
    !m.includes('Not created on server') && !m.includes('not uploaded yet')
    && !m.includes('(capture + upload)'));
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG');
  const confirmSubmit = () => {
    const photoSteps = barcodePhotoStatus(draft.photoUris);
    const photoMissing = photoSteps.filter((s) => !s.present);
    if (photoMissing.length) return showAlert('Barcode photos required',
      `Capture a photo of each barcode label before submitting. Missing: ${photoMissing.map((s) => s.title).join(', ')}.`,
      [{ text: 'Capture now', onPress: () => router.push('/barcode-photos') }, { text: 'Cancel', style: 'cancel' }]);
    // Captured-but-not-uploaded barcode photos no longer block: the sync
    // sequence uploads them before submitting (online now, or queued
    // offline). Only never-captured photos block above.
    if (missing.length) showAlert('Still missing', `${missing.join('\n')}\n\nServer will reject an incomplete submit (422). Submit anyway?`,
      [{ text: 'Go back & complete', style: 'cancel' }, { text: 'Submit anyway', onPress: doSubmit }]);
    else doSubmit();
  };
  const doSubmit = async () => {
    setBusy(true);
    try {
      // Same complete sequence as offline sync: create (if offline-created)
      // → checkpoints → barcodes → grade → photos → submit. Server alone
      // decides APPROVED / REJECTED / UNDER REVIEW.
      const res = await submitDraft(draft);
      const params = { number: res.inspectionNumber || '', status: res.serverStatus || '', reasons: (res.statusReasons ?? []).map((r: any) => (typeof r === 'string' ? r : r.message || r.code || '')).join('\n') };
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
    } finally { setBusy(false); }
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}>
      <IconTile name="send" size={68} iconSize={32} radius={22} />
      <Text style={{ color: C.text, fontSize: 26, fontWeight: '700', letterSpacing: -0.5, lineHeight: 32, marginTop: S.md }}>Ready to submit?</Text>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 21 }}>Server decides APPROVED / REJECTED / UNDER REVIEW. After submit, results are locked for audit.</Text>
      <Card style={{ marginTop: S.md }}>
        <Text style={{ color: C.text, fontWeight: '800', lineHeight: 21 }} numberOfLines={2} ellipsizeMode="tail">{draft.machine?.name} · {draft.part?.part_number} · Lot {draft.batchLot}</Text>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 8 }}>
          <Icon name={ng.length ? 'xCircle' : 'checkCircle'} size={18} color={ng.length ? C.ngDark : C.okDark} />
          <Text style={{ color: ng.length ? C.ngDark : C.okDark, fontWeight: '800', flex: 1, lineHeight: 20 }}>{ng.length ? `${ng.length} NG checkpoint(s) — likely rejection / review` : 'All checkpoints OK'}</Text>
        </View>
      </Card>
      {missing.length ? <Card style={{ marginTop: S.md, borderColor: '#FEDF89', backgroundColor: C.amberBg }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="alert" size={19} color={C.amberDark} /><Text style={{ color: C.amberDark, fontWeight: '700', flex: 1 }}>Still missing</Text></View>
        {missing.map((m) => <Text key={m} style={{ color: C.muted, marginTop: 6, lineHeight: 19 }}>• {m}</Text>)}
      </Card> : null}
      <View style={{ gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Submit now" icon="send" onPress={confirmSubmit} loading={busy} />
        <GhostButton title="Back to summary" icon="arrowLeft" onPress={() => router.back()} />
      </View>
    </ScrollView></Screen>
  );
}
