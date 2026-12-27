/** Screen 19 — Inspection summary with missing-items list.
 * Obsidian & Acid-Lime: lime stats hero (real counts), white checklist
 * card with Done/Check pills derived from the draft, lime CTA. */
import React, { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Inspection } from '../src/lib/types';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, R, S } from '../src/theme';
import { missingItems } from '../src/lib/completeness';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';

// Text on the explicit white checklist card / lime hero (theme-independent AA).
const ON_LIGHT = '#14161A';
const ON_LIGHT_MUTED = '#4A4F4A';

export default function Summary() {
  const { draft } = useApp(); const router = useRouter();
  const [server, setServer] = useState<Inspection | null>(null);
  useEffect(() => { if (draft?.serverId) api<Inspection>(`/inspections/${draft.serverId}`).then(setServer).catch(() => {}); }, [draft?.serverId]);
  if (!draft) return <Screen><EmptyState icon="inspections" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const ok = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'OK').length;
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG').length;
  const pending = draft.checkpoints.length - ok - ng;
  const missing = missingItems(draft);
  // Only items that actually block submit disable the button. Sync itself
  // resolves server creation / photo uploads (same filter as submit.tsx),
  // so a complete-but-offline draft can still reach Review & submit and
  // queue. Everything else missing => button greyed/disabled.
  const submitBlockers = missing.filter((m) =>
    !m.includes('Not created on server') && !m.includes('not uploaded yet')
    && !m.includes('(capture + upload)'));
  const submitBlocked = submitBlockers.length > 0;
  const bcPhotos = barcodePhotoStatus(draft.photoUris);
  const checklist: { label: string; value: string; done: boolean }[] = [
    { label: 'Machine', value: draft.machine?.name || '—', done: !!draft.machine },
    { label: 'Part', value: draft.part ? `${draft.part.part_number} · Rev ${draft.revision?.revision_code}` : '—', done: !!draft.part },
    { label: 'Batch / lot', value: draft.batchLot || '—', done: !!draft.batchLot },
    { label: 'Barcodes', value: `${draft.barcodes.length}/3 captured`, done: draft.barcodes.length >= 3 },
    { label: 'Barcode photos', value: `${bcPhotos.filter((s) => s.uploaded).length}/3 uploaded (${bcPhotos.filter((s) => s.present).length}/3 captured)`, done: bcPhotos.every((s) => s.present) },
    { label: 'Checkpoints', value: `${ok} OK · ${ng} NG · ${pending} pending`, done: pending === 0 },
    { label: 'Surface grade', value: draft.gradeId ? 'Selected' : 'Not selected', done: !!draft.gradeId },
    { label: 'Photos', value: `${draft.photoUris.length} attached (${draft.photoUris.filter((p) => p.serverPhotoId).length} uploaded)`, done: draft.photoUris.length > 0 },
    { label: 'Inspection no.', value: server?.inspection_number || '—', done: !!server?.inspection_number },
  ];
  const stat = (label: string, value: number) => (
    <View accessible accessibilityLabel={`${label}: ${value}`} style={{ flex: 1 }}>
      <Text style={{ color: ON_LIGHT, fontSize: 30, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>{value}</Text>
      <Text style={{ color: ON_LIGHT, fontSize: 12, fontFamily: 'Inter_700Bold', fontWeight: '700', opacity: 0.75 }}>{label}</Text>
    </View>);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      {/* Lime stats hero — real checkpoint counts from the draft. */}
      <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.sm }}>
          <View style={{ flex: 1 }}>
            <Text style={{ color: ON_LIGHT, fontSize: 11, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: 1.2, opacity: 0.7 }}>READY CHECK</Text>
            <Text style={{ color: ON_LIGHT, fontSize: 22, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.4, lineHeight: 27, marginTop: 4 }} numberOfLines={3} ellipsizeMode="tail">
              {draft.machine?.name || 'Machine'}
            </Text>
          </View>
          <StatusPill status={draft.queuedSubmit ? 'QUEUED' : server?.status || 'DRAFT'} />
        </View>
        <View style={{ flexDirection: 'row', gap: S.md, marginTop: S.md }}>
          {stat('OK passed', ok)}{stat('NG found', ng)}{stat('Pending', pending)}
        </View>
      </View>
      {draft.queuedSubmit ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 12, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, padding: S.md }}><Icon name="clock" size={17} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flex: 1, lineHeight: 20 }}>Queued for sync — NOT approved until server confirms.</Text></View> : null}
      {/* White checklist card — Done/Check pills from real draft state. */}
      <View style={{ marginTop: S.md, backgroundColor: '#FFFFFF', borderRadius: 28, padding: S.lg }}>
        {checklist.map((item, i) => (
          <View key={item.label} accessible accessibilityLabel={`${item.label}: ${item.value}, ${item.done ? 'done' : 'needs check'}`}
            style={{ flexDirection: 'row', alignItems: 'flex-start', gap: S.md, paddingVertical: 10, borderBottomWidth: i === checklist.length - 1 ? 0 : 1, borderBottomColor: '#EEF1F6' }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: ON_LIGHT_MUTED, fontFamily: 'Inter_600SemiBold', fontWeight: '600', fontSize: 13 }}>{item.label}</Text>
              {/* Smaller value font + flex:1 so long machine names wrap cleanly
                  onto their own lines instead of squeezing/ellipsising. */}
              <Text style={{ color: ON_LIGHT, fontFamily: 'Inter_700Bold', fontWeight: '700', fontSize: 14, lineHeight: 19, flex: 1, fontVariant: ['tabular-nums'] }}>{item.value}</Text>
            </View>
            <View style={{ backgroundColor: item.done ? C.okBg : C.amberBg, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 5, marginTop: 2 }}>
              <Text style={{ color: item.done ? C.okDark : C.amberDark, fontSize: 12, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>{item.done ? 'Done' : 'Check'}</Text>
            </View>
          </View>))}
      </View>
      {missing.length ? (
        <Card style={{ marginTop: S.md, borderColor: C.amber, backgroundColor: C.amberBg }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="alertTriangle" size={19} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: 'Inter_700Bold', fontWeight: '700' }}>Missing before submit</Text></View>
          {missing.map((m) => <Text key={m} style={{ color: C.amberDark, marginTop: 6, lineHeight: 19 }}>• {m}</Text>)}
        </Card>
      ) : <Card style={{ marginTop: S.md, borderColor: C.ok, backgroundColor: C.okBg, flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="checkCircle" size={20} color={C.okDark} /><Text style={{ color: C.okDark, fontFamily: 'Inter_700Bold', fontWeight: '700', flex: 1 }}>Everything complete — ready to submit</Text></Card>}
      <View style={{ gap: S.sm, marginTop: S.lg }}>
        {/* Greyed + disabled while missing items block submit; enabled
            only when complete (sync-resolvable items aside). */}
        <PrimaryButton title="Review & submit" icon="send" disabled={submitBlocked} onPress={() => router.push('/submit')} />
        {submitBlocked ? <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: 'Inter_700Bold', fontWeight: '700', fontSize: 13, textAlign: 'center' }}>Complete the missing items above to submit.</Text> : null}
        <GhostButton title="Back to checklist" icon="template" onPress={() => router.push('/checklist')} />
        {!draft.gradeId ? <GhostButton title="Select surface grade" icon="grade" onPress={() => router.push('/grades')} /> : null}
        {bcPhotos.some((s) => !s.present) ? <GhostButton title="Capture missing barcode photos" icon="barcode" onPress={() => router.push('/barcode-photos')} /> : null}
        <GhostButton title="Capture more photos" icon="camera" onPress={() => router.push('/camera')} />
      </View>
    </ScrollView></Screen>
  );
}
