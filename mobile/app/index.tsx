/** Screen 1 — Splash (token check local) */
import React, { useEffect } from 'react';
import { Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { StatusBar } from 'expo-status-bar';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { ShieldLogo } from '../src/components/ui';
import { C, GRAD_HERO } from '../src/theme';

export default function Splash() {
  const { ready, user } = useApp(); const router = useRouter();
  useEffect(() => { if (ready) { const t = setTimeout(() => router.replace(user ? '/(tabs)' : '/login'), 500); return () => clearTimeout(t); } }, [ready, user, router]);
  return (
    <><StatusBar style="light" /><LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32 }}>
      <ShieldLogo size={92} />
      <Text style={{ color: '#fff', fontSize: 32, fontWeight: '700', letterSpacing: -0.6, marginTop: 24, textAlign: 'center', lineHeight: 38 }}>Digital FPA{'\n'}Inspection</Text>
      <Text style={{ color: 'rgba(255,255,255,0.78)', marginTop: 12, fontSize: 15, textAlign: 'center', lineHeight: 21 }}>First Piece Approval — fast, traceable, offline-ready</Text>
      <View style={{ marginTop: 44, flexDirection: 'row', gap: 8 }}>{[0, 1, 2].map((i) => <View key={i} style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: i === 1 ? '#2DD4BF' : 'rgba(255,255,255,0.45)' }} />)}</View>
    </LinearGradient></>
  );
}
