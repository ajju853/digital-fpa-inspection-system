/** Screen 22 — Inspection rejection with NG list + reasons */
import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { safeParamText, validResultStatus } from '../src/lib/deeplink';
import { Card, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';

export default function Rejection() {
  const params = useLocalSearchParams<{ number?: string; status?: string; reasons?: string }>();
  // SEC-FPA-030: a deep link must not fake an approval — status is
  // allowlisted (unknown is never APPROVED) and text is bounded.
  const number = safeParamText(params.number, 64);
  const status = validResultStatus(params.status);
  const reasons = safeParamText(params.reasons, 500);
  const router = useRouter(); const { draft, setDraft } = useApp();
  const ngList = (draft?.checkpoints ?? []).filter((c) => draft?.results[c.checkpoint_id]?.result_value === 'NG');
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.lg, paddingBottom: S.xl, alignItems: 'center' }}>
      <View style={{ width: 118, height: 118, borderRadius: 59, backgroundColor: C.ngBg, borderWidth: 2, borderColor: C.ng, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="x" size={52} color={C.ngDark} strokeWidth={2.2} />
      </View>
      <Text style={{ color: C.text, fontSize: 28, fontWeight: '700', letterSpacing: -0.5, lineHeight: 34, marginTop: S.lg, textAlign: 'center' }}>{(status || '').toUpperCase() === 'REJECTED' ? 'Inspection rejected' : 'Inspection submitted'}</Text>
      <View style={{ marginTop: S.sm }}><StatusPill status={status || 'UNKNOWN'} /></View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', alignItems: 'center' }}>
        <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1 }}>REFERENCE NUMBER</Text>
        <Text style={{ color: C.text, fontSize: 20, fontWeight: '700', marginTop: 4, lineHeight: 25, textAlign: 'center', fontVariant: ['tabular-nums'] }} numberOfLines={2}>{number || '—'}</Text>
        {reasons ? <Text style={{ color: C.muted, marginTop: 8, textAlign: 'center', lineHeight: 20 }}>{reasons}</Text> : null}
      </Card>
      {ngList.length ? <Card style={{ marginTop: S.md, alignSelf: 'stretch', borderColor: '#FECDCA' }}>
        <Text style={{ color: C.ngDark, fontWeight: '700', lineHeight: 21 }}>NG checkpoints ({ngList.length})</Text>
        {ngList.map((c) => (
          <View key={c.checkpoint_id} style={{ flexDirection: 'row', gap: 8, marginTop: 8, alignItems: 'flex-start' }}>
            <Icon name="xCircle" size={17} color={C.ngDark} />
            <Text style={{ color: C.muted, flex: 1, lineHeight: 20 }}>{c.code} — {c.label}{draft?.results[c.checkpoint_id]?.remark ? `\n“${draft.results[c.checkpoint_id]?.remark}”` : ''}</Text>
          </View>))}
      </Card> : null}
      <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.md, lineHeight: 20 }}>Quality Engineering will review. You cannot approve your own rejected inspection.</Text>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Start next inspection" icon="qr" onPress={() => { setDraft(null); router.replace('/scan-qr'); }} />
        <GhostButton title="View history" icon="history" onPress={() => { setDraft(null); router.replace('/(tabs)/history'); }} />
      </View>
    </ScrollView></Screen>
  );
}
