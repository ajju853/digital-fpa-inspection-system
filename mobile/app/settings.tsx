/** Screen 28 — Settings: server URL (HTTPS enforced in production,
 * SEC-FPA-001; host changes need explicit confirmation, incl. pre-login
 * where a swapped server would harvest the next sign-in), language,
 * change password. iOS-style grouped sections; security logic unchanged. */
import React, { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, getBase, setBase } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, Field, GhostButton, IconTile, PasswordField, PrimaryButton, Screen } from '../src/components/ui';
import { Icon, IconName } from '../src/components/icons';
import { passwordRules } from '../src/lib/password';
import { C, R, S, SHADOW } from '../src/theme';
import { safeErrorMessage, validateServerUrl } from '../src/lib/validate';
import { LanguageSelector } from '../src/components/LanguageSelector';
import { useLogoutFlow } from '../src/components/useLogoutFlow';
import { pendingSyncMessage } from '../src/lib/pendingSync';

/** iOS grouped-list section header. */
function SectionHeader({ children, first }: { children: string; first?: boolean }) {
  return (
    <Text accessibilityRole="header"
      style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1, textTransform: 'uppercase', marginTop: first ? 0 : S.lg, marginBottom: S.sm, marginLeft: 4 }}>
      {children}
    </Text>
  );
}

function GroupTitle({ icon, bg, color, children }: { icon: IconName; bg?: string; color?: string; children: string }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: S.md }}>
      <IconTile name={icon} size={40} iconSize={20} radius={12} bg={bg} color={color} />
      <Text style={{ color: C.text, fontWeight: '700', fontSize: 16, letterSpacing: -0.2, flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{children}</Text>
    </View>
  );
}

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
    const apply = async () => {
      await setBase(v.value);
      // Never send the old server's tokens to a different server: force re-login.
      if (user && previous !== v.value) {
        await logout();
        showAlert('Server changed', 'You have been logged out. Sign in on the new server.', [{ text: 'OK', onPress: () => router.replace('/login') }]);
      } else showAlert('Server saved', `API base: ${v.value}`);
    };
    if (previous === v.value) return apply();
    // SEC-FPA-001 gate: repointing the app at another host is a
    // security-sensitive change — before login it decides where the
    // next username/password will be sent. Require an explicit
    // confirmation naming both hosts; never apply it silently.
    const hostOf = (u: string) => { try { return new URL(u).host; } catch { return u; } };
    return showAlert(
      'Change server?',
      `Current: ${hostOf(previous)}\nNew: ${hostOf(v.value)}\n\n`
      + (user
        ? 'You will be logged out and must sign in again on the new server.'
        : 'Your next sign-in username and password will be sent to the new server. '
          + 'Only continue if your IT / Quality team gave you this address.'),
      [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Change server', style: 'destructive', onPress: () => { void apply(); } },
      ]);
  };
  const changePassword = async () => {
    if (next.length < 8) return showAlert('Weak password', 'New password must be at least 8 characters.');
    setBusy(true);
    try { await api('/auth/change-password', { method: 'POST', body: { current_password: cur, new_password: next } }); setCur(''); setNext(''); showAlert('Done', 'Password changed.'); }
    catch (e: any) { showAlert('Could not change password', safeErrorMessage(e)); }
    finally { setBusy(false); }
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
      <SectionHeader first>Server</SectionHeader>
      <Card>
        <GroupTitle icon="server">Server</GroupTitle>
        <Field label="API base URL" value={url} onChangeText={setUrl} error={urlError} autoCapitalize="none" autoCorrect={false}
          placeholder="https://fpa.example.com/api/v1" />
        <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 19, marginBottom: S.sm }}>
          Production must use HTTPS — plain HTTP is rejected. Development builds only:
          {' '}http://localhost:8000/api/v1, Android emulator http://10.0.2.2:8000/api/v1, or a LAN dev server.
          {' '}Backend running on your Windows PC: use http://127.0.0.1:8000/api/v1 only with USB
          {' '}adb reverse (127.0.0.1 on a physical phone is the phone itself) — otherwise enter the
          {' '}PC's LAN IP, e.g. http://192.168.1.10:8000/api/v1, on the same Wi-Fi.
        </Text>
        <PrimaryButton title="Save server URL" icon="check" onPress={saveUrl} />
      </Card>
      <SectionHeader>Language</SectionHeader>
      <Card>
        <GroupTitle icon="sliders" bg="#E6F7F3" color={C.teal}>{`${t('language.title')} / भाषा`}</GroupTitle>
        <LanguageSelector />
      </Card>
      {user ? <>
        <SectionHeader>Account</SectionHeader>
        <Card>
          <GroupTitle icon="lock">Change password</GroupTitle>
          <PasswordField label="Current password" value={cur} onChangeText={setCur} placeholder="••••••••" />
          <PasswordField label="New password" value={next} onChangeText={setNext} placeholder="Min 8 characters"
            rules={passwordRules(next, cur)} />
          <PrimaryButton title="Change password" icon="lock" onPress={changePassword} loading={busy} disabled={!cur || !next} />
        </Card>
      </> : null}
      <SectionHeader>Security</SectionHeader>
      <Card>
        <GroupTitle icon="shieldCheck" bg={C.okBg} color={C.ok}>Security</GroupTitle>
        <Text style={{ color: C.muted, lineHeight: 20 }}>Tokens are stored only in the device secure enclave (Keychain/Keystore). Logout clears tokens, drafts and sync queue from this device.</Text>
      </Card>
      {user ? (
        <Pressable accessibilityRole="button" accessibilityLabel="Log out and clear local data" onPress={confirmLogout}
          style={({ pressed }) => ({
            marginTop: S.lg, minHeight: 56, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
            backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
            gap: 8, paddingHorizontal: S.md, opacity: pressed ? 0.75 : 1, ...SHADOW,
          })}>
          <Icon name="logout" size={20} color={C.ngDark} strokeWidth={2} />
          <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.ngDark, fontSize: 16, fontWeight: '800', flexShrink: 1 }}>Log out & clear local data</Text>
        </Pressable>
      ) : <View style={{ marginTop: S.lg, alignSelf: 'flex-start' }}><GhostButton size="small" title="Back to sign in" icon="arrowLeft" onPress={() => router.back()} /></View>}
    </ScrollView></Screen>
  );
}
