/** Screen 1 — Splash / Boot (Industrial Obsidian + Acid-Lime).
 * Local token check, then auto-route to Login or the FPA Hub.
 * Routing logic unchanged: route the moment boot state is known,
 * no artificial splash hold. */
import React, { useEffect, useRef } from 'react';
import { Animated, Easing, StyleSheet, Text, View } from 'react-native';
import Svg, { Circle, Defs, RadialGradient, Rect, Stop } from 'react-native-svg';
import { StatusBar } from 'expo-status-bar';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';
import { Icon } from '../src/components/icons';
import { FONT } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';

/** Decorative precision dot matrix + faint concentric rings + soft
 * lime ambient wash behind the emblem, mirroring the Login backdrop.
 * Memoized/static: no blur, no runtime repaint. */
const SplashBackdrop = React.memo(function SplashBackdrop({ isDaylight }: { isDaylight: boolean }) {
  const dot = isDaylight ? 'rgba(18,20,18,0.10)' : 'rgba(244,246,242,0.09)';
  const ring = isDaylight ? 'rgba(18,20,18,0.07)' : 'rgba(244,246,242,0.06)';
  const dots = [];
  for (let row = 0; row < 13; row++) {
    for (let col = 0; col < 13; col++) {
      dots.push(<Circle key={`${row}-${col}`} cx={20 + col * 26} cy={20 + row * 26} r={1.1} fill={dot} />);
    }
  }
  return (
    <View pointerEvents="none" style={[StyleSheet.absoluteFill, { overflow: 'hidden', alignItems: 'center', justifyContent: 'center' }]}>
      <Svg width={420} height={420}>
        <Defs>
          <RadialGradient id="splashWash" cx="50%" cy="50%" r="50%">
            <Stop offset="0%" stopColor="#DCFF00" stopOpacity={isDaylight ? 0.14 : 0.10} />
            <Stop offset="55%" stopColor="#DCFF00" stopOpacity={isDaylight ? 0.05 : 0.035} />
            <Stop offset="100%" stopColor="#DCFF00" stopOpacity={0} />
          </RadialGradient>
          <RadialGradient id="splashFade" cx="50%" cy="50%" r="50%">
            <Stop offset="0%" stopColor="#FFFFFF" stopOpacity={1} />
            <Stop offset="72%" stopColor="#FFFFFF" stopOpacity={0.55} />
            <Stop offset="100%" stopColor="#FFFFFF" stopOpacity={0} />
          </RadialGradient>
        </Defs>
        <Rect x={0} y={0} width={420} height={420} fill="url(#splashWash)" />
        <Circle cx={210} cy={210} r={118} fill="none" stroke={ring} strokeWidth={1} />
        <Circle cx={210} cy={210} r={168} fill="none" stroke={ring} strokeWidth={1} />
        <Circle cx={210} cy={210} r={204} fill="none" stroke={ring} strokeWidth={1} />
        {dots}
      </Svg>
    </View>
  );
});

export default function Splash() {
  const { ready, user } = useApp(); const router = useRouter(); const { isDaylight } = useTheme();
  const insets = useSafeAreaInsets();
  const fill = useRef(new Animated.Value(0)).current;
  // Route the moment boot state is known — no artificial splash hold.
  useEffect(() => { if (ready) router.replace(user ? '/(tabs)' : '/login'); }, [ready, user, router]);
  // Honest boot indicator: indeterminate-style sweep while the
  // secure session check runs; stops with the screen.
  useEffect(() => {
    const anim = Animated.loop(Animated.sequence([
      Animated.timing(fill, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.ease), useNativeDriver: false }),
      Animated.timing(fill, { toValue: 0.25, duration: 450, easing: Easing.inOut(Easing.ease), useNativeDriver: false }),
    ]));
    anim.start();
    return () => anim.stop();
  }, [fill]);

  const bg = isDaylight ? '#F4F5F0' : '#0C0E0C';
  const text = isDaylight ? '#121412' : '#F4F6F2';
  const muted = isDaylight ? '#555C55' : '#9CA39C';
  const meta = isDaylight ? '#555C55' : '#8A938A';

  return (
    <View style={{
      flex: 1, backgroundColor: bg, justifyContent: 'space-between',
      paddingTop: insets.top + 12, paddingBottom: insets.bottom + 20, paddingHorizontal: 28,
    }}>
      <StatusBar style={isDaylight ? 'dark' : 'light'} />
      <SplashBackdrop isDaylight={isDaylight} />

      {/* Top meta bar */}
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: isDaylight ? '#121412' : '#DCFF00' }} />
          <Text maxFontSizeMultiplier={1.3} style={{ color: meta, fontSize: 10.5, fontFamily: FONT.monoSemibold, letterSpacing: 1.6, lineHeight: 14, includeFontPadding: false }}>PLANT OPS</Text>
        </View>
        <Text maxFontSizeMultiplier={1.3} style={{ color: meta, fontSize: 10.5, fontFamily: FONT.mono, letterSpacing: 1.6, lineHeight: 14, includeFontPadding: false }}>IST · UTC+05:30</Text>
      </View>

      {/* Center brand lockup */}
      <View style={{ alignItems: 'center' }}>
        <View accessible accessibilityLabel="Digital FPA Inspection logo"
          style={{
            width: 102, height: 102, borderRadius: 28,
            backgroundColor: isDaylight ? '#FFFFFF' : '#141714',
            borderWidth: 1, borderColor: isDaylight ? '#D8DDD6' : '#2A312A',
            alignItems: 'center', justifyContent: 'center',
          }}>
          <View style={{
            width: 74, height: 74, borderRadius: 20, backgroundColor: '#DCFF00',
            alignItems: 'center', justifyContent: 'center',
          }}>
            <Icon name="shieldCheck" size={40} color="#121412" />
          </View>
        </View>
        <Text accessibilityRole="header" numberOfLines={1} maxFontSizeMultiplier={1.3}
          style={{ color: text, fontSize: 34, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.8, marginTop: 26, textAlign: 'center', lineHeight: 40, includeFontPadding: false }}>
          Digital FPA<Text style={{ color: isDaylight ? '#5C7200' : '#DCFF00', lineHeight: 40, includeFontPadding: false }}>.</Text>
        </Text>
        <Text maxFontSizeMultiplier={1.3} style={{ color: muted, fontSize: 10.5, fontFamily: FONT.monoSemibold, letterSpacing: 2.6, marginTop: 8, textAlign: 'center', lineHeight: 14, includeFontPadding: false }}>
          INSPECTION SYSTEM
        </Text>
        <Text maxFontSizeMultiplier={1.3} style={{ color: muted, marginTop: 14, fontSize: 14, textAlign: 'center', lineHeight: 20, maxWidth: 280, includeFontPadding: false }}>
          First Piece Approval · Traceable{'\n'}&amp; offline-ready
        </Text>
        {/* Honest boot indicator */}
        <View accessible accessibilityLabel="Loading" style={{ marginTop: 34, alignItems: 'center' }}>
          <View style={{ width: 150, height: 3, borderRadius: 999, backgroundColor: isDaylight ? '#E2E5DF' : '#1F241F', overflow: 'hidden' }}>
            <Animated.View style={{
              height: 3, borderRadius: 999, backgroundColor: '#DCFF00',
              width: fill.interpolate({ inputRange: [0, 1], outputRange: [18, 150] }),
            }} />
          </View>
          <Text maxFontSizeMultiplier={1.3} style={{ color: meta, fontSize: 11, fontFamily: FONT.mono, letterSpacing: 0.6, marginTop: 12, lineHeight: 15, includeFontPadding: false }}>
            Checking secure session…
          </Text>
        </View>
      </View>

      {/* Anchored footer */}
      <View style={{ alignItems: 'center' }}>
        <View style={{
          flexDirection: 'row', alignItems: 'center', gap: 7,
          borderWidth: 1, borderColor: isDaylight ? '#D8DDD6' : '#262B26', borderRadius: 999,
          backgroundColor: isDaylight ? '#FFFFFF' : '#121412',
          paddingHorizontal: 14, paddingVertical: 7,
        }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: '#4ADE80' }} />
          <Text maxFontSizeMultiplier={1.3} style={{ color: text, fontSize: 12, fontFamily: FONT.monoSemibold, letterSpacing: 0.6, lineHeight: 16, includeFontPadding: false }}>
            v1.0 · IST Plant Mode
          </Text>
        </View>
        <Text maxFontSizeMultiplier={1.3} style={{ color: meta, fontSize: 11.5, marginTop: 10, lineHeight: 15, includeFontPadding: false }}>
          Encrypted vault · Role-based access
        </Text>
      </View>
    </View>
  );
}
