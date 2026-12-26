/** Screen 19 — Inspection summary with missing-items list */
import React, { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Inspection } from '../src/lib/types';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { C, S } from '../src/theme';

import { missingItems } from '../src/lib/completeness';
export default function Summary() {
  const { draft } = useApp(); const router = useRouter();
  const [server, setServer] = useState<Inspection | null>(null);
  useEffect(() => { if (draft?.serverId) api<Inspection>(`/inspections/${draft.serverId}`).then(setServer).catch(() => {}); }, [draft?.serverId]);
  if (!draft) return <Screen><EmptyState glyph="📋" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const ok = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'OK').length;
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG').length;
  const missing = missingItems(draft);
  const row = (k: string, v?: string) => (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 7 }}>
      <Text style={{ color: C.muted }}>{k}</Text><Text style={{ color: C.text, fontWeight: '700', flexShrink: 1, textAlign: 'right' }}>{v || '—'}</Text>
    </View>);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900' }}>Summary</Text>
        <StatusPill status={draft.queuedSubmit ? 'QUEUED' : server?.status || 'DRAFT'} />
      </View>
      {draft.queuedSubmit ? <Text style={{ color: C.orange, fontWeight: '800', marginTop: 6 }}>⏳ Queued for sync — NOT approved until server confirms.</Text> : null}
      <Card style={{ marginTop: S.md }}>
        {row('Machine', draft.machine?.name)}{row('Part', draft.part ? `${draft.part.part_number} · Rev ${draft.revision?.revision_code}` : undefined)}
        {row('Batch / lot', draft.batchLot)}{row('Barcodes', `${draft.barcodes.length}/3 captured`)}
        {row('Checkpoints', `${ok} OK · ${ng} NG · ${draft.checkpoints.length - ok - ng} pending`)}
        {row('Photos', `${draft.photoUris.length} attached (${draft.photoUris.filter((p) => p.serverPhotoId).length} uploaded)`)}
        {row('Inspection no.', server?.inspection_number)}
      </Card>
      {missing.length ? (
        <Card style={{ marginTop: S.md, borderColor: C.amber + '66' }}>
          <Text style={{ color: C.amber, fontWeight: '900' }}>⚠ Missing before submit</Text>
          {missing.map((m) => <Text key={m} style={{ color: C.muted, marginTop: 5 }}>• {m}</Text>)}
        </Card>
      ) : <Card style={{ marginTop: S.md, borderColor: C.ok + '66' }}><Text style={{ color: C.ok, fontWeight: '900' }}>✓ Everything complete — ready to submit</Text></Card>}
      <View style={{ gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Review & submit" onPress={() => router.push('/submit')} />
        <GhostButton title="Back to checklist" onPress={() => router.push('/checklist')} />
        <GhostButton title="Capture more photos" onPress={() => router.push('/camera')} />
      </View>
    </ScrollView></Screen>
  );
}
