import React, { useEffect, useRef } from 'react';
import { ActivityIndicator, Animated, Pressable, StyleSheet, Text, TextInput, View, ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import Svg, { Circle } from 'react-native-svg';
import { C, GRAD, R, S, statusColor, statusLabel } from '../theme';

export function Screen({ children, style }: { children: React.ReactNode; style?: ViewStyle }) {
  return <View style={[styles.screen, style]}>{children}</View>;
}
export function Card({ children, style, onPress }: { children: React.ReactNode; style?: ViewStyle; onPress?: () => void }) {
  const inner = <View style={[styles.card, style]}>{children}</View>;
  return onPress ? <Pressable onPress={onPress} style={({ pressed }) => ({ opacity: pressed ? 0.85 : 1, transform: [{ scale: pressed ? 0.985 : 1 }] })}>{inner}</Pressable> : inner;
}
export function PrimaryButton({ title, onPress, loading, disabled, danger }: { title: string; onPress: () => void; loading?: boolean; disabled?: boolean; danger?: boolean }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} disabled={disabled || loading} onPress={onPress}
      style={({ pressed }) => ({ opacity: disabled ? 0.45 : pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.98 : 1 }] })}>
      <LinearGradient colors={danger ? ['#E11D48', '#F43F5E'] : [...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={styles.primary}>
        {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.primaryText}>{title}</Text>}
      </LinearGradient>
    </Pressable>
  );
}
export function GhostButton({ title, onPress }: { title: string; onPress: () => void }) {
  return <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [styles.ghost, { opacity: pressed ? 0.7 : 1 }]}><Text style={styles.ghostText}>{title}</Text></Pressable>;
}
export function Field({ label, error, ...props }: any) {
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={styles.label}>{label}</Text>
      <TextInput placeholderTextColor={C.faint} style={[styles.input, error ? { borderColor: C.ng } : null]} {...props} />
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </View>
  );
}
export function StatusPill({ status }: { status?: string | null }) {
  const col = statusColor(status);
  return <View style={[styles.pill, { backgroundColor: col + '22', borderColor: col + '66' }]}><View style={[styles.dot, { backgroundColor: col }]} /><Text style={[styles.pillText, { color: col }]}>{statusLabel(status)}</Text></View>;
}
export function ProgressRing({ done, total, size = 118 }: { done: number; total: number; size?: number }) {
  const r = (size - 16) / 2; const circ = 2 * Math.PI * r;
  const pct = total > 0 ? Math.min(1, done / total) : 0;
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <Svg width={size} height={size} style={{ position: 'absolute', transform: [{ rotate: '-90deg' }] }}>
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={C.card2} strokeWidth={11} fill="none" />
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={C.cyan} strokeWidth={11} fill="none" strokeLinecap="round" strokeDasharray={`${circ}`} strokeDashoffset={circ * (1 - pct)} />
      </Svg>
      <Text style={{ color: C.text, fontSize: 26, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{done}<Text style={{ color: C.muted, fontSize: 15 }}>/{total}</Text></Text>
      <Text style={{ color: C.muted, fontSize: 11 }}>completed</Text>
    </View>
  );
}
export function ProgressBar({ done, total }: { done: number; total: number }) {
  const pct = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return <View style={styles.barTrack}><View style={[styles.barFill, { width: `${pct}%` }]} /></View>;
}
export function Skeleton({ height = 84 }: { height?: number }) {
  const o = useRef(new Animated.Value(0.35)).current;
  useEffect(() => { const a = Animated.loop(Animated.sequence([Animated.timing(o, { toValue: 0.75, duration: 650, useNativeDriver: true }), Animated.timing(o, { toValue: 0.35, duration: 650, useNativeDriver: true })])); a.start(); return () => a.stop(); }, [o]);
  return <Animated.View style={[styles.card, { height, opacity: o, marginBottom: S.sm }]} />;
}
export function EmptyState({ glyph, title, hint, actionTitle, onAction }: { glyph: string; title: string; hint?: string; actionTitle?: string; onAction?: () => void }) {
  return (
    <View style={{ alignItems: 'center', padding: S.xl }}>
      <Text style={{ fontSize: 44, marginBottom: S.sm }}>{glyph}</Text>
      <Text style={{ color: C.text, fontSize: 17, fontWeight: '700', textAlign: 'center' }}>{title}</Text>
      {hint ? <Text style={{ color: C.muted, textAlign: 'center', marginTop: 6, lineHeight: 20 }}>{hint}</Text> : null}
      {actionTitle && onAction ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title={actionTitle} onPress={onAction} /></View> : null}
    </View>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return <Card style={{ borderColor: C.ng + '66', marginBottom: S.md }}><Text style={{ color: C.ng, fontWeight: '700' }}>⚠ {message}</Text>{onRetry ? <View style={{ marginTop: S.sm }}><GhostButton title="Retry" onPress={onRetry} /></View> : null}</Card>;
}
export function OfflineBanner({ queued }: { queued: number }) {
  if (!queued) return null;
  return <View style={styles.offline}><Text style={{ color: '#FDE68A', fontWeight: '700', fontSize: 13 }}>⏳ {queued} item(s) pending sync — not approved until server confirms</Text></View>;
}
export function ShieldLogo({ size = 64 }: { size?: number }) {
  return (
    <LinearGradient colors={[...GRAD]} style={{ width: size, height: size, borderRadius: size * 0.3, alignItems: 'center', justifyContent: 'center' }}>
      <Text style={{ fontSize: size * 0.5 }}>🛡️</Text>
    </LinearGradient>
  );
}
const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.ink },
  card: { backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border, padding: S.md, shadowColor: '#000', shadowOpacity: 0.25, shadowRadius: 12, shadowOffset: { width: 0, height: 6 }, elevation: 4 },
  primary: { minHeight: 56, borderRadius: R.pill, alignItems: 'center', justifyContent: 'center', paddingHorizontal: S.lg },
  primaryText: { color: '#fff', fontSize: 16, fontWeight: '800', letterSpacing: 0.2 },
  ghost: { minHeight: 50, borderRadius: R.pill, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', paddingHorizontal: S.lg, backgroundColor: C.card },
  ghostText: { color: C.text, fontSize: 15, fontWeight: '700' },
  label: { color: C.muted, fontSize: 13, fontWeight: '700', marginBottom: 6, letterSpacing: 0.4, textTransform: 'uppercase' },
  input: { backgroundColor: C.ink2, borderWidth: 1, borderColor: C.border, borderRadius: R.ctrl, color: C.text, fontSize: 16, paddingHorizontal: 14, minHeight: 54 },
  error: { color: C.ng, fontSize: 13, marginTop: 5 },
  pill: { flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', borderWidth: 1, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 },
  dot: { width: 7, height: 7, borderRadius: 4 },
  pillText: { fontSize: 11, fontWeight: '800', letterSpacing: 0.5 },
  barTrack: { height: 8, borderRadius: 4, backgroundColor: C.card2, overflow: 'hidden' },
  barFill: { height: 8, borderRadius: 4, backgroundColor: C.cyan },
  offline: { backgroundColor: '#451A03', borderBottomWidth: 1, borderColor: '#92400E', paddingHorizontal: S.md, paddingVertical: 9 },
});
