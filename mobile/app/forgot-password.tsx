/** Screen 3 — Forgot password (FPA-QA-016).
 * Step 1: request a single-use reset token by email
 * (POST /auth/forgot-password — generic response, no enumeration).
 * Step 2: enter the token from the email + a new password
 * (POST /auth/reset-password — revokes all existing sessions).
 * If email is not configured on the server, the Quality Manager /
 * Administrator admin-reset path remains the fallback. */
import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { passwordRules } from '../src/lib/password';
import { safeErrorMessage } from '../src/lib/validate';
import { Card, ErrorBox, Field, GhostButton, IconTile, PasswordField, PrimaryButton, KeyboardScreen } from '../src/components/ui';
import { C, S } from '../src/theme';

export default function ForgotPassword() {
  const router = useRouter();
  const [step, setStep] = useState<'request' | 'reset' | 'done'>('request');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const requestToken = async () => {
    if (busy) return;
    const value = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) return setError('Enter the email address on your account.');
    setBusy(true); setError('');
    try {
      await api('/auth/forgot-password', { method: 'POST', auth: false, body: { email: value } });
      // Generic by design: the server never confirms whether the
      // account exists, and neither does this screen.
      setStep('reset');
    } catch (e: any) {
      setError(e?.status === 429
        ? 'Too many reset requests. Please wait and try again later.'
        : safeErrorMessage(e, 'Could not request a reset token. Check the server connection and try again.'));
    } finally { setBusy(false); }
  };

  const resetPassword = async () => {
    if (busy) return;
    if (!token.trim()) return setError('Enter the reset token from your email.');
    if (next.length < 8 || next.length > 128) return setError('New password must be 8–128 characters.');
    if (next !== confirm) return setError('New password and confirmation do not match.');
    setBusy(true); setError('');
    try {
      await api('/auth/reset-password', {
        method: 'POST', auth: false,
        body: { token: token.trim(), new_password: next },
      });
      setToken(''); setNext(''); setConfirm('');
      setStep('done');
    } catch (e: any) {
      setError(e?.status === 422
        ? 'That reset token is invalid or has expired. Request a new one.'
        : e?.status === 429
          ? 'Too many attempts. Please wait and try again later.'
          : safeErrorMessage(e, 'Password reset failed. Try again.'));
    } finally { setBusy(false); }
  };

  return (
    <KeyboardScreen contentContainerStyle={{ padding: S.lg, flexGrow: 1, justifyContent: 'center' }}>
      <View style={{ marginBottom: S.md }}><IconTile name="lock" size={68} iconSize={32} radius={22} /></View>
      {/* Header carries 'Forgot password'; only the done step needs its own heading. */}
      {step === 'done' ? (
        <Text style={{ color: C.text, fontSize: 25, fontWeight: '700', letterSpacing: -0.4, lineHeight: 31 }}>
          Password reset complete
        </Text>
      ) : null}
      <Card style={{ marginTop: S.lg }}>
        {error ? <ErrorBox message={error} /> : null}
        {step === 'request' ? (
          <>
            <Text style={{ color: C.muted, lineHeight: 22, fontSize: 15, marginBottom: S.md }}>
              Enter the email address on your account. If an account exists for it, we will email a single-use reset token (valid 30 minutes).
            </Text>
            <Field label="Email" value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false}
              keyboardType="email-address" autoComplete="email" textContentType="emailAddress"
              placeholder="you@company.example" returnKeyType="go" onSubmitEditing={requestToken} />
            <PrimaryButton title="Email me a reset token" icon="arrowRight" onPress={requestToken} loading={busy} />
            <View style={{ marginTop: S.sm }}>
              <GhostButton title="I already have a token" onPress={() => { setError(''); setStep('reset'); }} />
            </View>
          </>
        ) : step === 'reset' ? (
          <>
            <Text style={{ color: C.muted, lineHeight: 22, fontSize: 15, marginBottom: S.md }}>
              If an account exists for that email, a reset token is on its way. Enter it below with your new password. Resetting signs out all existing sessions.
            </Text>
            <Field label="Reset token" value={token} onChangeText={setToken} autoCapitalize="none" autoCorrect={false}
              placeholder="Paste the token from your email" returnKeyType="next" />
            <PasswordField label="New password" value={next} onChangeText={setNext} autoComplete="new-password"
              textContentType="newPassword" returnKeyType="next" rules={passwordRules(next, undefined, confirm)} />
            <PasswordField label="Confirm new password" value={confirm} onChangeText={setConfirm} autoComplete="new-password"
              textContentType="newPassword" returnKeyType="go" onSubmitEditing={resetPassword} />
            <PrimaryButton title="Reset password" icon="check" onPress={resetPassword} loading={busy} />
            <View style={{ marginTop: S.sm }}>
              <GhostButton title="Request a new token" onPress={() => { setError(''); setStep('request'); }} />
            </View>
          </>
        ) : (
          <>
            <Text style={{ color: C.muted, lineHeight: 22, fontSize: 15, marginBottom: S.md }}>
              Your password has been changed and all previous sessions were signed out. Sign in with your new password.
            </Text>
            <PrimaryButton title="Back to sign in" icon="arrowLeft" onPress={() => router.replace('/login')} />
          </>
        )}
      </Card>
      <Text style={{ color: C.muted, lineHeight: 20, fontSize: 13, marginTop: S.md }}>
        No email on your account, or no token arriving? Ask your Quality Manager or Administrator to reset your password from the web Admin panel.
      </Text>
      {step !== 'done' ? (
        <View style={{ marginTop: S.md, alignSelf: 'flex-start' }}>
          <GhostButton size="small" title="Back to sign in" icon="arrowLeft" onPress={() => router.back()} />
        </View>
      ) : null}
    </KeyboardScreen>
  );
}
