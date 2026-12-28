/** Screen 1 — Splash (Obsidian Lime). Local token check, then auto-route
 * to Login or the FPA Hub. Routing logic unchanged. */
import React, { useEffect } from 'react';
import { Text, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Icon } from '../src/components/icons';
import { C, FONT } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';


export default function Splash() {
  const { ready, user } = useApp(); const router = useRouter(); const { isDaylight } = useTheme();
  useEffect(() => { if (ready) { const t = setTimeout(() => router.replace(user ? '/(tabs)' : '/login'), 500); return () => clearTimeout(t); } }, [ready, user, router]);
  return (
    <View style={{ flex: 1, backgroundColor: C.bg, alignItems: 'center', justifyContent: 'center', padding: 32 }}>
      <StatusBar style={isDaylight ? 'dark' : 'light'} />
      {/* Lime shield squircle */}
      <View accessible accessibilityLabel="Digital FPA Inspection logo"
        style={{
          width: 96, height: 96, borderRadius: 30, backgroundColor: C.primary,
          alignItems: 'center', justifyContent: 'center',
          shadowColor: '#000000', shadowOpacity: 0.22, shadowRadius: 6,
          shadowOffset: { width: 0, height: 10 }, elevation: 8,
        }}>
        <Icon name="shieldCheck" size={54} color={C.onPrimary} />
      </View>
      <Text accessibilityRole="header"
        style={{ color: C.text, fontSize: 34, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.8, marginTop: 28, textAlign: 'center', lineHeight: 44 }}>
        Digital FPA{'\n'}Inspection
      </Text>
      <Text style={{ color: C.muted, marginTop: 12, fontSize: 15, textAlign: 'center', lineHeight: 21, maxWidth: 280 }}>
        First Piece Approval — fast, traceable & offline-ready
      </Text>
      {/* Loading dots: lime pill + grey dots */}
      <View accessible accessibilityLabel="Loading" style={{ marginTop: 40, flexDirection: 'row', alignItems: 'center', gap: 7 }}>
        <View style={{ width: 22, height: 7, borderRadius: 4, backgroundColor: C.primary }} />
        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C.border }} />
        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C.border }} />
      </View>
      <View style={{
        marginTop: 28, borderWidth: 1, borderColor: C.hairline, borderRadius: 999,
        paddingHorizontal: 14, paddingVertical: 6,
      }}>
        <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6 }}>
          v1.0 · IST Plant Mode
        </Text>
      </View>
    </View>
  );
}
