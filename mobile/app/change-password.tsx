/** Forced password change — backend blocks all other routes while
 * must_change_password is set; this is the only reachable screen. */
import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, ErrorBox, GhostButton, PasswordField, PrimaryButton, KeyboardScreen } from '../src/components/ui';
import { passwordRules } from '../src/lib/password';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { useLogoutFlow } from '../src/components/useLogoutFlow';

export default function ChangePassword() {
  const { user, login } = useApp(); const router = useRouter(); const confirmLogout = useLogoutFlow();
  const [current, setCurrent] = useState(''); const [next, setNext] = useState(''); const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const submit = async () => {
    if (busy) return;
    if (!current) return setError('Current password is required.');
    if (next.length < 8 || next.length > 128) return setError('New password must be 8–128 characters.');
    if (next === current) return setError('New password must be different from the current password.');
    if (next !== confirm) return setError('New password and confirmation do not match.');
    setBusy(true); setError('');
    try {
      await api('/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next } });
      // The server revokes every session on password change, so the old
      // token is dead: sign straight back in with the new password
      // instead of refreshing /auth/me with a revoked token (which
      // surfaced as an error even though the change had succeeded).
      try {
        if (!user?.username) throw new Error('no username');
        await login(user.username, next);
        router.replace('/(tabs)');
      } catch {
        // Stay here: the stale session would bounce /login back to tabs.
        // The Log out button below is the safe exit to a fresh sign-in.
        setError('Password changed, but automatic sign-in failed. Tap Log out, then sign in with your new password.');
      }
    } catch (e: any) {
      setError(e?.status === 401 || e?.status === 403 || e?.status === 422 ? 'Current password is incorrect.' : safeErrorMessage(e, 'Password change failed. Try again.'));
    } finally { setBusy(false); }
  };
  return (
    <KeyboardScreen contentContainerStyle={{ padding: S.lg, flexGrow: 1, justifyContent: 'center' }}>
      {/* Header already carries 'Change password' — no near-duplicate heading. */}
      <Text style={{ color: C.muted, fontSize: 15, lineHeight: 21, marginBottom: S.lg }}>
        Your account requires a new password before you can continue.
      </Text>
      <Card>
        {error ? <ErrorBox message={error} /> : null}
        <PasswordField label="Current password" value={current} onChangeText={setCurrent} autoComplete="current-password" textContentType="password" returnKeyType="next" />
        <PasswordField label="New password" value={next} onChangeText={setNext} autoComplete="new-password" textContentType="newPassword" returnKeyType="next"
          rules={passwordRules(next, current, confirm)} />
        <PasswordField label="Confirm new password" value={confirm} onChangeText={setConfirm} autoComplete="new-password" textContentType="newPassword" returnKeyType="go" onSubmitEditing={submit} />
        <PrimaryButton title="Change password" icon="check" onPress={submit} loading={busy} />
        <View style={{ marginTop: S.sm }}>
          <GhostButton title="Log out" icon="logout" danger onPress={confirmLogout} />
        </View>
      </Card>
    </KeyboardScreen>
  );
}
