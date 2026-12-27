/** Screen 22 — Inspection rejection with NG list + reasons.
 * Obsidian & Acid-Lime: red X squircle, red title, dark red-border
 * "why" card with the real server reasons + NG checkpoints, outline CTA. */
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
  const rejected = (status || '').toUpperCase() === 'REJECTED';
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.lg, paddingBottom: S.xl, alignItems: 'center' }}>
      <View accessible accessibilityLabel={rejected ? 'Rejected' : 'Submitted'}
        style={{ width: 104, height: 104, borderRadius: 32, backgroundColor: C.ng, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="x" size={52} color="#FFFFFF" />
      </View>
      <Text style={{ color: C.ng, fontSize: 28, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.5, lineHeight: 34, marginTop: S.lg, textAlign: 'center' }}>{rejected ? 'Inspection Rejected' : 'Inspection submitted'}</Text>
      <View style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
        <StatusPill status={status || 'UNKNOWN'} />
        {number ? <Text style={{ color: C.muted, fontFamily: 'Inter_700Bold', fontWeight: '700', fontVariant: ['tabular-nums'] }}>{number}</Text> : null}
      </View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', borderColor: C.ng, borderWidth: 1 }}>
        <Text style={{ color: C.ng, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 13, letterSpacing: 0.4 }}>Why this status</Text>
        <Text style={{ color: C.muted, fontSize: 12, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: 1, marginTop: S.md }}>REFERENCE NUMBER</Text>
        <Text style={{ color: C.text, fontSize: 20, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', marginTop: 4, lineHeight: 25, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{number || '—'}</Text>
        {reasons ? reasons.split('\n').filter(Boolean).map((r, i) => (
          <Text key={i} style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>• {r}</Text>)) : null}
        {ngList.length ? <>
          <Text style={{ color: C.ng, fontFamily: 'Inter_700Bold', fontWeight: '700', lineHeight: 21, marginTop: S.md }}>NG checkpoints ({ngList.length})</Text>
          {ngList.map((c) => (
            <View key={c.checkpoint_id} style={{ flexDirection: 'row', gap: 8, marginTop: 8, alignItems: 'flex-start' }}>
              <Icon name="xCircle" size={17} color={C.ng} />
              <Text style={{ color: C.muted, flex: 1, lineHeight: 20 }}>{c.code} — {c.label}{draft?.results[c.checkpoint_id]?.remark ? `\n“${draft.results[c.checkpoint_id]?.remark}”` : ''}</Text>
            </View>))}
        </> : null}
        {!reasons && !ngList.length ? (
          <Text style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>No server reasons were returned with this result — open the inspection in History for the full audit record.</Text>
        ) : null}
      </Card>
      <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.md, lineHeight: 20 }}>Quality Engineering will review. You cannot approve your own rejected inspection.</Text>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Start next inspection" icon="qr" onPress={() => { setDraft(null); router.replace('/(tabs)/scan'); }} />
        <GhostButton title="View history" icon="history" onPress={() => { setDraft(null); router.replace('/(tabs)/history'); }} />
      </View>
    </ScrollView></Screen>
  );
}
