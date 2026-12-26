/** Screen 28 — Settings: server URL (HTTPS enforced), language, change password */
import React, { useEffect, useState } from 'react';
import { Alert, Pressable, ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, getBase, setBase } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, Field, GhostButton, IconTile, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateServerUrl } from '../src/lib/validate';

export default function Settings() {
  const { user, lang, setLang, logout } = useApp(); const router = useRouter();
  const [url, setUrl] = useState(''); const [urlError, setUrlError] = useState('');
  const [cur, setCur] = useState(''); const [next, setNext] = useState(''); const [busy, setBusy] = useState(false);
  useEffect(() => { getBase().then(setUrl); }, []);
  const saveUrl = async () => {
    const v = validateServerUrl(url);
    if (!v.ok) return setUrlError(v.error!);
    setUrlError('');
    const previous = await getBase();
    await setBase(v.value);
    // Never send the old server's tokens to a different server: force re-login.
    if (user && previous !== v.value) {
      await logout();
      Alert.alert('Server changed', 'You have been logged out. Sign in on the new server.', [{ text: 'OK', onPress: () => router.replace('/login') }]);
    } else Alert.alert('Server saved', `API base: ${v.value}`);
  };
  const changePassword = async () => {
    if (next.length < 8) return Alert.alert('Weak password', 'New password must be at least 8 characters.');
    setBusy(true);
    try { await api('/auth/change-password', { method: 'POST', body: { current_password: cur, new_password: next } }); setCur(''); setNext(''); Alert.alert('Done', 'Password changed.'); }
    catch (e: any) { Alert.alert('Could not change password', safeErrorMessage(e)); }
    finally { setBusy(false); }
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.md }}>
          <IconTile name="server" size={40} iconSize={20} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Server</Text>
        </View>
        <Field label="API base URL" value={url} onChangeText={setUrl} error={urlError} autoCapitalize="none" autoCorrect={false}
          placeholder="https://fpa.example.com/api/v1" />
        <Text style={{ color: C.muted, fontSize: 12, lineHeight: 18, marginBottom: S.sm }}>
          Production must use HTTPS. Local dev: http://localhost:8000/api/v1 (Android emulator: http://10.0.2.2:8000/api/v1).
        </Text>
        <PrimaryButton title="Save server URL" icon="check" onPress={saveUrl} />
      </Card>
      <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.md }}>
          <IconTile name="sliders" size={40} iconSize={20} bg="#E6F7F3" color={C.teal} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Language / भाषा</Text>
        </View>
        <View style={{ flexDirection: 'row', gap: S.sm }}>
          {([['en', 'English'], ['hi', 'हिन्दी (Hinglish)']] as const).map(([code, label]) => (
            <Pressable key={code} accessibilityRole="button" accessibilityLabel={`Language ${label}`} accessibilityState={{ selected: lang === code }} onPress={() => setLang(code)} style={{ flex: 1, minHeight: 52, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: lang === code ? C.primary : C.surfaceMuted, borderWidth: 1, borderColor: lang === code ? C.primary : C.border }}>
              <Text style={{ color: lang === code ? '#fff' : C.muted, fontWeight: '800' }}>{label}</Text>
            </Pressable>))}
        </View>
        <Text style={{ color: C.muted, fontSize: 12, marginTop: 8 }}>{lang === 'hi' ? 'Hindi labels rollout in progress — key actions stay English for safety.' : 'Hindi/Hinglish label preference saved on device.'}</Text>
      </Card>
      {user ? <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.md }}>
          <IconTile name="lock" size={40} iconSize={20} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Change password</Text>
        </View>
        <Field label="Current password" value={cur} onChangeText={setCur} secureTextEntry placeholder="••••••••" />
        <Field label="New password" value={next} onChangeText={setNext} secureTextEntry placeholder="Min 8 characters" />
        <PrimaryButton title="Change password" icon="lock" onPress={changePassword} loading={busy} disabled={!cur || !next} />
      </Card> : null}
      <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.sm }}>
          <IconTile name="shieldCheck" size={40} iconSize={20} bg={C.okBg} color={C.ok} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Security</Text>
        </View>
        <Text style={{ color: C.muted, lineHeight: 20 }}>Tokens are stored only in the device secure enclave (Keychain/Keystore). Logout clears tokens, drafts and sync queue from this device.</Text>
      </Card>
      {user ? <View style={{ marginTop: S.md }}><PrimaryButton title="Log out & clear local data" icon="logout" danger onPress={async () => { await logout(); router.replace('/login'); }} /></View>
        : <View style={{ marginTop: S.md }}><GhostButton title="Back to sign in" icon="arrowLeft" onPress={() => router.back()} /></View>}
    </ScrollView></Screen>
  );
}
