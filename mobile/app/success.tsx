/** Screen 21 — Inspection success (APPROVED / UNDER_REVIEW from server only) */
import React, { useEffect, useRef } from 'react';
import { Animated, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Card, GhostButton, PrimaryButton, Screen, StatusPill } from '../src/components/ui';
import { C, S } from '../src/theme';
import { useApp } from '../src/lib/store';

export default function Success() {
  const { number, status, reasons } = useLocalSearchParams<{ number?: string; status?: string; reasons?: string }>();
  const router = useRouter(); const { setDraft } = useApp();
  const scale = useRef(new Animated.Value(0.4)).current;
  useEffect(() => { Animated.spring(scale, { toValue: 1, friction: 5, useNativeDriver: true }).start(); }, [scale]);
  const underReview = (status || '').toUpperCase() === 'UNDER_REVIEW';
  return (
    <Screen><View style={{ flex: 1, padding: S.lg, justifyContent: 'center', alignItems: 'center' }}>
      <Animated.View style={{ width: 118, height: 118, borderRadius: 59, backgroundColor: (underReview ? C.amber : C.ok) + '26', borderWidth: 3, borderColor: underReview ? C.amber : C.ok, alignItems: 'center', justifyContent: 'center', transform: [{ scale }] }}>
        <Text style={{ fontSize: 56, color: underReview ? C.amber : C.ok, fontWeight: '900' }}>{underReview ? '◐' : '✓'}</Text>
      </Animated.View>
      <Text style={{ color: C.text, fontSize: 28, fontWeight: '900', marginTop: S.lg, textAlign: 'center' }}>{underReview ? 'Submitted — under review' : 'Inspection approved'}</Text>
      <View style={{ marginTop: S.sm }}><StatusPill status={status || 'APPROVED'} /></View>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch', alignItems: 'center' }}>
        <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1 }}>REFERENCE NUMBER</Text>
        <Text style={{ color: C.text, fontSize: 20, fontWeight: '900', marginTop: 4, fontVariant: ['tabular-nums'] }}>{number || '—'}</Text>
        {reasons ? <Text style={{ color: C.muted, marginTop: 8, textAlign: 'center', lineHeight: 20 }}>{reasons}</Text> : null}
      </Card>
      <View style={{ alignSelf: 'stretch', gap: S.sm, marginTop: S.lg }}>
        <PrimaryButton title="Start next inspection" onPress={() => { setDraft(null); router.replace('/scan-qr'); }} />
        <GhostButton title="Go home" onPress={() => { setDraft(null); router.replace('/(tabs)'); }} />
      </View>
    </View></Screen>
  );
}
