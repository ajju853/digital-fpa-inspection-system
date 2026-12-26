/** Screen 20 — Submit confirmation: Idempotency-Key, 422 missing[], offline queue */
import React, { useState } from 'react';
import { Alert, ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { missingItems } from '../src/lib/completeness';
import { safeErrorMessage } from '../src/lib/validate';

export default function Submit() {
  const { draft, setDraft, queueSubmit } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState glyph="📋" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const missing = missingItems(draft).filter((m) => !m.includes('Not created on server'));
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG');
  const doSubmit = async () => {
    if (!draft.serverId) return Alert.alert('Offline draft', 'This inspection is not on the server yet. Connect and complete Part information first — offline drafts are never shown as approved.');
    setBusy(true);
    try {
      // Push latest checkpoints/barcodes/grade first so server state is complete.
      const results = draft.checkpoints.map((c) => draft.results[c.checkpoint_id]).filter(Boolean);
      let version = draft.version;
      if (results.length) { const d = await api<any>(`/inspections/${draft.serverId}/checkpoints`, { method: 'PUT', body: { results, expected_version: version } }); version = d.version ?? version; }
      if (draft.barcodes.length) { const d = await api<any>(`/inspections/${draft.serverId}/barcodes`, { method: 'PUT', body: { barcodes: draft.barcodes, expected_version: version } }); version = d.version ?? version; }
      if (draft.gradeId) { const d = await api<any>(`/inspections/${draft.serverId}`, { method: 'PATCH', body: { surface_grade_id: draft.gradeId, expected_version: version } }); version = d.version ?? version; }
      const res = await api<any>(`/inspections/${draft.serverId}/submit`, { method: 'POST', idempotencyKey: draft.idempotencyKey, body: { expected_version: version } });
      setDraft({ ...draft, version: res.version ?? version, queuedSubmit: false });
      const params = { number: res.inspection_number || '', status: res.status || '', reasons: (res.status_reasons ?? []).join('\n') };
      if ((res.status || '').toUpperCase() === 'REJECTED') router.replace({ pathname: '/rejection', params });
      else router.replace({ pathname: '/success', params });
    } catch (e: any) {
      if (isNetworkError(e)) {
        queueSubmit(draft);
        Alert.alert('Queued for sync', 'No connection. Submission is queued with its idempotency key and will sync automatically. It is NOT approved until the server confirms.', [
          { text: 'View sync queue', onPress: () => router.replace('/offline-drafts') }]);
      } else if (e?.status === 422) {
        const miss: string[] = e.details?.missing ?? [];
        Alert.alert('Inspection incomplete', miss.length ? `Missing:\n• ${miss.join('\n• ')}` : safeErrorMessage(e));
      } else Alert.alert('Submit failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md }}>
      <Text style={{ fontSize: 44 }}>🚀</Text>
      <Text style={{ color: C.text, fontSize: 24, fontWeight: '900', marginTop: 6 }}>Submit inspection?</Text>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 21 }}>Server decides APPROVED / REJECTED / UNDER REVIEW. After submit, results are locked for audit.</Text>
      <Card style={{ marginTop: S.md }}>
        <Text style={{ color: C.text, fontWeight: '800' }}>{draft.machine?.name} · {draft.part?.part_number} · Lot {draft.batchLot}</Text>
        <Text style={{ color: ng.length ? C.ng : C.ok, fontWeight: '800', marginTop: 6 }}>{ng.length ? `✕ ${ng.length} NG checkpoint(s) — likely rejection / review` : '✓ All checkpoints OK'}</Text>
      </Card>
      {missing.length ? <Card style={{ marginTop: S.md, borderColor: C.amber + '66' }}>
        <Text style={{ color: C.amber, fontWeight: '900' }}>⚠ Still missing</Text>
        {missing.map((m) => <Text key={m} style={{ color: C.muted, marginTop: 4 }}>• {m}</Text>)}
      </Card> : null}
      <View style={{ gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Submit now" onPress={doSubmit} loading={busy} />
        <GhostButton title="Back to summary" onPress={() => router.back()} />
      </View>
    </ScrollView></Screen>
  );
}
