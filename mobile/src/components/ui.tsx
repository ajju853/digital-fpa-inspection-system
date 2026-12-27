import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View, ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import Svg, { Circle, Defs, LinearGradient as SvgGradient, Stop } from 'react-native-svg';
import { C, FONT, GRAD, GRAD_DANGER, GRAD_HERO, R, S, SHADOW, statusBg, statusColor, statusLabel, statusTextColor, getActiveThemeMode, getActiveFontLocale } from '../theme';
import { Icon, IconName } from './icons';
import { PasswordRule } from '../lib/password';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { goBackOrHome } from '../lib/navigation';
import { useTheme } from '../lib/themeContext';
import { keyboardBehavior } from '../lib/layout';

export function Screen({ children, style }: { children: React.ReactNode; style?: ViewStyle }) {
  return <View style={[styles.screen, style]}>{children}</View>;
}
/** In-page header for stack screens: safe-area top padding (never under
 * the notch/status bar on web or native) + a real 48px back button that
 * falls back to Home when there is no history (deep link / reload). */
export function ScreenHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: React.ReactNode }) {
  const router = useRouter(); const insets = useSafeAreaInsets();
  const goBack = () => goBackOrHome(router);
  return (
    <View style={{ paddingTop: insets.top + 8, paddingHorizontal: S.md, paddingBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
      <Pressable accessibilityRole="button" accessibilityLabel="Go back" onPress={goBack}
        style={({ pressed }) => ({ width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.8 : 1 })}>
        <Icon name="arrowLeft" size={21} color={C.text} />
      </Pressable>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text accessibilityRole="header" numberOfLines={2} style={{ fontFamily: FONT.heading, color: C.text, fontSize: 21, fontWeight: '700', letterSpacing: -0.4, lineHeight: 26 }}>{title}</Text>
        {subtitle ? <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, marginTop: 1 }}>{subtitle}</Text> : null}
      </View>
      {right ?? null}
    </View>
  );
}
/** Sticky bottom action bar: always visible above the home indicator,
 * so primary actions/reasons are never clipped by scroll content. */
export function StickyFooter({ children }: { children: React.ReactNode }) {
  const insets = useSafeAreaInsets();
  return (
    <View style={{ paddingHorizontal: S.md, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 12) + 4, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.bg }}>
      {children}
    </View>
  );
}
/** Form screen wrapper: keyboard never covers fields/buttons, and taps on
 * buttons register while the keyboard is open (handled, not swallowed). */
export function KeyboardScreen({ children, contentContainerStyle }: { children: React.ReactNode; contentContainerStyle?: ViewStyle }) {
  return (
    <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1, backgroundColor: C.bg }}>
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
/** Calm dark tonal rounded-square tile holding an SVG icon (icon
 * system v1.0: 36-44px tile, r=12, 1px hairline, neutral glyph —
 * never a solid neon circle sticker). List rows, empty states, headers. */
export function IconTile({ name, size = 44, iconSize = 22, bg = C.surfaceMuted, color = C.neutralIcon, radius }: {
  name: IconName; size?: number; iconSize?: number; bg?: string; color?: string; radius?: number;
}) {
  return (
    <View style={{ width: size, height: size, borderRadius: radius ?? 12, backgroundColor: bg, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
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
  const off = !!disabled && !loading;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} accessibilityState={{ disabled: !!(disabled || loading) }}
      disabled={disabled || loading} onPress={onPress}
      style={({ pressed }) => ({
        opacity: pressed && !off ? 0.92 : 1,
        transform: [{ scale: pressed && !off ? 0.985 : 1 }],
        shadowColor: '#000000', shadowOpacity: off ? 0 : 0.18,
        shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: off ? 0 : 2,
        borderRadius: R.pill,
      })}>
      {/* Disabled = solid neutral charcoal with AA muted text (never
          washed-out lime at 45% opacity, which failed contrast). */}
      <LinearGradient colors={off ? [C.card2, C.card2] : danger ? [...GRAD_DANGER] : [...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={[styles.primary, small ? styles.primarySmall : null, off ? { borderWidth: 1, borderColor: C.border } : null]}>
        {loading ? <ActivityIndicator color={C.onPrimary} /> : (
          <>
            {icon ? <Icon name={icon} size={small ? 17 : 20} color={off ? C.muted : C.onPrimary} /> : null}
            <Text style={[styles.primaryText, small ? { fontSize: 14 } : null, off ? { color: C.muted } : null]} numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
            {!small ? (
              <View style={[styles.primaryOrb, off ? { backgroundColor: C.card2 } : null]}>
                <Icon name="arrowUpRight" size={17} color={off ? C.muted : danger ? C.ng : C.lime} />
              </View>
            ) : null}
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
      style={({ pressed }) => [styles.ghost, small ? styles.ghostSmall : null, danger ? styles.ghostDanger : null, { opacity: pressed ? 0.75 : 1, backgroundColor: pressed ? C.surfaceMuted : C.card }]}>
      {icon ? <Icon name={icon} size={small ? 16 : 19} color={danger ? C.ng : C.neutralIcon} /> : null}
      <Text style={[styles.ghostText, small ? { fontSize: 13.5 } : null, danger ? { color: C.ngDark } : null]} numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
    </Pressable>
  );
}
export function Field({ label, error, ...props }: any) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={styles.label}>{label}</Text>
      <TextInput placeholderTextColor={C.onNestedMuted} accessibilityLabel={label}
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
        <TextInput placeholderTextColor={C.onNestedMuted} accessibilityLabel={label}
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
          <Icon name={show ? 'eyeOff' : 'eye'} size={21} color={show ? C.text : C.onNestedMuted} />
        </Pressable>
      </View>
      {hint ? <Text style={{ color: C.muted, fontSize: 12.5, marginTop: 5 }}>{hint}</Text> : null}
      {rules?.length ? (
        <View style={{ marginTop: 7, gap: 3 }} accessibilityLabel="Password rules">
          {rules.map((r) => (
            <View key={r.id} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Icon name={r.met ? 'checkCircle' : 'circle'} size={15} color={r.met ? C.ok : C.faint} />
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
        backgroundColor: C.amberBg, flexShrink: 0,
        borderRadius: R.pill, paddingHorizontal: 8, paddingVertical: 2,
      }}>
      <Icon name="keyboard" size={12} color={C.amberDark} />
      <Text maxFontSizeMultiplier={1.3} style={{ color: C.amberDark, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8, includeFontPadding: false }}>MANUAL</Text>
    </View>
  );
}

/** 1px tinted pill border so pills pop crisply on white Daylight cards
 * (and stay subtle on Obsidian). Mirrors statusBg semantics. */
function statusPillBorder(status: string | null | undefined, daylight: boolean): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return daylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)';
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return daylight ? '#FECACA' : 'rgba(255,122,112,0.28)';
    case 'UNDER_REVIEW': case 'PENDING': case 'SUBMITTED': return daylight ? '#FCD34D' : 'rgba(251,191,36,0.28)';
    case 'QUEUED': case 'PENDING_SYNC': return daylight ? '#FDBA74' : 'rgba(251,146,60,0.28)';
    default: return daylight ? '#D5DBD3' : 'rgba(255,255,255,0.14)';
  }
}

export function StatusPill({ status }: { status?: string | null }) {
  const { mode } = useTheme();
  const col = statusColor(status, mode);
  return (
    <View accessible accessibilityLabel={`Status ${statusLabel(status)}`}
      style={[styles.pill, { backgroundColor: statusBg(status, mode), borderWidth: 1, borderColor: statusPillBorder(status, mode === 'daylight') }]}>
      <View style={[styles.dot, { backgroundColor: col }]} />
      <Text maxFontSizeMultiplier={1.25} style={[styles.pillText, { color: statusTextColor(status, mode) }]}>{statusLabel(status)}</Text>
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
            {/* dark = sitting on the lime hero, so the ring is obsidian→OK green */}
            <Stop offset="0" stopColor={dark ? C.obsidian : C.ok} />
            <Stop offset="1" stopColor={C.ok} />
          </SvgGradient>
        </Defs>
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={dark ? 'rgba(18,20,18,0.18)' : C.border} strokeWidth={11} fill="none" />
        <Circle cx={size / 2} cy={size / 2} r={r} stroke="url(#ringGrad)" strokeWidth={11} fill="none" strokeLinecap="round"
          strokeDasharray={`${circ}`} strokeDashoffset={circ * (1 - pct)} />
      </Svg>
      <Text style={{ color: dark ? C.onPrimary : C.text, fontSize: 26, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>
        {done}<Text style={{ color: dark ? 'rgba(18,20,18,0.68)' : C.muted, fontSize: 15 }}>/{total}</Text>
      </Text>
      <Text style={{ color: dark ? 'rgba(18,20,18,0.68)' : C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>completed</Text>
    </View>
  );
}
export function ProgressBar({ done, total }: { done: number; total: number }) {
  const pct = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return (
    <View accessible accessibilityLabel={`${done} of ${total}`} style={styles.barTrack}>
      <View style={[styles.barFill, { width: `${pct}%`, backgroundColor: C.ok }]} />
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
      <IconTile name={icon} size={68} iconSize={32} />
      <Text style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, textAlign: 'center', marginTop: S.md, maxWidth: 340, lineHeight: 22 }}>{title}</Text>
      {hint ? <Text style={{ color: C.muted, textAlign: 'center', marginTop: 6, lineHeight: 20, maxWidth: 340 }}>{hint}</Text> : null}
      {actionTitle && onAction ? <View style={{ marginTop: S.md, alignSelf: 'center', width: '100%', minWidth: 180, maxWidth: 280 }}><PrimaryButton size="small" title={actionTitle} onPress={onAction} /></View> : null}
    </View>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <View accessible accessibilityLabel={`Error: ${message}`}
      style={{ backgroundColor: C.ngBg, borderRadius: R.card, padding: S.md, marginBottom: S.md }}>
      <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' }}>
        <Icon name="alertTriangle" size={20} color={C.ng} />
        <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{message}</Text>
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
      <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, flex: 1 }}>
        {queued} item(s) pending sync — not approved until server confirms
      </Text>
    </View>
  );
}
export function ShieldLogo({ size = 64 }: { size?: number }) {
  return (
    <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
      style={{
        width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center',
        shadowColor: '#000000', shadowOpacity: 0.2, shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: 2,
      }}>
      <Icon name="shieldCheck" size={size * 0.54} color={C.onPrimary} />
    </LinearGradient>
  );
}
const makeStyles = () => StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  card: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, ...SHADOW,
  },
  sectionTitle: { fontFamily: FONT.heading, color: C.text, fontSize: 18, fontWeight: '700', letterSpacing: -0.3, lineHeight: 23, flexShrink: 1 },
  primary: {
    minHeight: 58, paddingVertical: 8, borderRadius: R.pill, alignItems: 'center', justifyContent: 'center',
    paddingLeft: S.lg, paddingRight: 9, flexDirection: 'row', gap: 8,
  },
  primaryText: { fontFamily: FONT.semibold, color: C.onPrimary, fontSize: 16, fontWeight: '600', letterSpacing: 0.1, flexShrink: 1, textAlign: 'center', includeFontPadding: false },
  primaryOrb: {
    width: 40, height: 40, borderRadius: 20, backgroundColor: C.obsidian,
    alignItems: 'center', justifyContent: 'center', flexShrink: 0,
  },
  ghost: {
    minHeight: 58, paddingVertical: 8, borderRadius: R.pill, borderWidth: 1, borderColor: C.border,
    alignItems: 'center', justifyContent: 'center', paddingHorizontal: S.lg,
    flexDirection: 'row', gap: 8,
  },
  ghostDanger: { borderColor: C.ng },
  ghostText: { fontFamily: FONT.semibold, color: C.text, fontSize: 15, fontWeight: '600', flexShrink: 1, textAlign: 'center', includeFontPadding: false },
  primarySmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: R.pill },
  ghostSmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: R.pill },
  label: { fontFamily: FONT.medium, color: C.muted, fontSize: 12, fontWeight: '500', marginBottom: 6, letterSpacing: 0.8, textTransform: 'uppercase', lineHeight: 16 },
  // White nested-card input: white fill, obsidian text (18.5:1).
  input: {
    backgroundColor: C.nested, borderWidth: 1.5, borderColor: C.nested, borderRadius: R.ctrl,
    color: C.onNested, fontFamily: FONT.body, fontSize: 16, paddingHorizontal: 16, minHeight: 56,
  },
  inputFocused: { borderColor: C.obsidian, borderWidth: 1.5 },
  error: { color: C.ngDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 5 },
  pill: {
    flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start',
    flexShrink: 0, borderRadius: R.pill, paddingHorizontal: 7, paddingVertical: 2.5,
  },
  dot: { width: 7, height: 7, borderRadius: 4 },
  pillText: { fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.1, flexShrink: 0, includeFontPadding: false },
  barTrack: { height: 8, borderRadius: 4, backgroundColor: C.card2, overflow: 'hidden' },
  barFill: { height: 8, borderRadius: 4 },
  skeleton: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, marginBottom: S.sm, justifyContent: 'center',
  },
  skeletonBar: { height: 12, borderRadius: 6, backgroundColor: C.card2 },
  offline: {
    backgroundColor: C.amberBg, borderBottomWidth: 1, borderColor: 'rgba(251,191,36,0.4)',
    paddingHorizontal: S.md, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', gap: 8,
  },
});
/** Theme-aware styles: rebuilt (cached per mode) when Appearance flips,
 * so shared components follow Daylight instead of frozen dark values. */
let styleCache: { mode: string; sheet: ReturnType<typeof makeStyles> } | null = null;
const styles = new Proxy({} as ReturnType<typeof makeStyles>, {
  get: (_t, k) => {
    const mode = `${getActiveThemeMode()}:${getActiveFontLocale()}`;
    if (!styleCache || styleCache.mode !== mode) styleCache = { mode, sheet: makeStyles() };
    return (styleCache.sheet as any)[k];
  },
});
