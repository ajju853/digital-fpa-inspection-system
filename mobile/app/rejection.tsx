/** Screen 22 — Inspection rejection with NG list + reasons */
import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { C, S } from '../src/theme';

export default function Rejection() {
  const { number, status, reasons } = useLocalSearchParams<{ number?: string; status?: string; reasons?: string }>();
  const router = useRouter(); const { draft, setDraft } = useApp();
  const ngList = (draft?.checkpoints ?? []).filter((c) => draft?.results[c.checkpoint_id]?.result_value === 'NG');
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.lg, alignItems: 'center' }}>
      <View style={{ width: 118, height: 118, borderRadius: 59, backgroundColor: C.ng + '26', borderWidth: 3, borderColor: C.ng, alignItems: 'center', justifyContent: 'center' }}>
        <Text style={{ fontSize: 52, color: C.ng, fontWeight: '900' }}>✕</Text>
      </View>
      <Text style={{ color: C.text, fontSize: 28, fontWeight: '900', marginTop: S.lg }}>Inspection rejected</Text>
      <View style={{ marginTop: S.sm }}><StatusPill status={status || 'REJECTED'} /></View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', alignItems: 'center' }}>
        <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1 }}>REFERENCE NUMBER</Text>
        <Text style={{ color: C.text, fontSize: 20, fontWeight: '900', marginTop: 4 }}>{number || '—'}</Text>
        {reasons ? <Text style={{ color: C.muted, marginTop: 8, textAlign: 'center', lineHeight: 20 }}>{reasons}</Text> : null}
      </Card>
      {ngList.length ? <Card style={{ marginTop: S.md, alignSelf: 'stretch', borderColor: C.ng + '55' }}>
        <Text style={{ color: C.ng, fontWeight: '900' }}>NG checkpoints ({ngList.length})</Text>
        {ngList.map((c) => <Text key={c.checkpoint_id} style={{ color: C.muted, marginTop: 6 }}>✕ {c.code} — {c.label}{draft?.results[c.checkpoint_id]?.remark ? `\n   “${draft.results[c.checkpoint_id]?.remark}”` : ''}</Text>)}
      </Card> : null}
      <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.md, lineHeight: 20 }}>Quality Engineering will review. You cannot approve your own rejected inspection.</Text>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Start next inspection" onPress={() => { setDraft(null); router.replace('/scan-qr'); }} />
        <GhostButton title="View history" onPress={() => { setDraft(null); router.replace('/(tabs)/history'); }} />
      </View>
    </ScrollView></Screen>
  );
}
