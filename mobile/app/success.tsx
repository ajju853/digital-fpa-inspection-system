/** Screen 21 — Inspection success (APPROVED / UNDER_REVIEW from server only) */
import React, { useEffect, useRef } from 'react';
import { Animated, ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Card, GhostButton, PrimaryButton, StatusPill } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { LinearGradient } from 'expo-linear-gradient';
import { StatusBar } from 'expo-status-bar';
import { C, GRAD_HERO, S } from '../src/theme';
import { useApp } from '../src/lib/store';
import { safeParamText, validResultStatus } from '../src/lib/deeplink';

export default function Success() {
  const params = useLocalSearchParams<{ number?: string; status?: string; reasons?: string }>();
  // SEC-FPA-030: a deep link must not fake an approval — status is
  // allowlisted (unknown is never APPROVED) and text is bounded.
  const number = safeParamText(params.number, 64);
  const status = validResultStatus(params.status);
  const reasons = safeParamText(params.reasons, 500);
  const router = useRouter(); const { setDraft } = useApp();
  const scale = useRef(new Animated.Value(0.4)).current;
  useEffect(() => { Animated.spring(scale, { toValue: 1, friction: 5, useNativeDriver: true }).start(); }, [scale]);
  const st = (status || '').toUpperCase();
  const underReview = st === 'UNDER_REVIEW';
  const approved = st === 'APPROVED'; // unknown/missing status is NEVER shown as approved
  return (
    <><StatusBar style="light" /><LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ flexGrow: 1, padding: S.lg, paddingVertical: S.xl, justifyContent: 'center', alignItems: 'center' }}>
      <Animated.View style={{ width: 118, height: 118, borderRadius: 59, backgroundColor: approved ? 'rgba(0,168,143,0.18)' : 'rgba(220,138,3,0.18)', borderWidth: 2, borderColor: approved ? '#2DD4BF' : '#FDBA74', alignItems: 'center', justifyContent: 'center', transform: [{ scale }] }}>
        <Icon name={approved ? 'check' : 'clock'} size={54} color={approved ? '#2DD4BF' : '#FDBA74'} strokeWidth={2.2} />
      </Animated.View>
      <Text style={{ color: '#fff', fontSize: 28, fontWeight: '700', letterSpacing: -0.5, lineHeight: 34, marginTop: S.lg, textAlign: 'center' }}>{approved ? 'Inspection approved' : underReview ? 'Submitted — under review' : 'Inspection submitted'}</Text>
      <View style={{ marginTop: S.sm, backgroundColor: C.card, borderRadius: 999, paddingHorizontal: 2, paddingVertical: 2 }}><StatusPill status={status || 'UNKNOWN'} /></View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', alignItems: 'center' }}>
        <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1 }}>REFERENCE NUMBER</Text>
        <Text style={{ color: C.text, fontSize: 20, fontWeight: '700', marginTop: 4, lineHeight: 25, textAlign: 'center', fontVariant: ['tabular-nums'] }} numberOfLines={2}>{number || '—'}</Text>
        {reasons ? <Text style={{ color: C.muted, marginTop: 8, textAlign: 'center', lineHeight: 20 }}>{reasons}</Text> : null}
      </Card>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Start next inspection" icon="qr" onPress={() => { setDraft(null); router.replace('/scan-qr'); }} />
        <GhostButton title="Go home" icon="home" onPress={() => { setDraft(null); router.replace('/(tabs)'); }} />
      </View>
      </ScrollView>
    </LinearGradient></>
  );
}
