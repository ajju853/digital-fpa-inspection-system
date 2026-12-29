/** Screen 2 — Login (Standard Industrial Precision, Daylight + Obsidian).
 * Role is assigned by backend (no self-select privilege). Auth logic
 * unchanged. Android-hardened: constant input borderWidth, no dynamic
 * elevation on focus, web-only outlineStyle, memoized SVG backdrop,
 * explicit lineHeight + includeFontPadding:false on every Text so
 * bundled Inter/JetBrains glyphs ("Sign in" g, "SERVER" E) never clip,
 * and bottom padding from safe-area insets so the footer clears the
 * Android 3-button navigation bar. */
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import Svg, { Defs, G, Line, Mask, RadialGradient, Rect, Stop } from 'react-native-svg';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { getBase } from '../src/lib/api';
import { ErrorBox } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH } from '../src/lib/password';
import { C, FONT } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';
import { Icon } from '../src/components/icons';
import { safeErrorMessage, serverDisplayLabel } from '../src/lib/validate';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { keyboardBehavior, useLayout } from '../src/lib/layout';

/** Theme-native machined surfaces. Obsidian card is true dark
 * (#181B18), never the old glaring white slab. */
const SURFACE = {
  daylight: {
    card: '#FFFFFF', cardBorder: '#D5DBD3', stripBorder: '#E9ECE7',
    inputIdleBg: '#F2F4F0', inputIdleBorder: '#E0E5DD',
    inputFocusBg: '#FFFFFF', inputFocusBorder: '#121412',
    inputText: '#121412', inputMuted: '#555C55', placeholder: '#555C55',
    label: '#555C55', meta: '#555C55', footerBorder: '#E1E6DE',
    chipBg: '#F2F4F0', chipText: '#555C55',
  },
  obsidian: {
    card: '#181B18', cardBorder: '#2A2F2A', stripBorder: '#252A25',
    inputIdleBg: '#101210', inputIdleBorder: '#2A2F2A',
    inputFocusBg: '#101210', inputFocusBorder: '#DCFF00',
    inputText: '#F4F6F2', inputMuted: '#8A938A', placeholder: '#7A837A',
    label: '#8A938A', meta: '#8A938A', footerBorder: '#222622',
    chipBg: '#101210', chipText: '#8A938A',
  },
} as const;

const inputWrap = (focused: boolean, isDaylight: boolean) => {
  const t = isDaylight ? SURFACE.daylight : SURFACE.obsidian;
  return {
    flexDirection: 'row' as const, alignItems: 'center' as const, minHeight: 48,
    backgroundColor: focused ? t.inputFocusBg : t.inputIdleBg,
    borderRadius: 10, paddingLeft: 12, paddingRight: 4, gap: 10,
    // Constant borderWidth + static elevation: toggling either on focus
    // recreates the Android layer and can dismiss the keyboard (Expo Go).
    borderWidth: 1.5, borderColor: focused ? t.inputFocusBorder : t.inputIdleBorder, elevation: 0,
    ...(focused && Platform.OS !== 'android'
      ? { shadowColor: '#DCFF00', shadowOpacity: 0.34, shadowRadius: 6, shadowOffset: { width: 0, height: 0 } }
      : {}),
  };
};

/** Decorative CAD drafting grid + faint lime wash, memoized so
 * focus/typing re-renders never repaint the SVG (Android keyboard). */
const LoginBackdrop = React.memo(function LoginBackdrop({ isDaylight }: { isDaylight: boolean }) {
  const grid = isDaylight ? 'rgba(18,20,18,0.07)' : 'rgba(244,246,242,0.05)';
  const lines = [];
  for (let i = 0; i <= 10; i++) {
    lines.push(<Line key={`v${i}`} x1={i * 22} y1={0} x2={i * 22} y2={176} stroke={grid} strokeWidth={1} />);
  }
  for (let i = 0; i <= 8; i++) {
    lines.push(<Line key={`h${i}`} x1={0} y1={i * 22} x2={220} y2={i * 22} stroke={grid} strokeWidth={1} />);
  }
  return (
    <View pointerEvents="none" style={[StyleSheet.absoluteFill, { overflow: 'hidden' }]}>
      <Svg width={260} height={260} style={{ position: 'absolute', top: -90, right: -80 }}>
        <Defs>
          <RadialGradient id="loginWash" cx="50%" cy="50%" r="50%">
            <Stop offset="0%" stopColor="#DCFF00" stopOpacity={isDaylight ? 0.10 : 0.05} />
            <Stop offset="100%" stopColor="#DCFF00" stopOpacity={0} />
          </RadialGradient>
        </Defs>
        <Rect x={0} y={0} width={260} height={260} fill="url(#loginWash)" />
      </Svg>
      <Svg width={220} height={176} style={{ position: 'absolute', top: 0, right: 0 }}>
        <Defs>
          <RadialGradient id="loginGridFade" cx="100%" cy="0%" r="85%">
            <Stop offset="0%" stopColor="#FFFFFF" stopOpacity={0.9} />
            <Stop offset="55%" stopColor="#FFFFFF" stopOpacity={0.35} />
            <Stop offset="100%" stopColor="#000000" stopOpacity={0} />
          </RadialGradient>
          <Mask id="loginGridMask">
            <Rect x={0} y={0} width={220} height={176} fill="url(#loginGridFade)" />
          </Mask>
        </Defs>
        <G mask="url(#loginGridMask)">{lines}</G>
      </Svg>
    </View>
  );
});

export default function Login() {
  const { login, t } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const { isDaylight } = useTheme();
  const { isNarrow } = useLayout();
  const surf = isDaylight ? SURFACE.daylight : SURFACE.obsidian;
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [focus, setFocus] = useState<'user' | 'pw' | null>(null);
  const pwRef = useRef<TextInput>(null);
  const [serverBase, setServerBase] = useState('');
  useEffect(() => { getBase().then(setServerBase).catch(() => {}); }, []);
  const submit = async () => {
    if (busy) return;
    if (!username.trim()) return setError(t('login.usernameRequired'));
    if (!password) return setError(t('login.passwordRequired'));
    setBusy(true); setError('');
    try {
      const me = await login(username.trim(), password);
      if (me.userSwitchWarning) {
        // FPA-QA-007: previous user's work was quarantined, not wiped.
        // Surface it before entering the new session.
        showAlert(t('login.prevUserTitle'), me.userSwitchWarning, [
          { text: t('common.continue'), onPress: () => router.replace('/(tabs)') },
        ]);
      } else {
        router.replace('/(tabs)');
      }
    } catch (e: any) {
      setError(e?.status === 401 ? t('login.invalidCredentials') : safeErrorMessage(e, t('login.failed')));
    }
    finally { setBusy(false); }
  };
  const labelStyle = {
    color: surf.label, fontSize: 10, fontFamily: FONT.monoSemibold,
    letterSpacing: 1.0, marginBottom: 8, lineHeight: 14, includeFontPadding: false,
  };
  const inputStyle = {
    flex: 1, minWidth: 0, color: surf.inputText, fontSize: 16, lineHeight: 22,
    includeFontPadding: false, textAlignVertical: 'center' as const,
    paddingVertical: 12, backgroundColor: 'transparent' as const,
    ...(Platform.OS === 'web' ? { outlineStyle: 'none' as const } : {}),
  };
  return (
    <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1, backgroundColor: C.bg }}>
      <StatusBar style={isDaylight ? 'dark' : 'light'} />
      <LoginBackdrop isDaylight={isDaylight} />
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          flexGrow: 1, paddingTop: insets.top + 16, paddingHorizontal: 18,
          paddingBottom: Math.max(insets.bottom, 16) + 12,
        }}>
        {/* Brand header: machined lime squircle + wordmark, SERVER button */}
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, flexShrink: 1 }}>
            <View accessible accessibilityLabel={t('shared.logoA11y')}
              style={{
                width: 38, height: 38, borderRadius: 10, backgroundColor: '#DCFF00',
                borderWidth: 1, borderColor: 'rgba(18,20,18,0.12)',
                alignItems: 'center', justifyContent: 'center',
              }}>
              <Icon name="shieldCheck" size={22} color="#121412" />
            </View>
            <View>
              <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 13, fontFamily: FONT.heading, lineHeight: 18, includeFontPadding: false }}>Digital FPA</Text>
              <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 9, fontFamily: FONT.monoSemibold, letterSpacing: 0.9, lineHeight: 12, includeFontPadding: false }}>{t('login.qualitySystem')}</Text>
            </View>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={t('login.serverSettings')} hitSlop={7} onPress={() => router.push('/settings')}
            style={({ pressed }) => ({
              flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 34, flexShrink: 0,
              backgroundColor: surf.card, borderWidth: 1, borderColor: surf.cardBorder, borderRadius: 8,
              paddingHorizontal: 10, opacity: pressed ? 0.65 : 1,
            })}>
            <Icon name="server" size={14} color={C.muted} />
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 11, fontFamily: FONT.monoSemibold, letterSpacing: 1.0, lineHeight: 16, paddingVertical: 2, includeFontPadding: false }}>{t('login.server')}</Text>
            <Icon name="chevronRight" size={14} color={C.muted} />
          </Pressable>
        </View>

        {/* Hero + card optically centered on tall phones, compact on short */}
        <View style={{ flex: 1, justifyContent: 'center', paddingVertical: 20 }}>
        {/* Hero: eyebrow + one-line headline + one-line subtitle */}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <View style={{ width: 12, height: 2, backgroundColor: isDaylight ? '#121412' : '#DCFF00' }} />
          <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 10, fontFamily: FONT.monoSemibold, letterSpacing: 1.1, lineHeight: 14, includeFontPadding: false }}>
            {t('login.eyebrow')}
          </Text>
        </View>
        <Text accessibilityRole="header" numberOfLines={1}
          style={{ color: C.text, fontSize: isNarrow ? 26 : 28, fontFamily: FONT.heading, letterSpacing: -0.7, marginTop: 8, lineHeight: 34, includeFontPadding: false }}>
          {t('login.welcomeBack')}<Text style={{ color: isDaylight ? '#65A30D' : '#DCFF00', lineHeight: 34, includeFontPadding: false }}>.</Text>
        </Text>
        <Text numberOfLines={1} style={{ color: C.muted, fontSize: 13.5, marginTop: 6, lineHeight: 19, includeFontPadding: false }}>
          {t('login.roleFromServer')}
        </Text>

        {/* Theme-native machined form card */}
        <View style={{
          backgroundColor: surf.card, borderWidth: 1, borderColor: surf.cardBorder, borderRadius: 14,
          paddingHorizontal: 16, paddingTop: 14, paddingBottom: 16, marginTop: 20,
          ...(isDaylight
            ? { shadowColor: '#000', shadowOpacity: 0.08, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2 }
            : {}),
        }}>
          <View style={{
            flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
            borderBottomWidth: 1, borderBottomColor: surf.stripBorder, paddingBottom: 10, marginBottom: 14,
          }}>
            <Text maxFontSizeMultiplier={1.3} style={{ color: surf.meta, fontSize: 9.5, fontFamily: FONT.monoSemibold, letterSpacing: 0.9, lineHeight: 13, includeFontPadding: false }}>{t('login.shiftAccess')}</Text>
            <Text maxFontSizeMultiplier={1.3} style={{ color: surf.meta, fontSize: 9.5, fontFamily: FONT.monoSemibold, letterSpacing: 0.9, lineHeight: 13, includeFontPadding: false }}>{t('login.offlineVault')}</Text>
          </View>
          {error ? <ErrorBox message={error} /> : null}
          <Text style={labelStyle}>{t('login.usernameLabel')}</Text>
          <View style={inputWrap(focus === 'user', isDaylight)}>
            <Icon name="profile" size={19} color={focus === 'user' ? (isDaylight ? '#121412' : '#DCFF00') : surf.inputMuted} />
            <TextInput value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false}
              autoComplete="username" textContentType="username" placeholder={t('login.usernamePlaceholder')} placeholderTextColor={surf.placeholder}
              accessibilityLabel={t('login.username')} returnKeyType="next" blurOnSubmit={false}
              onSubmitEditing={() => pwRef.current?.focus()}
              onFocus={() => setFocus('user')} onBlur={() => setFocus(null)} style={inputStyle} />
            {focus === 'user' ? (
              <View pointerEvents="none" style={{
                backgroundColor: surf.chipBg, borderWidth: 1, borderColor: surf.cardBorder,
                borderRadius: 5, paddingHorizontal: 6, paddingVertical: 2, marginRight: 4, flexShrink: 0,
              }}>
                <Text maxFontSizeMultiplier={1.3} style={{ color: surf.chipText, fontSize: 9, fontFamily: FONT.monoSemibold, letterSpacing: 0.6, lineHeight: 12, includeFontPadding: false }}>{t('login.nextHint')}</Text>
              </View>
            ) : null}
          </View>

          <Text style={[labelStyle, { marginTop: 16 }]}>{t('login.passwordLabel')}</Text>
          <View style={inputWrap(focus === 'pw', isDaylight)}>
            <Icon name="lock" size={19} color={focus === 'pw' ? (isDaylight ? '#121412' : '#DCFF00') : surf.inputMuted} />
            <TextInput ref={pwRef} value={password} onChangeText={setPassword} secureTextEntry={!showPw}
              autoCapitalize="none" autoCorrect={false} autoComplete="password" textContentType="password"
              placeholder="••••••••" placeholderTextColor={surf.placeholder} accessibilityLabel={t('login.password')}
              returnKeyType="go" onSubmitEditing={submit}
              onFocus={() => setFocus('pw')} onBlur={() => setFocus(null)} style={inputStyle} />
            <Pressable accessibilityRole="button" accessibilityLabel={showPw ? t('login.hidePassword') : t('login.showPassword')}
              accessibilityState={{ selected: showPw }} onPress={() => setShowPw(!showPw)} hitSlop={4}
              style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
              <Icon name={showPw ? 'eyeOff' : 'eye'} size={21} color={showPw ? (isDaylight ? '#121412' : '#DCFF00') : surf.inputMuted} />
            </Pressable>
          </View>

          {/* Compact inline row: password policy + forgot password */}
          <View style={{
            marginTop: 10, marginBottom: 16, flexDirection: 'row', alignItems: 'center',
            justifyContent: 'space-between', gap: 10,
          }}>
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 12, lineHeight: 16, includeFontPadding: false, flexShrink: 1 }}>
              {t('shared.minChars', { min: PASSWORD_MIN_LENGTH })}
            </Text>
            <Pressable accessibilityRole="button" accessibilityLabel={t('login.forgotPassword')} hitSlop={6}
              onPress={() => router.push('/forgot-password')}
              style={({ pressed }) => ({ minHeight: 40, justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.65 : 1 })}>
              <Text maxFontSizeMultiplier={1.3} style={{ color: isDaylight ? '#121412' : C.text, fontSize: 12.5, fontFamily: FONT.semibold, lineHeight: 18, includeFontPadding: false }}>
                {t('login.forgotPasswordQ')}
              </Text>
            </Pressable>
          </View>

          {/* Machined industrial CTA */}
          <Pressable accessibilityRole="button" accessibilityLabel={t('login.signIn')} accessibilityState={{ disabled: busy }}
            disabled={busy} onPress={submit}
            style={({ pressed }) => ({
              borderRadius: 10, minHeight: 50, backgroundColor: '#DCFF00',
              borderWidth: 1, borderColor: '#BFE300',
              flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
              paddingLeft: 16, paddingRight: 7,
              opacity: busy ? 0.6 : pressed ? 0.9 : 1,
            })}>
            {busy ? <ActivityIndicator color="#121412" style={{ flex: 1 }} /> : (
              <>
                <Text maxFontSizeMultiplier={1.3} style={{ color: '#121412', fontSize: 15.5, fontFamily: FONT.heading, lineHeight: 24, paddingVertical: 2, includeFontPadding: false }}>{t('login.signIn')}</Text>
                <View style={{ width: 36, height: 36, borderRadius: 7, backgroundColor: '#121412', alignItems: 'center', justifyContent: 'center' }}>
                  <Icon name="arrowRight" size={19} color="#DCFF00" />
                </View>
              </>
            )}
          </Pressable>
        </View>
        </View>

        {/* Quiet footer: real configured server + version, no fake dot */}
        <View style={{
          marginTop: 'auto', paddingTop: 16,
        }}>
          <View style={{
            borderTopWidth: 1, borderTopColor: surf.footerBorder, paddingTop: 12,
            flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10,
          }}>
            <Pressable accessibilityRole="button" accessibilityLabel={t('login.serverSettings')} hitSlop={8}
              onPress={() => router.push('/settings')}
              style={({ pressed }) => ({
                flexDirection: 'row', alignItems: 'center', gap: 7, flexShrink: 1, minHeight: 44,
                opacity: pressed ? 0.65 : 1,
              })}>
              <Icon name="settings" size={14} color={C.muted} />
              <Text numberOfLines={1} ellipsizeMode="middle" maxFontSizeMultiplier={1.3}
                style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.mono, lineHeight: 16, includeFontPadding: false, flexShrink: 1 }}>
                {serverBase ? serverDisplayLabel(serverBase) : t('login.serverSettings')}
              </Text>
            </Pressable>
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 11, fontFamily: FONT.mono, lineHeight: 15, includeFontPadding: false, flexShrink: 0 }}>
              v1.0 · IST
            </Text>
          </View>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
