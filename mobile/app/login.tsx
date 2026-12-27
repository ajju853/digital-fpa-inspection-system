/** Screen 2 — Login. Role is assigned by backend (no self-select privilege). */
import React, { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { ErrorBox } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH } from '../src/lib/password';
import { C, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { safeErrorMessage } from '../src/lib/validate';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

/** Faint dotted grid over the hero's top-right, as in the reference design. */
function DotGrid() {
  const cols = 9; const rows = 11;
  return (
    <View pointerEvents="none" style={{ position: 'absolute', top: 8, right: 6, opacity: 0.55 }}>
      {Array.from({ length: rows }).map((_, r) => (
        <View key={r} style={{ flexDirection: 'row', marginBottom: 15 }}>
          {Array.from({ length: cols }).map((_, c) => (
            <View key={c} style={{ width: 3.5, height: 3.5, borderRadius: 2, backgroundColor: 'rgba(125,190,255,0.5)', marginLeft: c ? 17 : 0 }} />
          ))}
        </View>
      ))}
    </View>
  );
}

const inputWrap = (focused: boolean) => ({
  flexDirection: 'row' as const, alignItems: 'center' as const, minHeight: 62,
  backgroundColor: '#FFFFFF', borderRadius: 16, paddingLeft: 18, paddingRight: 8,
  borderWidth: focused ? 2 : 1, borderColor: focused ? '#8FB8F2' : '#D3DEEC',
  shadowColor: '#0B5CE6', shadowOpacity: focused ? 0.14 : 0, shadowRadius: 10,
  shadowOffset: { width: 0, height: 0 }, elevation: focused ? 2 : 0,
});
const labelStyle = {
  color: '#33475F', fontSize: 13, fontWeight: '800' as const,
  letterSpacing: 1.1, marginBottom: 9, lineHeight: 17,
};
const inputStyle = { flex: 1, minWidth: 0, color: C.text, fontSize: 16.5, paddingVertical: 14, marginLeft: 14, backgroundColor: 'transparent' as const };
// Explicit size + flexShrink:0 so the leading icon can never collapse to
// zero width on Expo Web (Ajju's build showed empty space where the
// user/lock icons belong while eye/shield/gear rendered fine).
const leadingIconStyle = { width: 24, height: 24, flexShrink: 0, alignItems: 'center' as const, justifyContent: 'center' as const, zIndex: 2 };

export default function Login() {
  const { login } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [focus, setFocus] = useState<'user' | 'pw' | null>(null);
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
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, backgroundColor: '#EDF1F7' }}>
      <StatusBar style="light" />
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ flexGrow: 1, paddingBottom: S.lg }}>
        <LinearGradient colors={['#04101F', '#0A2A52', '#0B3B7A']} locations={[0, 0.55, 1]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
          style={{ paddingTop: insets.top + 40, paddingBottom: 76, paddingHorizontal: 26, borderBottomLeftRadius: 40, borderBottomRightRadius: 40, overflow: 'hidden' }}>
          <DotGrid />
          {/* Soft teal glow, bottom-left of the hero */}
          <View pointerEvents="none" style={{ position: 'absolute', left: -90, bottom: -70, width: 230, height: 230, borderRadius: 115, backgroundColor: 'rgba(13,148,136,0.15)' }} />
          <View style={{
            width: 84, height: 84, borderRadius: 24, alignItems: 'center', justifyContent: 'center',
            backgroundColor: 'rgba(37,99,235,0.16)', borderWidth: 1, borderColor: 'rgba(147,197,253,0.45)',
            shadowColor: '#2563EB', shadowOpacity: 0.55, shadowRadius: 22, shadowOffset: { width: 0, height: 6 }, elevation: 8,
          }}>
            <Icon name="shieldCheck" size={48} color="#38BDF8" strokeWidth={1.6} />
          </View>
          <Text style={{ color: '#fff', fontSize: 37, fontWeight: '700', letterSpacing: -0.7, marginTop: 30, lineHeight: 43 }}>Welcome back</Text>
          <View style={{ alignSelf: 'flex-start', backgroundColor: 'rgba(13,148,136,0.38)', borderRadius: 999, paddingHorizontal: 14, paddingVertical: 6, marginTop: 12 }}>
            <Text style={{ color: '#2DD4BF', fontSize: 13, fontWeight: '800', letterSpacing: 1.7 }}>DIGITAL FPA INSPECTION</Text>
          </View>
          <Text style={{ color: 'rgba(255,255,255,0.85)', fontSize: 16, marginTop: 16, lineHeight: 23, maxWidth: 330 }}>
            Sign in — your role (Inspector / QE / QM) loads automatically from the server.
          </Text>
        </LinearGradient>

        <View style={{ paddingHorizontal: 20, marginTop: -48 }}>
          <View style={{
            backgroundColor: '#FFFFFF', borderRadius: 28, paddingHorizontal: 24, paddingTop: 28, paddingBottom: 22,
            shadowColor: '#0A1B33', shadowOpacity: 0.13, shadowRadius: 26, shadowOffset: { width: 0, height: 12 }, elevation: 6,
          }}>
            {error ? <ErrorBox message={error} /> : null}
            <Text style={labelStyle}>USERNAME</Text>
            <View style={inputWrap(focus === 'user')}>
              <View style={leadingIconStyle}><Icon name="user" size={22} color="#5B7492" strokeWidth={2} /></View>
              <TextInput value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false}
                autoComplete="username" textContentType="username" placeholder="e.g. inspector01" placeholderTextColor="#8496AE"
                accessibilityLabel="Username" returnKeyType="next"
                onFocus={() => setFocus('user')} onBlur={() => setFocus(null)} style={inputStyle} />
            </View>

            <Text style={[labelStyle, { marginTop: 24 }]}>PASSWORD</Text>
            <View style={inputWrap(focus === 'pw')}>
              <View style={leadingIconStyle}><Icon name="lock" size={22} color="#5B7492" strokeWidth={2} /></View>
              <TextInput value={password} onChangeText={setPassword} secureTextEntry={!showPw}
                autoCapitalize="none" autoCorrect={false} autoComplete="password" textContentType="password"
                placeholder="••••••••" placeholderTextColor="#8496AE" accessibilityLabel="Password"
                returnKeyType="go" onSubmitEditing={submit}
                onFocus={() => setFocus('pw')} onBlur={() => setFocus(null)} style={inputStyle} />
              <Pressable accessibilityRole="button" accessibilityLabel={showPw ? 'Hide password' : 'Show password'}
                accessibilityState={{ selected: showPw }} onPress={() => setShowPw(!showPw)} hitSlop={8}
                style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
                <Icon name={showPw ? 'eyeOff' : 'eye'} size={23} color={showPw ? C.primary : '#7C8DA6'} strokeWidth={1.8} />
              </Pressable>
            </View>
            <Text style={{ color: '#54677F', fontSize: 13.5, lineHeight: 19, marginTop: 12 }}>
              {`Your account password is at least ${PASSWORD_MIN_LENGTH} characters. Tap the eye to show or hide it.`}
            </Text>

            <Pressable accessibilityRole="button" accessibilityLabel="Sign in" accessibilityState={{ disabled: busy }}
              disabled={busy} onPress={submit}
              style={({ pressed }) => ({
                marginTop: 26, borderRadius: 18, opacity: pressed ? 0.93 : 1, transform: [{ scale: pressed ? 0.988 : 1 }],
                shadowColor: '#0B5CE6', shadowOpacity: 0.38, shadowRadius: 18, shadowOffset: { width: 0, height: 9 }, elevation: 7,
              })}>
              <LinearGradient colors={['#123B9E', '#0B5CE6', '#1D7BF0']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0.6 }}
                style={{ minHeight: 66, borderRadius: 18, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 12, paddingHorizontal: S.lg }}>
                {busy ? <ActivityIndicator color="#fff" /> : (
                  <>
                    <Icon name="arrowRight" size={23} color="#fff" strokeWidth={2.2} />
                    <Text style={{ color: '#fff', fontSize: 19, fontWeight: '800', letterSpacing: 0.2 }}>Sign in</Text>
                  </>
                )}
              </LinearGradient>
            </Pressable>

            <Pressable accessibilityRole="button" accessibilityLabel="Forgot password" onPress={() => router.push('/forgot-password')}
              style={({ pressed }) => ({ alignItems: 'center', justifyContent: 'center', minHeight: 52, marginTop: 8, paddingHorizontal: S.md, alignSelf: 'center', opacity: pressed ? 0.65 : 1 })}>
              <Text style={{ color: '#1450B4', fontSize: 16, fontWeight: '600' }}>Forgot password?</Text>
            </Pressable>
          </View>

          <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')}
            style={({ pressed }) => ({ alignItems: 'center', justifyContent: 'center', minHeight: 56, marginTop: 22, flexDirection: 'row', gap: 10, paddingHorizontal: S.md, alignSelf: 'center', opacity: pressed ? 0.65 : 1 })}>
            <Icon name="gear" size={21} color="#54677F" strokeWidth={1.8} />
            <Text style={{ color: '#3D526E', fontSize: 16.5, fontWeight: '500' }}>Server settings</Text>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
