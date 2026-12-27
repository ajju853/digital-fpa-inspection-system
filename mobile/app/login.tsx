/** Screen 2 — Login. Role is assigned by backend (no self-select privilege). */
import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, ErrorBox, Field, PasswordField, PrimaryButton, ShieldLogo } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH } from '../src/lib/password';
import { C, GRAD_HERO, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { safeErrorMessage } from '../src/lib/validate';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

export default function Login() {
  const { login } = useApp(); const router = useRouter(); const insets = useSafeAreaInsets();
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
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
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, backgroundColor: C.bg }}>
      <StatusBar style="light" />
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ flexGrow: 1, paddingBottom: S.lg }}>
        <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ paddingTop: insets.top + 44, paddingBottom: 52, paddingHorizontal: S.lg, borderBottomLeftRadius: 36, borderBottomRightRadius: 36 }}>
          <ShieldLogo size={68} />
          <Text style={{ color: '#fff', fontSize: 32, fontWeight: '900', letterSpacing: -0.6, marginTop: 20, lineHeight: 38 }}>Welcome back</Text>
          <Text style={{ color: '#2DD4BF', fontSize: 12, fontWeight: '800', letterSpacing: 1.6, marginTop: 6 }}>DIGITAL FPA INSPECTION</Text>
          <Text style={{ color: 'rgba(255,255,255,0.8)', fontSize: 15, marginTop: 8, lineHeight: 21 }}>Sign in — your role (Inspector / QE / QM) loads automatically from the server.</Text>
        </LinearGradient>
        <View style={{ padding: S.lg, marginTop: -28 }}>
          <Card>
            {error ? <ErrorBox message={error} /> : null}
            <Field label="Username" value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false} autoComplete="username" textContentType="username" placeholder="e.g. inspector01" returnKeyType="next" />
            <PasswordField label="Password" value={password} onChangeText={setPassword} autoComplete="password" textContentType="password" placeholder="••••••••" returnKeyType="go" onSubmitEditing={submit}
              hint={`Your account password is at least ${PASSWORD_MIN_LENGTH} characters. Tap the eye to show or hide it.`} />
            <PrimaryButton title="Sign in" icon="arrowRight" onPress={submit} loading={busy} />
            <Pressable accessibilityRole="button" accessibilityLabel="Forgot password" onPress={() => router.push('/forgot-password')} style={{ alignItems: 'center', justifyContent: 'center', minHeight: 48, marginTop: S.sm, paddingHorizontal: S.md, alignSelf: 'center' }}>
              <Text style={{ color: C.muted, fontWeight: '600' }}>Forgot password?</Text>
            </Pressable>
          </Card>
          <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')} style={{ alignItems: 'center', justifyContent: 'center', minHeight: 48, marginTop: S.md, flexDirection: 'row', gap: 8, paddingHorizontal: S.md, alignSelf: 'center' }}>
            <Icon name="gear" size={18} color={C.muted} /><Text style={{ color: C.muted, fontWeight: '600' }}>Server settings</Text>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
