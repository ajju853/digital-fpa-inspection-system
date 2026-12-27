/** Screen 2 — Login (Obsidian Lime). Role is assigned by backend
 * (no self-select privilege). Auth logic unchanged. */
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { getBase } from '../src/lib/api';
import { ErrorBox } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH } from '../src/lib/password';
import { C, FONT, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { safeErrorMessage, serverDisplayLabel } from '../src/lib/validate';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { keyboardBehavior } from '../src/lib/layout';

const ON_WHITE_MUTED = C.onNestedMuted;
const INPUT_FILL = '#F1F2EF';
const INPUT_BORDER = '#E3E5E0';

const inputWrap = (focused: boolean) => ({
  flexDirection: 'row' as const, alignItems: 'center' as const, minHeight: 56,
  backgroundColor: INPUT_FILL, borderRadius: 999, paddingLeft: 18, paddingRight: 6,
  borderWidth: focused ? 2 : 1, borderColor: focused ? C.onNested : INPUT_BORDER,
});
const labelStyle = {
  color: ON_WHITE_MUTED, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' as const,
  letterSpacing: 1.2, marginBottom: 8, lineHeight: 16,
};
const inputStyle = { flex: 1, minWidth: 0, color: C.onNested, fontSize: 16, paddingVertical: 14, backgroundColor: 'transparent' as const };

export default function Login() {
  const { login } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [focus, setFocus] = useState<'user' | 'pw' | null>(null);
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
      <StatusBar style="light" />
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ flexGrow: 1, paddingTop: insets.top + 20, paddingHorizontal: 20, paddingBottom: S.lg }}>
        {/* Top row: lime shield squircle + SERVER pill */}
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <View accessible accessibilityLabel="Digital FPA Inspection logo"
            style={{ width: 52, height: 52, borderRadius: 16, backgroundColor: C.primary, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="shieldCheck" size={30} color={C.onPrimary} />
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')}
            style={({ pressed }) => ({
              flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 48,
              borderWidth: 1, borderColor: C.border, borderRadius: 999,
              paddingHorizontal: 14, opacity: pressed ? 0.65 : 1,
            })}>
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2 }}>SERVER</Text>
            <Icon name="chevronRight" size={15} color={C.muted} />
          </Pressable>
        </View>

        <Text accessibilityRole="header" style={{ color: C.text, fontSize: 38, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -1, marginTop: 28, lineHeight: 42 }}>
          Welcome{'\n'}back.
        </Text>
        <Text style={{ color: C.muted, fontSize: 14.5, marginTop: 10, lineHeight: 20 }}>
          Sign in — role loads from server.
        </Text>

        {/* White form card */}
        <View style={{
          backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, borderRadius: 28, paddingHorizontal: 20, paddingTop: 24, paddingBottom: 14, marginTop: 24,
          shadowColor: '#000', shadowOpacity: 0.22, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
        }}>
          {error ? <ErrorBox message={error} /> : null}
          <Text style={labelStyle}>USERNAME</Text>
          <View style={inputWrap(focus === 'user')}>
            <TextInput value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false}
              autoComplete="username" textContentType="username" placeholder="e.g. inspector01" placeholderTextColor={C.onNestedMuted}
              accessibilityLabel="Username" returnKeyType="next"
              onFocus={() => setFocus('user')} onBlur={() => setFocus(null)} style={inputStyle} />
          </View>

          <Text style={[labelStyle, { marginTop: 20 }]}>PASSWORD</Text>
          <View style={inputWrap(focus === 'pw')}>
            <TextInput value={password} onChangeText={setPassword} secureTextEntry={!showPw}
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
          <Text style={{ color: ON_WHITE_MUTED, fontSize: 12.5, lineHeight: 18, marginTop: 10 }}>
            {`Your account password is at least ${PASSWORD_MIN_LENGTH} characters. Tap the eye to show or hide it.`}
          </Text>

          {/* Lime Sign in with black arrow orb */}
          <Pressable accessibilityRole="button" accessibilityLabel="Sign in" accessibilityState={{ disabled: busy }}
            disabled={busy} onPress={submit}
            style={({ pressed }) => ({
              marginTop: 22, minHeight: 60, borderRadius: 999, backgroundColor: C.primary,
              flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
              paddingLeft: 22, paddingRight: 8, opacity: busy ? 0.6 : pressed ? 0.9 : 1,
              transform: [{ scale: pressed ? 0.988 : 1 }],
            })}>
            {busy ? <ActivityIndicator color={C.onPrimary} style={{ flex: 1 }} /> : (
              <>
                <Text style={{ color: C.onPrimary, fontSize: 17, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.2 }}>Sign in</Text>
                <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
                  <Icon name="arrowRight" size={21} color={C.lime} />
                </View>
              </>
            )}
          </Pressable>

          <Pressable accessibilityRole="button" accessibilityLabel="Forgot password" onPress={() => router.push('/forgot-password')}
            style={({ pressed }) => ({ alignItems: 'center', justifyContent: 'center', minHeight: 48, marginTop: 4, paddingHorizontal: S.md, alignSelf: 'center', opacity: pressed ? 0.65 : 1 })}>
            <Text style={{ color: C.onNested, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600' }}>Forgot password?</Text>
          </Pressable>
        </View>

        {/* Server settings — real configured base URL */}
        <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')}
          style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 48, marginTop: 18, paddingHorizontal: 4, alignSelf: 'flex-start', maxWidth: '100%', opacity: pressed ? 0.65 : 1 })}>
          <Icon name="settings" size={18} color={C.neutralIcon} />
          <Text numberOfLines={1} ellipsizeMode="middle" style={{ color: C.muted, fontSize: 13.5, flexShrink: 1 }}>
            Server settings{serverBase ? ` · ${serverDisplayLabel(serverBase)}` : ''}
          </Text>
        </Pressable>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
