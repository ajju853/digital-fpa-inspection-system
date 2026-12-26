/** Screen 1 — Splash (token check local) */
import React, { useEffect } from 'react';
import { Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { ShieldLogo } from '../src/components/ui';
import { C, GRAD_HERO } from '../src/theme';

export default function Splash() {
  const { ready, user } = useApp(); const router = useRouter();
  useEffect(() => { if (ready) { const t = setTimeout(() => router.replace(user ? '/(tabs)' : '/login'), 500); return () => clearTimeout(t); } }, [ready, user, router]);
  return (
    <LinearGradient colors={[...GRAD_HERO]} style={{ flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32 }}>
      <ShieldLogo size={92} />
      <Text style={{ color: '#fff', fontSize: 30, fontWeight: '900', marginTop: 22, textAlign: 'center' }}>Digital FPA{'\n'}Inspection</Text>
      <Text style={{ color: 'rgba(255,255,255,0.75)', marginTop: 10, fontSize: 15 }}>First Piece Approval — fast, traceable, offline-ready</Text>
      <View style={{ marginTop: 40 }}><Text style={{ color: C.cyan, fontWeight: '700' }}>● ● ●</Text></View>
    </LinearGradient>
  );
}
