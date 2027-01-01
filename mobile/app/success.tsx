/** Screen 21 — Inspection success (APPROVED / UNDER_REVIEW from server only).
 * Obsidian & Acid-Lime: lime check squircle, real server status pill,
 * dark note card, lime CTA. Unknown status is never shown as approved. */
import React, { useEffect, useRef } from 'react';
import { Animated, ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Card, GhostButton, PrimaryButton, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { StatusBar } from 'expo-status-bar';
import { C, FONT, S } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';
import { safeParamText, validResultStatus } from '../src/lib/deeplink';

export default function Success() {
  // Draft is NOT cleared here: submitDraft already removed the submitted
  // draft; clearing again would delete a DIFFERENT active draft (e.g.
  // deep-linked result screen, or a new draft started meanwhile).
  const params = useLocalSearchParams<{ number?: string; status?: string; reasons?: string }>();
  // SEC-FPA-030: a deep link must not fake an approval — status is
  // allowlisted (unknown is never APPROVED) and text is bounded.
  const number = safeParamText(params.number, 64);
  const status = validResultStatus(params.status);
  const reasons = safeParamText(params.reasons, 500);
  const router = useRouter(); const { t } = useApp(); const { isDaylight } = useTheme(); const insets = useSafeAreaInsets();
  const scale = useRef(new Animated.Value(0.4)).current;
  useEffect(() => { Animated.spring(scale, { toValue: 1, friction: 5, useNativeDriver: true }).start(); }, [scale]);
  const st = (status || '').toUpperCase();
  const underReview = st === 'UNDER_REVIEW';
  const approved = st === 'APPROVED'; // unknown/missing status is NEVER shown as approved
  return (
    <><StatusBar style={isDaylight ? 'dark' : 'light'} /><View style={{ flex: 1, backgroundColor: C.bg }}>
      <ScrollView contentContainerStyle={{ flexGrow: 1, padding: S.lg, paddingTop: insets.top + S.xl, paddingBottom: insets.bottom + S.xl, justifyContent: 'center', alignItems: 'center' }}>
      <Animated.View accessible accessibilityLabel={approved ? t('status.APPROVED') : underReview ? t('status.UNDER_REVIEW') : t('status.SUBMITTED')}
        style={{ width: 104, height: 104, borderRadius: 32, backgroundColor: approved ? C.primary : C.amber, alignItems: 'center', justifyContent: 'center', transform: [{ scale }] }}>
        <Icon name={approved ? 'check' : 'clock'} size={52} color={approved ? C.onPrimary : '#121412'} />
      </Animated.View>
      <Text style={{ color: C.text, fontSize: 28, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, lineHeight: 37, marginTop: S.lg, textAlign: 'center' }}>{approved ? t('success.approvedTitle') : underReview ? t('success.submittedTitleReview') : t('success.submittedTitle')}</Text>
      <View style={{ marginTop: S.sm, flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
        <StatusPill status={status || 'UNKNOWN'} />
        {number ? <Text style={{ color: C.muted, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{number}</Text> : null}
      </View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch' }}>
        <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1 }}>{t('success.referenceNumber')}</Text>
        <Text style={{ color: C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', marginTop: 4, lineHeight: 25, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{number || '—'}</Text>
        <Text style={{ color: C.muted, marginTop: 8, lineHeight: 20 }}>
          {reasons || (approved
            ? t('success.approvedNote')
            : underReview
              ? t('success.underReviewNote')
              : t('success.submittedNote'))}
        </Text>
      </Card>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title={t('success.startNext')} icon="qr" onPress={() => router.replace('/(tabs)/scan')} />
        <GhostButton title={t('checklist.goHome')} icon="home" onPress={() => router.replace('/(tabs)')} />
      </View>
      </ScrollView>
    </View></>
  );
}
