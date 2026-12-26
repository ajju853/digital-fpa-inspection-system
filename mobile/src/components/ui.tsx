import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View, ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import Svg, { Circle, Defs, LinearGradient as SvgGradient, Stop } from 'react-native-svg';
import { C, GRAD, GRAD_DANGER, GRAD_HERO, R, S, SHADOW, statusColor, statusLabel, statusTextColor } from '../theme';
import { Icon, IconName } from './icons';
import { PasswordRule } from '../lib/password';

export function Screen({ children, style }: { children: React.ReactNode; style?: ViewStyle }) {
  return <View style={[styles.screen, style]}>{children}</View>;
}
/** Form screen wrapper: keyboard never covers fields/buttons, and taps on
 * buttons register while the keyboard is open (handled, not swallowed). */
export function KeyboardScreen({ children, contentContainerStyle }: { children: React.ReactNode; contentContainerStyle?: ViewStyle }) {
  return (
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, backgroundColor: C.bg }}>
      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
        contentContainerStyle={[{ padding: S.md, paddingBottom: 40 }, contentContainerStyle]}>
        {children}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
export function Card({ children, style, onPress, accessibilityLabel, accessibilityState }: {
  children: React.ReactNode; style?: ViewStyle; onPress?: () => void;
  accessibilityLabel?: string; accessibilityState?: { selected?: boolean; disabled?: boolean };
}) {
  const inner = <View style={[styles.card, style]}>{children}</View>;
  return onPress ? (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel} accessibilityState={accessibilityState} onPress={onPress}
      style={({ pressed }) => ({ flex: style?.flex, minHeight: 48, opacity: pressed ? 0.92 : 1, transform: [{ scale: pressed ? 0.988 : 1 }] })}>{inner}</Pressable>
  ) : inner;
}
/** Soft-tinted square tile holding an SVG icon — list rows, empty states, headers. */
export function IconTile({ name, size = 46, iconSize = 23, bg = '#E7F0FE', color = C.primary, radius = 14 }: {
  name: IconName; size?: number; iconSize?: number; bg?: string; color?: string; radius?: number;
}) {
  return (
    <View style={{ width: size, height: size, borderRadius: radius, backgroundColor: bg, alignItems: 'center', justifyContent: 'center' }}>
      <Icon name={name} size={iconSize} color={color} />
    </View>
  );
}
export function SectionTitle({ children, style }: { children: React.ReactNode; style?: ViewStyle }) {
  return <Text style={[styles.sectionTitle, style as any]}>{children}</Text>;
}
export type ButtonSize = 'default' | 'small';
/** Touch targets stay >=44px even in the small variant. */
export const BUTTON_MIN_HEIGHT: Record<ButtonSize, number> = { default: 58, small: 44 };

export function PrimaryButton({ title, onPress, loading, disabled, danger, icon, size = 'default' }: {
  title: string; onPress: () => void; loading?: boolean; disabled?: boolean; danger?: boolean; icon?: IconName; size?: ButtonSize;
}) {
  const small = size === 'small';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} accessibilityState={{ disabled: !!(disabled || loading) }}
      disabled={disabled || loading} onPress={onPress}
      style={({ pressed }) => ({
        opacity: disabled ? 0.45 : pressed ? 0.92 : 1,
        transform: [{ scale: pressed ? 0.985 : 1 }],
        shadowColor: danger ? C.ng : C.primary, shadowOpacity: disabled ? 0 : 0.28,
        shadowRadius: 14, shadowOffset: { width: 0, height: 6 }, elevation: disabled ? 0 : 4,
        borderRadius: R.ctrl,
      })}>
      <LinearGradient colors={danger ? [...GRAD_DANGER] : [...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={[styles.primary, small ? styles.primarySmall : null]}>
        {loading ? <ActivityIndicator color="#fff" /> : (
          <>
            {icon ? <Icon name={icon} size={small ? 17 : 20} color="#fff" strokeWidth={2} /> : null}
            <Text style={[styles.primaryText, small ? { fontSize: 14 } : null]} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
          </>
        )}
      </LinearGradient>
    </Pressable>
  );
}
export function GhostButton({ title, onPress, icon, danger, size = 'default' }: { title: string; onPress: () => void; icon?: IconName; danger?: boolean; size?: ButtonSize }) {
  const small = size === 'small';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} onPress={onPress}
      style={({ pressed }) => [styles.ghost, small ? styles.ghostSmall : null, { opacity: pressed ? 0.75 : 1, backgroundColor: pressed ? C.surfaceMuted : C.card }]}>
      {icon ? <Icon name={icon} size={small ? 16 : 19} color={danger ? C.ngDark : C.primary} /> : null}
      <Text style={[styles.ghostText, small ? { fontSize: 13.5 } : null, danger ? { color: C.ngDark } : null]} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
    </Pressable>
  );
}
export function Field({ label, error, ...props }: any) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={styles.label}>{label}</Text>
      <TextInput placeholderTextColor={C.faint} accessibilityLabel={label}
        onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
        onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
        style={[styles.input, focused ? styles.inputFocused : null, error ? { borderColor: C.ng } : null,
          props.multiline ? { minHeight: 84, paddingTop: 14, textAlignVertical: 'top' } : null]} {...props} />
      {error ? <Text style={styles.error} accessibilityLiveRegion="polite">{error}</Text> : null}
    </View>
  );
}
/**
 * Password input with the eye toggle INSIDE the field (right side) and
 * optional visible rules underneath (live met/unmet, icon + text).
 */
export function PasswordField({ label, rules, hint, ...props }: { label: string; rules?: PasswordRule[]; hint?: string } & Record<string, any>) {
  const [show, setShow] = useState(false);
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={styles.label}>{label}</Text>
      <View>
        <TextInput placeholderTextColor={C.faint} accessibilityLabel={label}
          secureTextEntry={!show} autoCapitalize="none" autoCorrect={false}
          onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
          onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
          style={[styles.input, focused ? styles.inputFocused : null, { paddingRight: 56 }]} {...props} />
        <Pressable accessibilityRole="button"
          accessibilityLabel={show ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
          accessibilityState={{ selected: show }}
          onPress={() => setShow(!show)} hitSlop={8}
          style={({ pressed }) => ({
            position: 'absolute', right: 6, top: 4, width: 48, height: 48, borderRadius: 12,
            alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.7 : 1,
          })}>
          <Icon name={show ? 'eyeOff' : 'eye'} size={21} color={show ? C.primary : C.muted} />
        </Pressable>
      </View>
      {hint ? <Text style={{ color: C.muted, fontSize: 12.5, marginTop: 5 }}>{hint}</Text> : null}
      {rules?.length ? (
        <View style={{ marginTop: 7, gap: 3 }} accessibilityLabel="Password rules">
          {rules.map((r) => (
            <View key={r.id} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Icon name={r.met ? 'checkCircle' : 'circle'} size={15} color={r.met ? C.ok : C.faint} strokeWidth={2.2} />
              <Text style={{ color: r.met ? C.okDark : C.muted, fontSize: 12.5, fontWeight: r.met ? '700' : '600', flex: 1, lineHeight: 17 }}>{r.label}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

/** Amber badge marking a manually typed barcode (audit-visible). */
export function ManualBadge() {
  return (
    <View accessible accessibilityLabel="Manually entered barcode"
      style={{
        flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start',
        backgroundColor: C.amberBg, borderWidth: 1, borderColor: '#FEDF89',
        borderRadius: R.pill, paddingHorizontal: 8, paddingVertical: 2,
      }}>
      <Icon name="keyboard" size={12} color={C.amberDark} strokeWidth={2.2} />
      <Text maxFontSizeMultiplier={1.3} style={{ color: C.amberDark, fontSize: 10.5, fontWeight: '900', letterSpacing: 0.8 }}>MANUAL</Text>
    </View>
  );
}

export function StatusPill({ status }: { status?: string | null }) {
  const col = statusColor(status);
  return (
    <View accessible accessibilityLabel={`Status ${statusLabel(status)}`}
      style={[styles.pill, { backgroundColor: col + '1A', borderColor: col + '59', flexShrink: 1, maxWidth: '100%' }]}>
      <View style={[styles.dot, { backgroundColor: col }]} />
      <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={[styles.pillText, { color: statusTextColor(status) }]}>{statusLabel(status)}</Text>
    </View>
  );
}
export function ProgressRing({ done, total, size = 118, dark }: { done: number; total: number; size?: number; dark?: boolean }) {
  const r = (size - 16) / 2; const circ = 2 * Math.PI * r;
  const pct = total > 0 ? Math.min(1, done / total) : 0;
  return (
    <View accessible accessibilityLabel={`${done} of ${total} completed`}
      style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <Svg width={size} height={size} style={{ position: 'absolute', transform: [{ rotate: '-90deg' }] }}>
        <Defs>
          <SvgGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
            <Stop offset="0" stopColor={dark ? '#38BDF8' : C.primary} />
            <Stop offset="1" stopColor={dark ? '#2DD4BF' : '#0096C7'} />
          </SvgGradient>
        </Defs>
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={dark ? 'rgba(255,255,255,0.16)' : '#E1EAF6'} strokeWidth={11} fill="none" />
        <Circle cx={size / 2} cy={size / 2} r={r} stroke="url(#ringGrad)" strokeWidth={11} fill="none" strokeLinecap="round"
          strokeDasharray={`${circ}`} strokeDashoffset={circ * (1 - pct)} />
      </Svg>
      <Text style={{ color: dark ? '#fff' : C.text, fontSize: 26, fontWeight: '800', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>
        {done}<Text style={{ color: dark ? 'rgba(255,255,255,0.65)' : C.muted, fontSize: 15 }}>/{total}</Text>
      </Text>
      <Text style={{ color: dark ? 'rgba(255,255,255,0.65)' : C.muted, fontSize: 11, fontWeight: '600' }}>completed</Text>
    </View>
  );
}
export function ProgressBar({ done, total }: { done: number; total: number }) {
  const pct = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return (
    <View accessible accessibilityLabel={`${done} of ${total}`} style={styles.barTrack}>
      <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }}
        style={[styles.barFill, { width: `${pct}%` }]} />
    </View>
  );
}
export function Skeleton({ height = 84 }: { height?: number }) {
  const o = useRef(new Animated.Value(0.45)).current;
  useEffect(() => {
    const a = Animated.loop(Animated.sequence([
      Animated.timing(o, { toValue: 0.9, duration: 650, useNativeDriver: true }),
      Animated.timing(o, { toValue: 0.45, duration: 650, useNativeDriver: true }),
    ]));
    a.start(); return () => a.stop();
  }, [o]);
  return (
    <Animated.View accessible accessibilityLabel="Loading" style={[styles.skeleton, { height, opacity: o }]}>
      <View style={[styles.skeletonBar, { width: '55%' }]} />
      <View style={[styles.skeletonBar, { width: '80%', marginTop: 10 }]} />
      <View style={[styles.skeletonBar, { width: '38%', marginTop: 10 }]} />
    </Animated.View>
  );
}
export function EmptyState({ icon = 'clipboard', title, hint, actionTitle, onAction, style }: {
  icon?: IconName; title: string; hint?: string; actionTitle?: string; onAction?: () => void; style?: ViewStyle;
}) {
  return (
    <View style={[{ alignItems: 'center', padding: S.lg }, style]}>
      <IconTile name={icon} size={68} iconSize={32} radius={22} />
      <Text style={{ color: C.text, fontSize: 17, fontWeight: '800', letterSpacing: -0.2, textAlign: 'center', marginTop: S.md, maxWidth: 340, lineHeight: 22 }}>{title}</Text>
      {hint ? <Text style={{ color: C.muted, textAlign: 'center', marginTop: 6, lineHeight: 20, maxWidth: 340 }}>{hint}</Text> : null}
      {actionTitle && onAction ? <View style={{ marginTop: S.md, alignSelf: 'center', width: '100%', minWidth: 180, maxWidth: 280 }}><PrimaryButton size="small" title={actionTitle} onPress={onAction} /></View> : null}
    </View>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <View accessible accessibilityLabel={`Error: ${message}`}
      style={{ backgroundColor: C.ngBg, borderWidth: 1, borderColor: '#FECDCA', borderRadius: R.card, padding: S.md, marginBottom: S.md }}>
      <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}>
        <Icon name="alert" size={20} color={C.ngDark} />
        <Text style={{ color: C.ngDark, fontWeight: '700', flex: 1, lineHeight: 20 }}>{message}</Text>
      </View>
      {onRetry ? <View style={{ marginTop: S.sm, alignSelf: 'flex-start' }}><GhostButton size="small" title="Retry" icon="sync" onPress={onRetry} /></View> : null}
    </View>
  );
}
export function OfflineBanner({ queued }: { queued: number }) {
  if (!queued) return null;
  return (
    <View style={styles.offline} accessible accessibilityLiveRegion="polite" accessibilityLabel={`${queued} item(s) pending sync — not approved until server confirms`}>
      <Icon name="wifiOff" size={17} color={C.amberDark} />
      <Text style={{ color: C.amberDark, fontWeight: '700', fontSize: 13, flex: 1 }}>
        {queued} item(s) pending sync — not approved until server confirms
      </Text>
    </View>
  );
}
export function ShieldLogo({ size = 64 }: { size?: number }) {
  return (
    <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
      style={{
        width: size, height: size, borderRadius: size * 0.3, alignItems: 'center', justifyContent: 'center',
        borderWidth: 1, borderColor: 'rgba(255,255,255,0.22)',
        shadowColor: '#07182E', shadowOpacity: 0.35, shadowRadius: 18, shadowOffset: { width: 0, height: 8 }, elevation: 6,
      }}>
      <Icon name="shieldCheck" size={size * 0.54} color="#fff" strokeWidth={1.7} />
    </LinearGradient>
  );
}
const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  card: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, ...SHADOW,
  },
  sectionTitle: { color: C.text, fontSize: 18, fontWeight: '800', letterSpacing: -0.3, lineHeight: 23, flexShrink: 1 },
  primary: {
    minHeight: 58, borderRadius: R.ctrl, alignItems: 'center', justifyContent: 'center',
    paddingHorizontal: S.lg, flexDirection: 'row', gap: 8,
  },
  primaryText: { color: '#fff', fontSize: 16, fontWeight: '800', letterSpacing: 0.1, flexShrink: 1, textAlign: 'center' },
  ghost: {
    minHeight: 58, borderRadius: R.ctrl, borderWidth: 1, borderColor: C.border,
    alignItems: 'center', justifyContent: 'center', paddingHorizontal: S.lg,
    flexDirection: 'row', gap: 8,
  },
  ghostText: { color: C.text, fontSize: 15, fontWeight: '700', flexShrink: 1, textAlign: 'center' },
  primarySmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: 13 },
  ghostSmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: 13 },
  label: { color: C.muted, fontSize: 12, fontWeight: '800', marginBottom: 6, letterSpacing: 0.8, textTransform: 'uppercase', lineHeight: 16 },
  input: {
    backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.ctrl,
    color: C.text, fontSize: 16, paddingHorizontal: 16, minHeight: 56,
  },
  inputFocused: { borderColor: C.primary, borderWidth: 1.5 },
  error: { color: C.ngDark, fontSize: 13, fontWeight: '600', marginTop: 5 },
  pill: {
    flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start',
    borderWidth: 1, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4,
  },
  dot: { width: 7, height: 7, borderRadius: 4 },
  pillText: { fontSize: 11, fontWeight: '800', letterSpacing: 0.5, flexShrink: 1 },
  barTrack: { height: 8, borderRadius: 4, backgroundColor: '#E1EAF6', overflow: 'hidden' },
  barFill: { height: 8, borderRadius: 4 },
  skeleton: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, marginBottom: S.sm, justifyContent: 'center',
  },
  skeletonBar: { height: 12, borderRadius: 6, backgroundColor: '#E1EAF6' },
  offline: {
    backgroundColor: C.amberBg, borderBottomWidth: 1, borderColor: '#FEDF89',
    paddingHorizontal: S.md, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', gap: 8,
  },
});
