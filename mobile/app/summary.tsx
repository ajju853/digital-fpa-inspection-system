/** Screen 19 — Inspection summary with missing-items list */
import React, { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Inspection } from '../src/lib/types';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';

import { missingItems } from '../src/lib/completeness';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
export default function Summary() {
  const { draft } = useApp(); const router = useRouter();
  const [server, setServer] = useState<Inspection | null>(null);
  useEffect(() => { if (draft?.serverId) api<Inspection>(`/inspections/${draft.serverId}`).then(setServer).catch(() => {}); }, [draft?.serverId]);
  if (!draft) return <Screen><EmptyState icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const ok = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'OK').length;
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG').length;
  const missing = missingItems(draft);
  // Only items that actually block submit disable the button. Sync itself
  // resolves server creation / photo uploads (same filter as submit.tsx),
  // so a complete-but-offline draft can still reach Review & submit and
  // queue. Everything else missing => button greyed/disabled.
  const submitBlockers = missing.filter((m) =>
    !m.includes('Not created on server') && !m.includes('not uploaded yet')
    && !m.includes('(capture + upload)'));
  const submitBlocked = submitBlockers.length > 0;
  const row = (k: string, v?: string) => (
    <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: S.md, paddingVertical: 9, borderBottomWidth: 1, borderBottomColor: C.surfaceMuted }}>
      <Text style={{ color: C.muted, fontWeight: '600', fontSize: 14, flexShrink: 0 }}>{k}</Text>
      {/* Smaller value font + flex:1 so long machine names wrap cleanly
          onto their own lines instead of squeezing/ellipsising. */}
      <Text style={{ color: C.text, fontWeight: '700', fontSize: 14, lineHeight: 19, flex: 1, minWidth: 0, textAlign: 'right', fontVariant: ['tabular-nums'] }}>{v || '—'}</Text>
    </View>);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      {/* No in-page heading: the nav header already says
          "Inspection summary". Only the status chip row stays. */}
      <View style={{ flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center' }}>
        <StatusPill status={draft.queuedSubmit ? 'QUEUED' : server?.status || 'DRAFT'} />
      </View>
      {draft.queuedSubmit ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 8 }}><Icon name="clock" size={17} color={C.amberDark} /><Text style={{ color: C.amberDark, fontWeight: '800', flex: 1 }}>Queued for sync — NOT approved until server confirms.</Text></View> : null}
      <Card style={{ marginTop: 12 }}>
        {row('Machine', draft.machine?.name)}{row('Part', draft.part ? `${draft.part.part_number} · Rev ${draft.revision?.revision_code}` : undefined)}
        {row('Batch / lot', draft.batchLot)}{row('Barcodes', `${draft.barcodes.length}/3 captured`)}
        {row('Barcode photos', `${barcodePhotoStatus(draft.photoUris).filter((s) => s.uploaded).length}/3 uploaded (${barcodePhotoStatus(draft.photoUris).filter((s) => s.present).length}/3 captured)`)}
        {row('Checkpoints', `${ok} OK · ${ng} NG · ${draft.checkpoints.length - ok - ng} pending`)}
        {row('Photos', `${draft.photoUris.length} attached (${draft.photoUris.filter((p) => p.serverPhotoId).length} uploaded)`)}
        {row('Inspection no.', server?.inspection_number)}
      </Card>
      {missing.length ? (
        <Card style={{ marginTop: S.md, borderColor: '#FEDF89', backgroundColor: C.amberBg }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="alert" size={19} color={C.amberDark} /><Text style={{ color: C.amberDark, fontWeight: '900' }}>Missing before submit</Text></View>
          {missing.map((m) => <Text key={m} style={{ color: C.muted, marginTop: 6, lineHeight: 19 }}>• {m}</Text>)}
        </Card>
      ) : <Card style={{ marginTop: S.md, borderColor: '#A6F4C5', backgroundColor: C.okBg, flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="checkCircle" size={20} color={C.ok} /><Text style={{ color: C.okDark, fontWeight: '900', flex: 1 }}>Everything complete — ready to submit</Text></Card>}
      <View style={{ gap: S.sm, marginTop: S.lg }}>
        {/* Greyed + disabled while missing items block submit; enabled
            only when complete (sync-resolvable items aside). */}
        <PrimaryButton title="Review & submit" icon="send" disabled={submitBlocked} onPress={() => router.push('/submit')} />
        {submitBlocked ? <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontWeight: '700', fontSize: 13, textAlign: 'center' }}>Complete the missing items above to submit.</Text> : null}
        <GhostButton title="Back to checklist" icon="list" onPress={() => router.push('/checklist')} />
        {barcodePhotoStatus(draft.photoUris).some((s) => !s.present) ? <GhostButton title="Capture missing barcode photos" icon="barcode" onPress={() => router.push('/barcode-photos')} /> : null}
        <GhostButton title="Capture more photos" icon="camera" onPress={() => router.push('/camera')} />
      </View>
    </ScrollView></Screen>
  );
}
