import React, { useEffect, useMemo, useRef, useState } from 'react';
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
import { WEB_NO_OUTLINE, keyboardBehavior } from '../lib/layout';
import { useApp } from '../lib/store';
import { makeTranslator, statusLabelI18n } from '../i18n';

/** Translator for these low-level primitives. No import cycle:
 * lib/store (and its deps) never import components/ui. Null-safe:
 * outside AppProvider the context is null and English is used, so
 * primitives never crash when rendered standalone. */
const EN_T = makeTranslator('en');
function useT() { return useApp()?.t ?? EN_T; }
function useLang() { return useApp()?.lang ?? 'en'; }

/**
 * Generation key for memoized leaf components. Theme and font locale
 * live in mutated globals (C / FONT) that ThemeProvider/AppProvider
 * swap before re-rendering the tree, so a bare React.memo on a
 * component reading C.* / FONT.* would freeze the old palette/font
 * when its own props are unchanged. The cheap unmemoized wrapper
 * passes this key through: memo bails on ordinary parent re-renders
 * (lists, typing, sync state) and re-renders exactly once when the
 * Obsidian/Daylight mode or en/hi/mr font locale flips.
 */
const themeGen = () => `${getActiveThemeMode()}:${getActiveFontLocale()}`;

/** Stable gradient geometry: fresh {x,y} objects / spread copies of
 * the gradient tuples on every render make expo-linear-gradient treat
 * the gradient as changed
 * and update the native view; module constants keep identity stable. */
const GRAD_START = { x: 0, y: 0 };
const GRAD_END = { x: 1, y: 1 };

export function Screen({ children, style }: { children: React.ReactNode; style?: ViewStyle }) {
  return <View style={[styles.screen, style]}>{children}</View>;
}
/** In-page header for stack screens: safe-area top padding (never under
 * the notch/status bar on web or native) + a real 48px back button that
 * falls back to Home when there is no history (deep link / reload). */
export function ScreenHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: React.ReactNode }) {
  const t = useT();
  const router = useRouter(); const insets = useSafeAreaInsets();
  const goBack = () => goBackOrHome(router);
  return (
    <View style={[styles.headerRow, { paddingTop: insets.top + 8 }]}>
      <Pressable accessibilityRole="button" accessibilityLabel={t('ui.goBack')} onPress={goBack}
        style={({ pressed }) => (pressed ? styles.headerBackPressed : styles.headerBack)}>
        <Icon name="arrowLeft" size={21} color={C.text} />
      </Pressable>
      <View style={styles.headerTitleWrap}>
        <Text accessibilityRole="header" numberOfLines={2} style={styles.headerTitle}>{title}</Text>
        {subtitle ? <Text numberOfLines={1} ellipsizeMode="tail" style={styles.headerSubtitle}>{subtitle}</Text> : null}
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
    <View style={[styles.stickyFooter, { paddingBottom: Math.max(insets.bottom, 12) + 4 }]}>
      {children}
    </View>
  );
}
/** Form screen wrapper: keyboard never covers fields/buttons, and taps on
 * buttons register while the keyboard is open (handled, not swallowed). */
export function KeyboardScreen({ children, contentContainerStyle }: { children: React.ReactNode; contentContainerStyle?: ViewStyle }) {
  return (
    <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={styles.keyboardRoot}>
      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
        contentContainerStyle={[styles.keyboardContent, contentContainerStyle]}>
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
type IconTileProps = {
  name: IconName; size?: number; iconSize?: number; bg?: string; color?: string; radius?: number;
};
export function IconTile(props: IconTileProps) {
  return <IconTileMemo {...props} gen={themeGen()} />;
}
const IconTileMemo = React.memo(function IconTileInner({ name, size = 44, iconSize = 22, bg = C.surfaceMuted, color = C.neutralIcon, radius }: IconTileProps & { gen: string }) {
  return (
    <View style={{ width: size, height: size, borderRadius: radius ?? 12, backgroundColor: bg, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
      <Icon name={name} size={iconSize} color={color} />
    </View>
  );
});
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
  // Disabled gradient stops are theme colours: memoize on the colour
  // value so the array identity is stable across re-renders (and
  // refreshes on a theme flip, when C.card2 changes).
  const offColors = useMemo(() => [C.card2, C.card2] as const, [C.card2]);
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} accessibilityState={{ disabled: !!(disabled || loading) }}
      disabled={disabled || loading} onPress={onPress}
      style={({ pressed }) => (off ? styles.primaryPressableOff : pressed ? styles.primaryPressablePressed : styles.primaryPressable)}>
      {/* Disabled = solid neutral charcoal with AA muted text (never
          washed-out lime at 45% opacity, which failed contrast). */}
      <LinearGradient colors={off ? offColors : danger ? GRAD_DANGER : GRAD} start={GRAD_START} end={GRAD_END} style={[styles.primary, small ? styles.primarySmall : null, off ? styles.primaryOff : null, loading ? { justifyContent: 'center' } : null]}>
        {loading ? <ActivityIndicator color={C.onPrimary} /> : small ? (
          <>
            {icon ? <Icon name={icon} size={17} color={off ? C.muted : C.onPrimary} /> : null}
            <Text style={[styles.primaryText, styles.primaryTextSmall, off ? styles.primaryTextOff : null]} numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
          </>
        ) : (
          /* Balanced 3-slot row: left icon (or 28px spacer) / centred
             title / black arrow orb pinned right via space-between. */
          <>
            <View style={styles.primaryLeftSlot}>
              {icon ? <Icon name={icon} size={20} color={off ? C.muted : C.onPrimary} /> : null}
            </View>
            <Text style={[styles.primaryText, styles.primaryTextFlex, off ? styles.primaryTextOff : null]} numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
            <View style={[styles.primaryOrb, off ? styles.primaryOrbOff : null]}>
              <Icon name="arrowUpRight" size={17} color={off ? C.muted : danger ? C.ng : C.lime} />
            </View>
          </>
        )}
      </LinearGradient>
    </Pressable>
  );
}
export function GhostButton({ title, onPress, icon, danger, size = 'default', disabled }: { title: string; onPress: () => void; icon?: IconName; danger?: boolean; size?: ButtonSize; disabled?: boolean }) {
  const small = size === 'small';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} onPress={onPress}
      disabled={disabled} accessibilityState={{ disabled: !!disabled }}
      style={({ pressed }) => [styles.ghost, small ? styles.ghostSmall : null, danger ? styles.ghostDanger : null, pressed ? styles.ghostPressed : styles.ghostUnpressed, disabled ? { opacity: 0.45 } : null]}>
      {icon ? <Icon name={icon} size={small ? 16 : 19} color={danger ? C.ng : C.neutralIcon} /> : null}
      <Text style={[styles.ghostText, small ? styles.ghostTextSmall : null, danger ? styles.ghostTextDanger : null]} numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.8}>{title}</Text>
    </Pressable>
  );
}
export function Field({ label, error, ...props }: any) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.fieldWrap}>
      <Text style={styles.label}>{label}</Text>
      <TextInput placeholderTextColor={C.muted} accessibilityLabel={label}
        onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
        onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
        style={[styles.input, focused ? styles.inputFocused : null, error ? styles.inputError : null,
          props.multiline ? styles.inputMultiline : null, WEB_NO_OUTLINE]} {...props} />
      {error ? <Text style={styles.error} accessibilityLiveRegion="polite">{error}</Text> : null}
    </View>
  );
}
/**
 * Password input with the eye toggle INSIDE the field (right side) and
 * optional visible rules underneath (live met/unmet, icon + text).
 */
export function PasswordField({ label, rules, hint, ...props }: { label: string; rules?: PasswordRule[]; hint?: string } & Record<string, any>) {
  const t = useT();
  const [show, setShow] = useState(false);
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.fieldWrap}>
      <Text style={styles.label}>{label}</Text>
      <View>
        <TextInput placeholderTextColor={C.muted} accessibilityLabel={label}
          secureTextEntry={!show} autoCapitalize="none" autoCorrect={false}
          onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
          onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
          style={[styles.input, focused ? styles.inputFocused : null, styles.inputPassword, WEB_NO_OUTLINE]} {...props} />
        <Pressable accessibilityRole="button"
          accessibilityLabel={show ? t('ui.hideField', { label }) : t('ui.showField', { label })}
          accessibilityState={{ selected: show }}
          onPress={() => setShow(!show)} hitSlop={8}
          style={({ pressed }) => (pressed ? styles.eyeBtnPressed : styles.eyeBtn)}>
          <Icon name={show ? 'eyeOff' : 'eye'} size={21} color={show ? C.text : C.muted} />
        </Pressable>
      </View>
      {hint ? <Text style={styles.passwordHint}>{hint}</Text> : null}
      {rules?.length ? (
        <View style={styles.rulesWrap} accessibilityLabel={t('ui.passwordRules')}>
          {rules.map((r) => (
            <View key={r.id} style={styles.ruleRow}>
              <Icon name={r.met ? 'checkCircle' : 'circle'} size={15} color={r.met ? C.ok : C.faint} />
              <Text style={r.met ? styles.ruleTextMet : styles.ruleText}>{r.label}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

/** Amber badge marking a manually typed barcode (audit-visible). */
export function ManualBadge() {
  return <ManualBadgeMemo gen={themeGen()} />;
}
const ManualBadgeMemo = React.memo(function ManualBadgeInner(_props: { gen: string }) {
  const t = useT();
  return (
    <View accessible accessibilityLabel={t('ui.manualA11y')} style={styles.manualBadge}>
      <Icon name="keyboard" size={12} color={C.amberDark} />
      <Text maxFontSizeMultiplier={1.3} style={styles.manualBadgeText}>{t('ui.manual')}</Text>
    </View>
  );
});

/** 1px tinted pill border so pills pop crisply on white Daylight cards
 * (and stay subtle on Obsidian). Mirrors statusBg semantics. */
function statusPillBorder(status: string | null | undefined, daylight: boolean): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return daylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)';
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return daylight ? '#FECACA' : 'rgba(255,122,112,0.28)';
    case 'UNDER_REVIEW': case 'PENDING': case 'SUBMITTED': case 'LINE_CLEARED': return daylight ? '#FCD34D' : 'rgba(251,191,36,0.28)';
    case 'QUEUED': case 'PENDING_SYNC': return daylight ? '#FDBA74' : 'rgba(251,146,60,0.28)';
    default: return daylight ? '#D5DBD3' : 'rgba(255,255,255,0.14)';
  }
}

export function StatusPill({ status }: { status?: string | null }) {
  return <StatusPillMemo status={status} gen={themeGen()} />;
}
/** Memoized: pills repeat down every list row; `status` is the only
 * real prop and `gen` covers theme/locale flips (see themeGen). The
 * useTheme subscription stays as the mode source for the palette
 * helpers, so a flip re-renders even if an ancestor bails out. */
const StatusPillMemo = React.memo(function StatusPillInner({ status }: { status?: string | null; gen: string }) {
  const { mode } = useTheme();
  const t = useT(); const lang = useLang();
  const col = statusColor(status, mode);
  const code = (status || '').trim().toUpperCase();
  const label = !code ? t('ui.statusUnknown')
    : code === 'OK' || code === 'NG' ? code
    : code === 'QUEUED' || code === 'PENDING_SYNC' ? t('ui.statusQueued')
    : code === 'LINE_CLEARED' ? t('changeover.lineClearOpen')
    : code === 'UNDER_REVIEW' ? t('ui.statusInReview')
    : code === 'NOT_CHECKED' ? t('ui.statusNotChecked')
    : ['DRAFT', 'PENDING', 'SUBMITTED', 'APPROVED', 'REJECTED', 'CLOSED']
        .includes(code) ? statusLabelI18n(lang, code)
    : statusLabel(status); // unknown enum: verbatim, never invented
  return (
    <View accessible accessibilityLabel={t('ui.statusA11y', { label })}
      style={[styles.pill, { backgroundColor: statusBg(status, mode), borderWidth: 1, borderColor: statusPillBorder(status, mode === 'daylight') }]}>
      <View style={[styles.dot, { backgroundColor: col }]} />
      <Text maxFontSizeMultiplier={1.25} style={[styles.pillText, { color: statusTextColor(status, mode) }]}>{label}</Text>
    </View>
  );
});
type ProgressRingProps = { done: number; total: number; size?: number; dark?: boolean };
export function ProgressRing(props: ProgressRingProps) {
  return <ProgressRingMemo {...props} gen={themeGen()} />;
}
const ProgressRingMemo = React.memo(function ProgressRingInner({ done, total, size = 118, dark }: ProgressRingProps & { gen: string }) {
  const t = useT();
  const r = (size - 16) / 2; const circ = 2 * Math.PI * r;
  const pct = total > 0 ? Math.min(1, done / total) : 0;
  return (
    <View accessible accessibilityLabel={t('ui.progressDone', { done, total })}
      style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <Svg width={size} height={size} style={styles.ringSvg}>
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
      <Text style={[styles.ringCount, dark ? styles.ringCountOnHero : null]}>
        {done}<Text style={[styles.ringTotal, dark ? styles.ringMutedOnHero : null]}>/{total}</Text>
      </Text>
      <Text style={[styles.ringCaption, dark ? styles.ringMutedOnHero : null]}>{t('ui.completed')}</Text>
    </View>
  );
});
export function ProgressBar({ done, total }: { done: number; total: number }) {
  return <ProgressBarMemo done={done} total={total} gen={themeGen()} />;
}
const ProgressBarMemo = React.memo(function ProgressBarInner({ done, total }: { done: number; total: number; gen: string }) {
  const t = useT();
  const pct = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return (
    <View accessible accessibilityLabel={t('ui.progressOf', { done, total })} style={styles.barTrack}>
      <View style={[styles.barFill, { width: `${pct}%` }]} />
    </View>
  );
});
export function Skeleton({ height = 84 }: { height?: number }) {
  const t = useT();
  const o = useRef(new Animated.Value(0.45)).current;
  useEffect(() => {
    const a = Animated.loop(Animated.sequence([
      Animated.timing(o, { toValue: 0.9, duration: 650, useNativeDriver: true }),
      Animated.timing(o, { toValue: 0.45, duration: 650, useNativeDriver: true }),
    ]));
    a.start(); return () => a.stop();
  }, [o]);
  return (
    <Animated.View accessible accessibilityLabel={t('ui.loading')} style={[styles.skeleton, { height, opacity: o }]}>
      <View style={[styles.skeletonBar, styles.skeletonBar55]} />
      <View style={[styles.skeletonBar, styles.skeletonBar80]} />
      <View style={[styles.skeletonBar, styles.skeletonBar38]} />
    </Animated.View>
  );
}
export function EmptyState({ icon = 'clipboard', title, hint, actionTitle, onAction, style }: {
  icon?: IconName; title: string; hint?: string; actionTitle?: string; onAction?: () => void; style?: ViewStyle;
}) {
  return (
    <View style={[styles.emptyWrap, style]}>
      <IconTile name={icon} size={68} iconSize={32} />
      <Text style={styles.emptyTitle}>{title}</Text>
      {hint ? <Text style={styles.emptyHint}>{hint}</Text> : null}
      {actionTitle && onAction ? <View style={styles.emptyAction}><PrimaryButton size="small" title={actionTitle} onPress={onAction} /></View> : null}
    </View>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const t = useT();
  return (
    <View accessible accessibilityLabel={t('ui.errorA11y', { message })} style={styles.errorBox}>
      <View style={styles.errorRow}>
        <Icon name="alertTriangle" size={20} color={C.ng} />
        <Text style={styles.errorText}>{message}</Text>
      </View>
      {onRetry ? <View style={styles.errorRetry}><GhostButton size="small" title={t('common.retry')} icon="sync" onPress={onRetry} /></View> : null}
    </View>
  );
}
export function OfflineBanner({ queued }: { queued: number }) {
  const t = useT();
  if (!queued) return null;
  return (
    <View style={styles.offline} accessible accessibilityLiveRegion="polite" accessibilityLabel={t('ui.offlinePending', { count: queued })}>
      <Icon name="wifiOff" size={17} color={C.amberDark} />
      <Text style={styles.offlineText}>
        {t('ui.offlinePending', { count: queued })}
      </Text>
    </View>
  );
}
export function ShieldLogo({ size = 64 }: { size?: number }) {
  return <ShieldLogoMemo size={size} gen={themeGen()} />;
}
const ShieldLogoMemo = React.memo(function ShieldLogoInner({ size = 64 }: { size?: number; gen: string }) {
  return (
    <LinearGradient colors={GRAD_HERO} start={GRAD_START} end={GRAD_END}
      style={{
        width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center',
        shadowColor: '#000000', shadowOpacity: 0.2, shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: 2,
      }}>
      <Icon name="shieldCheck" size={size * 0.54} color={C.onPrimary} />
    </LinearGradient>
  );
});
const makeStyles = () => StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  card: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, ...SHADOW,
  },
  sectionTitle: { fontFamily: FONT.heading, color: C.text, fontSize: 18, fontWeight: '700', letterSpacing: -0.3, lineHeight: 23, flexShrink: 1 },
  primary: {
    minHeight: 58, paddingVertical: 8, borderRadius: R.pill, alignItems: 'center', justifyContent: 'space-between',
    paddingHorizontal: 9, flexDirection: 'row', gap: 8,
  },
  primaryLeftSlot: { width: 28, alignItems: 'center', justifyContent: 'center', flexShrink: 0 },
  primaryTextFlex: { flex: 1, minWidth: 0 },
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
  primarySmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: R.pill, justifyContent: 'center' },
  ghostSmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: R.pill },
  label: { fontFamily: FONT.medium, color: C.muted, fontSize: 12, fontWeight: '500', marginBottom: 6, letterSpacing: 0.8, textTransform: 'uppercase', lineHeight: 16 },
  // Theme input surface: inputBg fill, 1px border, text on inputBg (AA both themes).
  input: {
    backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border, borderRadius: R.ctrl,
    color: C.text, fontFamily: FONT.body, fontSize: 16, paddingHorizontal: 16, minHeight: 56,
  },
  inputFocused: { borderColor: C.text, borderWidth: 1.5 },
  error: { color: C.ngDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 5 },
  pill: {
    flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start',
    flexShrink: 0, borderRadius: R.pill, paddingHorizontal: 7, paddingVertical: 2.5,
  },
  dot: { width: 7, height: 7, borderRadius: 4 },
  pillText: { fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.1, flexShrink: 0, includeFontPadding: false },
  barTrack: { height: 8, borderRadius: 4, backgroundColor: C.card2, overflow: 'hidden' },
  barFill: { height: 8, borderRadius: 4, backgroundColor: C.ok },
  skeleton: {
    backgroundColor: C.card, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
    padding: S.md, marginBottom: S.sm, justifyContent: 'center',
  },
  skeletonBar: { height: 12, borderRadius: 6, backgroundColor: C.card2 },
  offline: {
    backgroundColor: C.amberBg, borderBottomWidth: 1, borderColor: 'rgba(251,191,36,0.4)',
    paddingHorizontal: S.md, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', gap: 8,
  },
  offlineText: { color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, flex: 1 },
  // --- Hoisted from inline styles (exact same values; registered once
  // per theme/locale instead of a fresh object on every render) ---
  headerRow: { paddingHorizontal: S.md, paddingBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.sm },
  headerBack: {
    width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
    alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: 1,
  },
  headerBackPressed: {
    width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
    alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: 0.8,
  },
  headerTitleWrap: { flex: 1, minWidth: 0 },
  headerTitle: { fontFamily: FONT.heading, color: C.text, fontSize: 21, fontWeight: '700', letterSpacing: -0.4, lineHeight: 26 },
  headerSubtitle: { color: C.muted, fontSize: 13, lineHeight: 18, marginTop: 1 },
  stickyFooter: {
    paddingHorizontal: S.md, paddingTop: 12, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.bg,
  },
  keyboardRoot: { flex: 1, backgroundColor: C.bg },
  keyboardContent: { padding: S.md, paddingBottom: 40 },
  primaryPressable: {
    opacity: 1, transform: [{ scale: 1 }], shadowColor: '#000000', shadowOpacity: 0.18,
    shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: 2, borderRadius: R.pill,
  },
  primaryPressablePressed: {
    opacity: 0.92, transform: [{ scale: 0.985 }], shadowColor: '#000000', shadowOpacity: 0.18,
    shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: 2, borderRadius: R.pill,
  },
  primaryPressableOff: {
    opacity: 1, transform: [{ scale: 1 }], shadowColor: '#000000', shadowOpacity: 0,
    shadowRadius: 4, shadowOffset: { width: 0, height: 2 }, elevation: 0, borderRadius: R.pill,
  },
  primaryOff: { borderWidth: 1, borderColor: C.border },
  primaryTextSmall: { fontSize: 14 },
  primaryTextOff: { color: C.muted },
  primaryOrbOff: { backgroundColor: C.card2 },
  ghostPressed: { opacity: 0.75, backgroundColor: C.surfaceMuted },
  ghostUnpressed: { opacity: 1, backgroundColor: C.card },
  ghostTextSmall: { fontSize: 13.5 },
  ghostTextDanger: { color: C.ngDark },
  fieldWrap: { marginBottom: S.md },
  inputError: { borderColor: C.ng },
  inputMultiline: { minHeight: 84, paddingTop: 14, textAlignVertical: 'top' },
  inputPassword: { paddingRight: 56 },
  eyeBtn: {
    position: 'absolute', right: 6, top: 4, width: 48, height: 48, borderRadius: 12,
    alignItems: 'center', justifyContent: 'center', opacity: 1,
  },
  eyeBtnPressed: {
    position: 'absolute', right: 6, top: 4, width: 48, height: 48, borderRadius: 12,
    alignItems: 'center', justifyContent: 'center', opacity: 0.7,
  },
  passwordHint: { color: C.muted, fontSize: 12.5, marginTop: 5 },
  rulesWrap: { marginTop: 7, gap: 3 },
  ruleRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  ruleText: { color: C.muted, fontSize: 12.5, fontWeight: '600', flex: 1, lineHeight: 17 },
  ruleTextMet: { color: C.okDark, fontSize: 12.5, fontWeight: '700', flex: 1, lineHeight: 17 },
  manualBadge: {
    flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start',
    backgroundColor: C.amberBg, flexShrink: 0,
    borderRadius: R.pill, paddingHorizontal: 8, paddingVertical: 2,
  },
  manualBadgeText: {
    color: C.amberDark, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600',
    letterSpacing: 0.8, includeFontPadding: false,
  },
  ringSvg: { position: 'absolute', transform: [{ rotate: '-90deg' }] },
  ringCount: {
    color: C.text, fontSize: 26, fontFamily: FONT.heading, fontWeight: '700',
    letterSpacing: -0.5, fontVariant: ['tabular-nums'],
  },
  ringCountOnHero: { color: C.onPrimary },
  ringTotal: { color: C.muted, fontSize: 15 },
  ringCaption: { color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' },
  ringMutedOnHero: { color: 'rgba(18,20,18,0.68)' },
  skeletonBar55: { width: '55%' },
  skeletonBar80: { width: '80%', marginTop: 10 },
  skeletonBar38: { width: '38%', marginTop: 10 },
  emptyWrap: { alignItems: 'center', padding: S.lg },
  emptyTitle: {
    color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2,
    textAlign: 'center', marginTop: S.md, maxWidth: 340, lineHeight: 22,
  },
  emptyHint: { color: C.muted, textAlign: 'center', marginTop: 6, lineHeight: 20, maxWidth: 340 },
  emptyAction: { marginTop: S.md, alignSelf: 'center', width: '100%', minWidth: 180, maxWidth: 280 },
  errorBox: { backgroundColor: C.ngBg, borderRadius: R.card, padding: S.md, marginBottom: S.md },
  errorRow: { flexDirection: 'row', gap: S.sm, alignItems: 'flex-start' },
  errorText: { color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 },
  errorRetry: { marginTop: S.sm, alignSelf: 'flex-start' },
});
/** Theme-aware styles: built once per mode+locale and cached, so
 * StyleSheet.create never runs on an ordinary render — only on an
 * Obsidian/Daylight flip or en/hi/mr font swap. The get trap runs on
 * every styles.* access, so it compares the two cached strings
 * directly instead of allocating a `${mode}:${locale}` key per access. */
let styleCache: { mode: string; locale: string; sheet: ReturnType<typeof makeStyles> } | null = null;
const styles = new Proxy({} as ReturnType<typeof makeStyles>, {
  get: (_t, k) => {
    const mode = getActiveThemeMode();
    const locale = getActiveFontLocale();
    if (!styleCache || styleCache.mode !== mode || styleCache.locale !== locale) {
      styleCache = { mode, locale, sheet: makeStyles() };
    }
    return (styleCache.sheet as any)[k];
  },
});
