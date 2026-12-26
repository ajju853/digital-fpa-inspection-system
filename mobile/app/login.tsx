/** Screen 2 — Login. Role is assigned by backend (no self-select privilege). */
import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { Card, ErrorBox, Field, PrimaryButton, ShieldLogo } from '../src/components/ui';
import { C, GRAD_HERO, S } from '../src/theme';
import { Icon } from '../src/components/icons';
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
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, backgroundColor: C.bg }}>
      <ScrollView contentContainerStyle={{ flexGrow: 1 }}>
        <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ paddingTop: 76, paddingBottom: 52, paddingHorizontal: S.lg, borderBottomLeftRadius: 36, borderBottomRightRadius: 36 }}>
          <ShieldLogo size={68} />
          <Text style={{ color: '#fff', fontSize: 32, fontWeight: '900', letterSpacing: -0.6, marginTop: 20 }}>Welcome back</Text>
          <Text style={{ color: '#2DD4BF', fontSize: 12, fontWeight: '800', letterSpacing: 1.6, marginTop: 6 }}>DIGITAL FPA INSPECTION</Text>
          <Text style={{ color: 'rgba(255,255,255,0.8)', fontSize: 15, marginTop: 8, lineHeight: 21 }}>Sign in — your role (Inspector / QE / QM) loads automatically from the server.</Text>
        </LinearGradient>
        <View style={{ padding: S.lg, marginTop: -28 }}>
          <Card>
            {error ? <ErrorBox message={error} /> : null}
            <Field label="Username" value={username} onChangeText={setUsername} autoCapitalize="none" autoCorrect={false} autoComplete="username" textContentType="username" placeholder="e.g. inspector01" returnKeyType="next" />
            <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry={!show} autoComplete="password" textContentType="password" placeholder="••••••••" returnKeyType="go" onSubmitEditing={submit} />
            <Pressable accessibilityRole="button" accessibilityLabel={show ? 'Hide password' : 'Show password'} onPress={() => setShow(!show)} style={{ flexDirection: 'row', alignItems: 'center', gap: 7, minHeight: 48, marginBottom: S.sm }}><Icon name={show ? 'eyeOff' : 'eye'} size={19} color={C.primary} /><Text style={{ color: C.primary, fontWeight: '700' }}>{show ? 'Hide password' : 'Show password'}</Text></Pressable>
            <PrimaryButton title="Sign in" icon="arrowRight" onPress={submit} loading={busy} />
            <Pressable accessibilityRole="button" accessibilityLabel="Forgot password" onPress={() => router.push('/forgot-password')} style={{ alignItems: 'center', justifyContent: 'center', minHeight: 48, marginTop: S.sm }}>
              <Text style={{ color: C.muted, fontWeight: '600' }}>Forgot password?</Text>
            </Pressable>
          </Card>
          <Pressable accessibilityRole="button" accessibilityLabel="Server settings" onPress={() => router.push('/settings')} style={{ alignItems: 'center', justifyContent: 'center', minHeight: 52, marginTop: S.md, flexDirection: 'row', gap: 8 }}>
            <Icon name="gear" size={18} color={C.muted} /><Text style={{ color: C.muted, fontWeight: '600' }}>Server settings</Text>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
