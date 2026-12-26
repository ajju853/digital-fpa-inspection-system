/** Screen 14 — Inspection checklist: progress + big OK/NG, disabled placeholders hidden */
import React, { useState } from 'react';
import { Alert, FlatList, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { CheckpointResult } from '../src/lib/types';
import { OkNg } from '../src/components/okng';
import { Card, EmptyState, GhostButton, PrimaryButton, ProgressBar, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function Checklist() {
  const { draft, setDraft } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState glyph="📋" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const cps = draft.checkpoints;
  const done = cps.filter((c) => draft.results[c.checkpoint_id]?.result_value).length;
  const ngCount = cps.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG').length;
  const setResult = (id: string, v: 'OK' | 'NG') => {
    const prev: CheckpointResult = draft.results[id] ?? { checkpoint_id: id, result_value: null };
    setDraft({ ...draft, results: { ...draft.results, [id]: { ...prev, result_value: v } }, updatedAt: Date.now() });
  };
  const saveAndContinue = async () => {
    const missing = cps.filter((c) => c.is_required && !draft.results[c.checkpoint_id]?.result_value);
    if (missing.length) return Alert.alert('Checkpoints pending', `${missing.length} required checkpoint(s) not marked yet.`);
    if (!draft.serverId) return Alert.alert('Not created on server', 'Create the inspection online first (Part information step).');
    setBusy(true);
    try {
      const results = cps.map((c) => draft.results[c.checkpoint_id]).filter(Boolean);
      const d = await api<any>(`/inspections/${draft.serverId}/checkpoints`, { method: 'PUT', body: { results, expected_version: draft.version } });
      setDraft({ ...draft, version: d.version ?? draft.version, updatedAt: Date.now() });
      router.push('/grades');
    } catch (e: any) {
      if (isNetworkError(e)) { Alert.alert('Offline — saved locally', 'Results saved in draft; not approved until server confirms.'); router.push('/grades'); }
      else Alert.alert('Save failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <View style={{ padding: S.md, paddingBottom: 0 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={{ color: C.text, fontSize: 20, fontWeight: '900' }}>Checkpoints</Text>
          <Text style={{ color: C.cyan, fontWeight: '900', fontSize: 17, fontVariant: ['tabular-nums'] }}>{done}/{cps.length}</Text>
        </View>
        <View style={{ marginVertical: 8 }}><ProgressBar done={done} total={cps.length} /></View>
        <Text style={{ color: ngCount ? C.ng : C.muted, fontWeight: '700', marginBottom: S.sm }}>{ngCount ? `✕ ${ngCount} NG marked — add remarks/photos in checkpoint detail` : 'Tap OK or NG for each checkpoint. Tap a row for remarks & photo.'}</Text>
      </View>
      <FlatList data={cps} keyExtractor={(c) => c.checkpoint_id} contentContainerStyle={{ padding: S.md, paddingTop: 0 }}
        ListEmptyComponent={<EmptyState glyph="🧾" title="No enabled checkpoints" hint="Checkpoints are configured by Quality Engineering. Disabled placeholders are hidden." />}
        renderItem={({ item, index }) => (
          <Card style={{ marginBottom: S.sm }}>
            <Text style={{ color: C.faint, fontWeight: '800', fontSize: 12, letterSpacing: 1 }}>{item.code} · {index + 1}/{cps.length}{item.is_required ? ' · REQUIRED' : ''}</Text>
            <Text style={{ color: C.text, fontSize: 16, fontWeight: '700', marginVertical: 6 }}>{item.label}</Text>
            <OkNg compact value={draft.results[item.checkpoint_id]?.result_value ?? null} onChange={(v) => setResult(item.checkpoint_id, v)} />
            <View style={{ marginTop: S.sm }}><GhostButton title="Detail · remark · photo ›" onPress={() => router.push({ pathname: '/checkpoint/[id]', params: { id: item.checkpoint_id } })} /></View>
          </Card>)} />
      <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.ink2 }}>
        <PrimaryButton title={`Save & continue (${done}/${cps.length})`} onPress={saveAndContinue} loading={busy} disabled={!cps.length} />
      </View>
    </Screen>
  );
}
