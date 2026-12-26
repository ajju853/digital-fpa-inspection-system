/** Screen 2 — Login. Role is assigned by backend (no self-select privilege). */
import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, ErrorBox, Field, PrimaryButton, ShieldLogo } from '../src/components/ui';
import { C, GRAD_HERO, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function Login() {
  const { login } = useApp(); const router = useRouter();
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [show, setShow] = useState(false); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const submit = async () => {
    if (!username.trim()) return setError('Username is required.');
    if (!password) return setError('Password is required.');
    setBusy(true); setError('');
    try { await login(username, password); router.replace('/(tabs)'); }
    catch (e: any) { setError(e?.status === 401 ? 'Invalid username or password.' : safeErrorMessage(e, 'Login failed. Check server URL in Settings.')); }
    finally { setBusy(false); }
  };
  return (
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, backgroundColor: C.ink }}>
      <ScrollView contentContainerStyle={{ flexGrow: 1 }}>
        <LinearGradient colors={[...GRAD_HERO]} style={{ paddingTop: 72, paddingBottom: 44, paddingHorizontal: S.lg, borderBottomLeftRadius: 32, borderBottomRightRadius: 32 }}>
          <ShieldLogo size={68} />
          <Text style={{ color: '#fff', fontSize: 32, fontWeight: '900', marginTop: 18 }}>Welcome back</Text>
          <Text style={{ color: 'rgba(255,255,255,0.8)', fontSize: 15, marginTop: 6 }}>Sign in — your role (Inspector / QE / QM) loads automatically from the server.</Text>
        </LinearGradient>
        <View style={{ padding: S.lg, marginTop: -22 }}>
          <Card>
            {error ? <ErrorBox message={error} /> : null}
            <Field label="Username" value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false} placeholder="e.g. inspector01" returnKeyType="next" />
            <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry={!show} placeholder="••••••••" returnKeyType="go" onSubmitEditing={submit} />
            <Pressable onPress={() => setShow(!show)} accessibilityRole="button"><Text style={{ color: C.cyan, fontWeight: '700', marginBottom: S.md }}>{show ? 'Hide password' : 'Show password'}</Text></Pressable>
            <PrimaryButton title="Sign in" onPress={submit} loading={busy} />
            <Pressable onPress={() => router.push('/forgot-password')} style={{ alignItems: 'center', marginTop: S.md }}>
              <Text style={{ color: C.muted, fontWeight: '600' }}>Forgot password?</Text>
            </Pressable>
          </Card>
          <Pressable onPress={() => router.push('/settings')} style={{ alignItems: 'center', marginTop: S.lg }}>
            <Text style={{ color: C.faint }}>⚙ Server settings</Text>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
