/** Screen 22 — Inspection rejection with NG list + reasons.
 * Obsidian & Acid-Lime: red X squircle, red title, dark red-border
 * "why" card with the real server reasons + NG checkpoints, outline CTA. */
import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { canCreateHold } from '../src/lib/roles';
import { safeParamLines, safeParamText, validResultStatus } from '../src/lib/deeplink';
import { Card, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { checkpointLabel } from '../src/i18n';

export default function Rejection() {
  // Draft is NOT cleared here: submitDraft already removed the submitted
  // draft; clearing again would delete a DIFFERENT active draft (e.g.
  // deep-linked result screen, or a new draft started meanwhile).
  const params = useLocalSearchParams<{ number?: string; status?: string; reasons?: string; ng?: string;
    inspectionId?: string; machineId?: string; machineCode?: string;
    partId?: string; partNumber?: string; partRevisionId?: string;
    batchLot?: string }>();
  // SEC-FPA-030: a deep link must not fake an approval — status is
  // allowlisted (unknown is never APPROVED) and text is bounded.
  const number = safeParamText(params.number, 64);
  const status = validResultStatus(params.status);
  const reasonLines = safeParamLines(params.reasons);
  const router = useRouter(); const { draft, user, t, lang, checkpointTranslations } = useApp(); const insets = useSafeAreaInsets();
  const holdPrefill = {
    inspectionId: safeParamText(params.inspectionId, 64),
    machineId: safeParamText(params.machineId, 64),
    machineCode: safeParamText(params.machineCode, 64),
    partId: safeParamText(params.partId, 64),
    partNumber: safeParamText(params.partNumber, 64),
    partRevisionId: safeParamText(params.partRevisionId, 64),
    batchLot: safeParamText(params.batchLot, 128),
    inspectionNumber: number,
  };
  // The submitted draft is removed from the store before navigation,
  // so the NG list arrives via params; a still-resident draft (deep
  // link / review path) is only a fallback. Works fully offline —
  // no fetch is needed to explain the rejection.
  const draftNg = (draft?.checkpoints ?? [])
    .filter((c) => draft?.results[c.checkpoint_id]?.result_value === 'NG')
    .map((c) => `${c.code} — ${checkpointLabel(lang, c, checkpointTranslations)}${draft?.results[c.checkpoint_id]?.remark ? `: “${draft.results[c.checkpoint_id]?.remark}”` : ''}`);
  const ngLines = safeParamLines(params.ng, 20).length
    ? safeParamLines(params.ng, 20) : draftNg;
  const rejected = (status || '').toUpperCase() === 'REJECTED';
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.lg, paddingTop: insets.top + S.lg, paddingBottom: insets.bottom + S.xl, alignItems: 'center' }}>
      <View accessible accessibilityLabel={rejected ? t('status.REJECTED') : t('status.SUBMITTED')}
        style={{ width: 104, height: 104, borderRadius: 32, backgroundColor: C.ng, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="x" size={52} color={C.onNg} />
      </View>
      <Text style={{ color: C.ngDark, fontSize: 28, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, lineHeight: 37, marginTop: S.lg, textAlign: 'center' }}>{rejected ? t('rejection.title') : t('rejection.submittedTitle')}</Text>
      <View style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
        <StatusPill status={status || 'UNKNOWN'} />
        {number ? <Text style={{ color: C.muted, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{number}</Text> : null}
      </View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', borderColor: C.ng, borderWidth: 1 }}>
        <Text style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, letterSpacing: 0.4 }}>{t('rejection.whyStatus')}</Text>
        <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1, marginTop: S.md }}>{t('success.referenceNumber')}</Text>
        <Text style={{ color: C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', marginTop: 4, lineHeight: 25, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{number || '—'}</Text>
        {reasonLines.map((r, i) => (
          <Text key={i} style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>• {r}</Text>))}
        {ngLines.length ? <>
          <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 21, marginTop: S.md }}>{t('rejection.ngCheckpoints', { count: ngLines.length })}</Text>
          {ngLines.map((line, i) => (
            <View key={i} style={{ flexDirection: 'row', gap: 8, marginTop: 8, alignItems: 'flex-start' }}>
              <Icon name="xCircle" size={17} color={C.ng} />
              <Text style={{ color: C.muted, flex: 1, lineHeight: 20 }}>{line}</Text>
            </View>))}
        </> : null}
        {!reasonLines.length && !ngLines.length ? (
          <Text style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>{t('rejection.noReasons')}</Text>
        ) : null}
      </Card>
      <Text style={{ color: C.muted, textAlign: 'center', marginTop: S.md, lineHeight: 20 }}>{t('rejection.qeReviewNote')}</Text>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        {rejected && canCreateHold(user) && (
          <PrimaryButton title={t('rejection.createHold')} icon="lock" danger
            onPress={() => router.push({ pathname: '/containment', params: holdPrefill })} />
        )}
        <PrimaryButton title={t('success.startNext')} icon="qr" onPress={() => router.replace('/(tabs)/scan')} />
        <GhostButton title={t('rejection.viewHistory')} icon="history" onPress={() => router.replace('/(tabs)/history')} />
      </View>
    </ScrollView></Screen>
  );
}
