/** Forced password change — backend blocks all other routes while
 * must_change_password is set; this is the only reachable screen. */
import React, { useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, ErrorBox, Field, GhostButton, PrimaryButton } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export default function ChangePassword() {
  const { refreshUser, logout } = useApp(); const router = useRouter();
  const [current, setCurrent] = useState(''); const [next, setNext] = useState(''); const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const submit = async () => {
    if (!current) return setError('Current password is required.');
    if (next.length < 8) return setError('New password must be at least 8 characters.');
    if (next === current) return setError('New password must be different from the current password.');
    if (next !== confirm) return setError('New password and confirmation do not match.');
    setBusy(true); setError('');
    try {
      await api('/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next } });
      await refreshUser();
      router.replace('/(tabs)');
    } catch (e: any) {
      setError(e?.status === 401 || e?.status === 403 ? 'Current password is incorrect.' : safeErrorMessage(e, 'Password change failed. Try again.'));
    } finally { setBusy(false); }
  };
  return (
    <ScrollView contentContainerStyle={{ padding: S.lg, flexGrow: 1, justifyContent: 'center' }} style={{ backgroundColor: C.bg }}>
      <Text style={{ color: C.text, fontSize: 26, fontWeight: '900', letterSpacing: -0.4 }}>Change your password</Text>
      <Text style={{ color: C.muted, fontSize: 15, lineHeight: 21, marginTop: 6, marginBottom: S.lg }}>
        Your account requires a new password before you can continue.
      </Text>
      <Card>
        {error ? <ErrorBox message={error} /> : null}
        <Field label="Current password" value={current} onChangeText={setCurrent} secureTextEntry autoCapitalize="none" autoCorrect={false} autoComplete="current-password" textContentType="password" returnKeyType="next" />
        <Field label="New password" value={next} onChangeText={setNext} secureTextEntry autoCapitalize="none" autoCorrect={false} autoComplete="new-password" textContentType="newPassword" returnKeyType="next" />
        <Field label="Confirm new password" value={confirm} onChangeText={setConfirm} secureTextEntry autoCapitalize="none" autoCorrect={false} autoComplete="new-password" textContentType="newPassword" returnKeyType="go" onSubmitEditing={submit} />
        <PrimaryButton title="Change password" icon="check" onPress={submit} loading={busy} />
        <View style={{ marginTop: S.sm }}>
          <GhostButton title="Log out" icon="logout" danger onPress={async () => { await logout(); router.replace('/login'); }} />
        </View>
      </Card>
    </ScrollView>
  );
}
