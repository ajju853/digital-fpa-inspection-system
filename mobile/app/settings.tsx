/** Screen 28 — Settings: server URL (HTTPS enforced), language, change password */
import React, { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, getBase, setBase } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, Field, GhostButton, IconTile, PasswordField, PrimaryButton, Screen } from '../src/components/ui';
import { passwordRules } from '../src/lib/password';
import { C, S } from '../src/theme';
import { safeErrorMessage, validateServerUrl } from '../src/lib/validate';
import { LanguageSelector } from '../src/components/LanguageSelector';
import { useLogoutFlow } from '../src/components/useLogoutFlow';
import { pendingSyncMessage } from '../src/lib/pendingSync';

export default function Settings() {
  const { user, t, logout, pendingSync } = useApp(); const router = useRouter(); const confirmLogout = useLogoutFlow();
  const [url, setUrl] = useState(''); const [urlError, setUrlError] = useState('');
  const [cur, setCur] = useState(''); const [next, setNext] = useState(''); const [busy, setBusy] = useState(false);
  useEffect(() => { getBase().then(setUrl); }, []);
  const saveUrl = async () => {
    const v = validateServerUrl(url);
    if (!v.ok) return setUrlError(v.error!);
    setUrlError('');
    const previous = await getBase();
    if (user && previous !== v.value && pendingSync.hasPending) {
      // Changing server forces a logout that wipes local data — never
      // destroy unsynced work as a side effect of a settings edit.
      return showAlert('Unsynced work on this device',
        `${pendingSyncMessage(pendingSync)}\n\nSync or discard it (Profile → Log out) before changing the server.`);
    }
    await setBase(v.value);
    // Never send the old server's tokens to a different server: force re-login.
    if (user && previous !== v.value) {
      await logout();
      showAlert('Server changed', 'You have been logged out. Sign in on the new server.', [{ text: 'OK', onPress: () => router.replace('/login') }]);
    } else showAlert('Server saved', `API base: ${v.value}`);
  };
  const changePassword = async () => {
    if (next.length < 8) return showAlert('Weak password', 'New password must be at least 8 characters.');
    setBusy(true);
    try { await api('/auth/change-password', { method: 'POST', body: { current_password: cur, new_password: next } }); setCur(''); setNext(''); showAlert('Done', 'Password changed.'); }
    catch (e: any) { showAlert('Could not change password', safeErrorMessage(e)); }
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
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>{t('language.title')} / भाषा</Text>
        </View>
        <LanguageSelector />
      </Card>
      {user ? <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.md }}>
          <IconTile name="lock" size={40} iconSize={20} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Change password</Text>
        </View>
        <PasswordField label="Current password" value={cur} onChangeText={setCur} placeholder="••••••••" />
        <PasswordField label="New password" value={next} onChangeText={setNext} placeholder="Min 8 characters"
          rules={passwordRules(next, cur)} />
        <PrimaryButton title="Change password" icon="lock" onPress={changePassword} loading={busy} disabled={!cur || !next} />
      </Card> : null}
      <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.sm }}>
          <IconTile name="shieldCheck" size={40} iconSize={20} bg={C.okBg} color={C.ok} />
          <Text style={{ color: C.text, fontWeight: '900', fontSize: 16, letterSpacing: -0.2 }}>Security</Text>
        </View>
        <Text style={{ color: C.muted, lineHeight: 20 }}>Tokens are stored only in the device secure enclave (Keychain/Keystore). Logout clears tokens, drafts and sync queue from this device.</Text>
      </Card>
      {user ? <View style={{ marginTop: S.md }}><PrimaryButton size="small" title="Log out & clear local data" icon="logout" danger onPress={confirmLogout} /></View>
        : <View style={{ marginTop: S.md }}><View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title="Back to sign in" icon="arrowLeft" onPress={() => router.back()} /></View></View>}
    </ScrollView></Screen>
  );
}
