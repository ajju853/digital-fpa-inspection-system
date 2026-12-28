/** Screen 2 — Login (Obsidian Lime). Role is assigned by backend
 * (no self-select privilege). Auth logic unchanged. */
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import Svg, { Circle, Defs, RadialGradient, Stop } from 'react-native-svg';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { getBase } from '../src/lib/api';
import { ErrorBox } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH } from '../src/lib/password';
import { C, FONT, GRAD_HERO, S } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';
import { Icon } from '../src/components/icons';
import { safeErrorMessage, serverDisplayLabel } from '../src/lib/validate';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { keyboardBehavior } from '../src/lib/layout';

const ON_WHITE_MUTED = C.onNestedMuted;
const INPUT_FILL = '#F1F2EF';
const INPUT_BORDER = '#E2E5DF';

const inputWrap = (focused: boolean) => ({
  flexDirection: 'row' as const, alignItems: 'center' as const, minHeight: 52,
  backgroundColor: focused ? '#FFFFFF' : INPUT_FILL, borderRadius: 14, paddingLeft: 14, paddingRight: 6, gap: 10,
  // Constant borderWidth + static elevation: toggling either on focus
  // recreates the Android layer and can dismiss the keyboard (Expo Go).
  borderWidth: 1.5, borderColor: focused ? '#121412' : INPUT_BORDER, elevation: 0,
  ...(focused && Platform.OS !== 'android' ? { shadowColor: '#DCFF00', shadowOpacity: 0.34, shadowRadius: 6, shadowOffset: { width: 0, height: 0 } } : {}),
});
const labelStyle = {
  color: ON_WHITE_MUTED, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' as const,
  letterSpacing: 1.2, marginBottom: 8, lineHeight: 16,
};
const inputStyle = { flex: 1, minWidth: 0, color: C.onNested, fontSize: 16, paddingVertical: 14, backgroundColor: 'transparent' as const, ...(Platform.OS === 'web' ? { outlineStyle: 'none' as const } : {}) };

/** Soft radial lime glow — fades to transparent, no sharp circle edge. */
function SoftGlow({ id, size, peakOpacity, style }: {
  id: string; size: number; peakOpacity: number; style: object;
}) {
  return (
    <Svg width={size} height={size} style={[{ position: 'absolute' }, style]}>
      <Defs>
        <RadialGradient id={id} cx="50%" cy="50%" r="50%">
          <Stop offset="0%" stopColor="#DCFF00" stopOpacity={peakOpacity} />
          <Stop offset="55%" stopColor="#DCFF00" stopOpacity={peakOpacity * 0.45} />
          <Stop offset="100%" stopColor="#DCFF00" stopOpacity={0} />
        </RadialGradient>
      </Defs>
      <Circle cx={size / 2} cy={size / 2} r={size / 2} fill={`url(#${id})`} />
    </Svg>
  );
}

/** Faint dot matrix for the top-right architectural depth (pure SVG). */
function DotGrid({ color }: { color: string }) {
  const dots = [];
  for (let row = 0; row < 6; row++) {
    for (let col = 0; col < 8; col++) {
      dots.push(<Circle key={`${row}-${col}`} cx={8 + col * 18} cy={8 + row * 18} r={1.6} fill={color} />);
    }
  }
  return (
    <Svg width={150} height={110} style={{ position: 'absolute', top: 0, right: 0 }}>
      {dots}
    </Svg>
  );
}

/** Decorative backdrop, memoized so focus/typing re-renders never
 * repaint the radial-gradient SVGs + dot grid (Android keyboard jank). */
const LoginBackdrop = React.memo(function LoginBackdrop({ isDaylight }: { isDaylight: boolean }) {
  return (
    <View pointerEvents="none" style={[StyleSheet.absoluteFill, { overflow: 'hidden' }]}>
      <SoftGlow id="loginGlowTop" size={340} peakOpacity={isDaylight ? 0.12 : 0.06}
        style={{ top: -140, right: -120 }} />
      <SoftGlow id="loginGlowBottom" size={320} peakOpacity={isDaylight ? 0.09 : 0.065}
        style={{ bottom: -160, left: -140 }} />
      <View style={{
        position: 'absolute', top: -70, right: -60, width: 230, height: 230, borderRadius: 115,
        borderWidth: 1.5, borderColor: isDaylight ? 'rgba(163,200,0,0.16)' : 'rgba(220,255,0,0.06)',
      }} />
      <DotGrid color={isDaylight ? 'rgba(18,20,18,0.10)' : 'rgba(255,255,255,0.08)'} />
    </View>
  );
});

export default function Login() {
  const { login } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const { isDaylight } = useTheme();
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [focus, setFocus] = useState<'user' | 'pw' | null>(null);
  const pwRef = useRef<TextInput>(null);
  const [serverBase, setServerBase] = useState('');
  useEffect(() => { getBase().then(setServerBase).catch(() => {}); }, []);
  const submit = async () => {
    if (busy) return;
    if (!username.trim()) return setError('Username is required.');
    if (!password) return setError('Password is required.');
    setBusy(true); setError('');
    try {
      const me = await login(username.trim(), password);
      if (me.userSwitchWarning) {
        // FPA-QA-007: previous user's work was quarantined, not wiped.
        // Surface it before entering the new session.
        showAlert('Previous user work preserved', me.userSwitchWarning, [
          { text: 'Continue', onPress: () => router.replace('/(tabs)') },
        ]);
      } else {
        router.replace('/(tabs)');
      }
    } catch (e: any) {
      setError(e?.status === 401 ? 'Invalid username or password.' : safeErrorMessage(e, 'Login failed. Check server URL in Settings.'));
    }
    finally { setBusy(false); }
  };
  return (
    <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1, backgroundColor: C.bg }}>
      <StatusBar style={isDaylight ? 'dark' : 'light'} />
      {/* Architectural depth: ambient lime glows + orbital ring + dot grid.
          overflow hidden clips the off-canvas glows — without it they
          widened the document by 120pt on web (horizontal scroll). */}
      <LoginBackdrop isDaylight={isDaylight} />
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ flexGrow: 1, paddingTop: insets.top + 20, paddingHorizontal: 20, paddingBottom: S.lg }}>
        {/* Brand header: lime squircle + wordmark, elevated SERVER pill */}
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 11, flexShrink: 1 }}>
            <View accessible accessibilityLabel="Digital FPA Inspection logo"
              style={{
                width: 46, height: 46, borderRadius: 14, backgroundColor: C.primary, alignItems: 'center', justifyContent: 'center',
                shadowColor: '#000', shadowOpacity: 0.18, shadowRadius: 6, shadowOffset: { width: 0, height: 3 }, elevation: 3,
              }}>
              <Icon name="shieldCheck" size={27} color={C.onPrimary} />
            </View>
            <View>
              <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 16 }}>Digital FPA</Text>
              <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 9, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8, lineHeight: 12 }}>QUALITY SYSTEM</Text>
            </View>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="Server settings" hitSlop={6} onPress={() => router.push('/settings')}
            style={({ pressed }) => ({
              flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 36, flexShrink: 0,
              backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999,
              paddingHorizontal: 12, opacity: pressed ? 0.65 : 1,
              shadowColor: '#000', shadowOpacity: 0.10, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
            })}>
            <Icon name="server" size={15} color={C.muted} />
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 1.2 }}>SERVER</Text>
            <Icon name="chevronRight" size={15} color={C.muted} />
          </Pressable>
        </View>

        <Text accessibilityRole="header" style={{ color: C.text, fontSize: 38, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -1.2, marginTop: 28, lineHeight: 42 }}>
          Welcome{'\n'}back<Text style={{ color: isDaylight ? '#84CC16' : C.lime }}>.</Text>
        </Text>
        <Text style={{ color: C.muted, fontSize: 14.5, marginTop: 10, lineHeight: 20 }}>
          Sign in — role loads automatically from server.
        </Text>

        {/* White form card */}
        <View style={{
          backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, borderRadius: 26, paddingHorizontal: 20, paddingTop: 24, paddingBottom: 14, marginTop: 24,
          shadowColor: '#000', shadowOpacity: 0.22, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
        }}>
          {error ? <ErrorBox message={error} /> : null}
          <Text style={labelStyle}>USERNAME</Text>
          <View style={inputWrap(focus === 'user')}>
            <Icon name="profile" size={20} color={focus === 'user' ? C.onNested : C.onNestedMuted} />
            <TextInput value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false}
              autoComplete="username" textContentType="username" placeholder="e.g. inspector01" placeholderTextColor={C.onNestedMuted}
              accessibilityLabel="Username" returnKeyType="next" blurOnSubmit={false}
              onSubmitEditing={() => pwRef.current?.focus()}
              onFocus={() => setFocus('user')} onBlur={() => setFocus(null)} style={inputStyle} />
          </View>

          <Text style={[labelStyle, { marginTop: 20 }]}>PASSWORD</Text>
          <View style={inputWrap(focus === 'pw')}>
            <Icon name="lock" size={20} color={focus === 'pw' ? C.onNested : C.onNestedMuted} />
            <TextInput ref={pwRef} value={password} onChangeText={setPassword} secureTextEntry={!showPw}
              autoCapitalize="none" autoCorrect={false} autoComplete="password" textContentType="password"
              placeholder="••••••••" placeholderTextColor={C.onNestedMuted} accessibilityLabel="Password"
              returnKeyType="go" onSubmitEditing={submit}
              onFocus={() => setFocus('pw')} onBlur={() => setFocus(null)} style={inputStyle} />
            <Pressable accessibilityRole="button" accessibilityLabel={showPw ? 'Hide password' : 'Show password'}
              accessibilityState={{ selected: showPw }} onPress={() => setShowPw(!showPw)} hitSlop={4}
              style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
              <Icon name={showPw ? 'eyeOff' : 'eye'} size={22} color={showPw ? C.onNested : C.onNestedMuted} />
            </Pressable>
          </View>
          <View style={{
            flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 12,
            backgroundColor: '#F2F7E4', borderWidth: 1,
            borderColor: '#DCE8BC', borderRadius: 12,
            paddingHorizontal: 12, paddingVertical: 9,
          }}>
            <Icon name="info" size={16} color="#3F6212" />
            <Text style={{ color: ON_WHITE_MUTED, fontSize: 12.5, lineHeight: 17, flexShrink: 1 }}>
              {`Min ${PASSWORD_MIN_LENGTH} characters · tap eye to view`}
            </Text>
          </View>

          {/* Lime Sign in gradient with black arrow orb */}
          <Pressable accessibilityRole="button" accessibilityLabel="Sign in" accessibilityState={{ disabled: busy }}
            disabled={busy} onPress={submit}
            style={({ pressed }) => ({
              marginTop: 22, borderRadius: 999, overflow: 'hidden',
              opacity: busy ? 0.6 : pressed ? 0.9 : 1,
              transform: [{ scale: pressed ? 0.988 : 1 }],
            })}>
            <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
              style={{
                minHeight: 54, borderRadius: 999, flexDirection: 'row', alignItems: 'center',
                justifyContent: 'space-between', paddingLeft: 22, paddingRight: 8,
              }}>
              {busy ? <ActivityIndicator color={C.onPrimary} style={{ flex: 1 }} /> : (
                <>
                  <Text style={{ color: C.onPrimary, fontSize: 17, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.2 }}>Sign in</Text>
                  <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
                    <Icon name="arrowRight" size={21} color={C.white} />
                  </View>
                </>
              )}
            </LinearGradient>
          </Pressable>

          <View style={{ height: 1, backgroundColor: INPUT_BORDER, marginTop: 16 }} />
          <Pressable accessibilityRole="button" accessibilityLabel="Forgot password" onPress={() => router.push('/forgot-password')}
            style={({ pressed }) => ({ alignItems: 'center', justifyContent: 'center', minHeight: 48, paddingHorizontal: S.md, alignSelf: 'center', opacity: pressed ? 0.65 : 1 })}>
            <Text style={{ color: C.onNested, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600' }}>Forgot password?</Text>
          </Pressable>
        </View>

        {/* Honest trust footer: real configured server, no fake status dot */}
        <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')}
          style={({ pressed }) => ({
            flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 48, marginTop: 18,
            alignSelf: 'center', maxWidth: '100%', backgroundColor: C.card,
            borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 16,
            opacity: pressed ? 0.65 : 1,
          })}>
          <Icon name="settings" size={16} color={C.neutralIcon} />
          <Text numberOfLines={1} ellipsizeMode="middle" style={{ color: C.muted, fontSize: 13, fontFamily: FONT.mono, flexShrink: 1 }}>
            {serverBase ? serverDisplayLabel(serverBase) : 'Server settings'}
          </Text>
        </Pressable>
        <Text style={{ color: C.muted, fontSize: 11.5, textAlign: 'center', marginTop: 10 }}>
          Offline ready · Encrypted vault · v1.0
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
