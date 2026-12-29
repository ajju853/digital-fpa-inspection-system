/** Screen 3 — Forgot password (FPA-QA-016, Obsidian Lime).
 * Step 1: request a single-use reset token by email
 * (POST /auth/forgot-password — generic response, no enumeration).
 * Step 2: enter the token from the email + a new password
 * (POST /auth/reset-password — revokes all existing sessions).
 * If email is not configured on the server, the Quality Manager /
 * Administrator admin-reset path remains the fallback.
 * Auth logic unchanged. */
import React, { useState } from 'react';
import { ActivityIndicator, Pressable, Text, TextInput, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { goBackOrHome } from '../src/lib/navigation';
import { PASSWORD_MIN_LENGTH, passwordRules, PasswordRule } from '../src/lib/password';
import { safeErrorMessage } from '../src/lib/validate';
import { ErrorBox, KeyboardScreen } from '../src/components/ui';
import { Icon, IconName } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { useApp } from '../src/lib/store';
import type { Translator } from '../src/i18n';
import { WEB_NO_OUTLINE } from '../src/lib/layout';

const ON_WHITE_MUTED = C.onNestedMuted;
const INPUT_FILL = '#F1F2EF';
const INPUT_BORDER = '#E3E5E0';

const labelStyle = {
  color: ON_WHITE_MUTED, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' as const,
  letterSpacing: 1.2, marginBottom: 8, lineHeight: 16,
};

/** White-card field: light pill input, optional eye toggle + live rules. */
function WhiteField({ label, secure, rules, t, ...props }: {
  label: string; secure?: boolean; rules?: PasswordRule[]; t: Translator;
} & Record<string, any>) {
  const [show, setShow] = useState(false);
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={labelStyle}>{label.toUpperCase()}</Text>
      <View style={{
        flexDirection: 'row', alignItems: 'center', minHeight: 56,
        backgroundColor: INPUT_FILL, borderRadius: 14, paddingLeft: 18, paddingRight: secure ? 6 : 18,
        borderWidth: focused ? 2 : 1, borderColor: focused ? C.onNested : INPUT_BORDER,
      }}>
        <TextInput placeholderTextColor={C.onNestedMuted} accessibilityLabel={label}
          secureTextEntry={secure ? !show : undefined} autoCapitalize="none" autoCorrect={false}
          onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
          onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
          style={[{ flex: 1, minWidth: 0, color: C.onNested, fontSize: 16, paddingVertical: 14, backgroundColor: 'transparent' }, WEB_NO_OUTLINE]}
          {...props} />
        {secure ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={show ? t('shared.hideField', { label: label.toLowerCase() }) : t('shared.showField', { label: label.toLowerCase() })}
            accessibilityState={{ selected: show }}
            onPress={() => setShow(!show)} hitSlop={4}
            style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
            <Icon name={show ? 'eyeOff' : 'eye'} size={22} color={show ? C.onNested : C.onNestedMuted} />
          </Pressable>
        ) : null}
      </View>
      {rules?.length ? (
        <View style={{ marginTop: 8, gap: 4 }} accessibilityLabel={t('shared.passwordRules')}>
          {rules.map((r) => (
            <View key={r.id} style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
              <Icon name={r.met ? 'checkCircle' : 'circle'} size={16} color={r.met ? C.ok : C.onNestedMuted} />
              <Text style={{ color: r.met ? '#1E7A34' : ON_WHITE_MUTED, fontSize: 13, fontWeight: r.met ? '700' : '600', flex: 1, lineHeight: 18 }}>{r.id === 'length' ? t('shared.pwRuleLength', { min: PASSWORD_MIN_LENGTH }) : r.id === 'different' ? t('shared.pwRuleDifferent') : r.id === 'match' ? t('shared.pwRuleMatch') : r.label}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

/** Black CTA with lime orb (forgot-password reference). */
function BlackCta({ title, icon, onPress, loading }: {
  title: string; icon: IconName; onPress: () => void; loading?: boolean;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} accessibilityState={{ disabled: !!loading }}
      disabled={loading} onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 60, borderRadius: 999, backgroundColor: C.obsidian,
        flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
        paddingLeft: 22, paddingRight: 8, opacity: loading ? 0.6 : pressed ? 0.88 : 1,
        transform: [{ scale: pressed ? 0.988 : 1 }],
      })}>
      {loading ? <ActivityIndicator color={C.white} style={{ flex: 1 }} /> : (
        <>
          <Text numberOfLines={1} style={{ color: C.white, fontSize: 16, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>{title}</Text>
          <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.primary, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Icon name={icon} size={21} color={C.onPrimary} />
          </View>
        </>
      )}
    </Pressable>
  );
}

function TextLink({ title, onPress }: { title: string; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} onPress={onPress}
      style={({ pressed }) => ({ alignItems: 'center', justifyContent: 'center', minHeight: 48, paddingHorizontal: S.md, alignSelf: 'center', opacity: pressed ? 0.65 : 1 })}>
      <Text style={{ color: C.onNested, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600', textAlign: 'center' }}>{title}</Text>
    </Pressable>
  );
}


/** Backend 422s carry the real reason in details.fields (e.g. new
 * password too common) — surface it instead of blaming the current
 * password / reset token. */
function fieldError(e: any, field: string): string {
  const msg = e?.details?.fields?.[field]?.[0];
  return typeof msg === 'string' ? msg.replace(/^Value error,\s*/i, '') : '';
}

export default function ForgotPassword() {
  const router = useRouter(); const { t } = useApp();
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
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) return setError(t('forgot.emailRequired'));
    setBusy(true); setError('');
    try {
      await api('/auth/forgot-password', { method: 'POST', auth: false, body: { email: value } });
      // Generic by design: the server never confirms whether the
      // account exists, and neither does this screen.
      setStep('reset');
    } catch (e: any) {
      setError(e?.status === 429
        ? t('forgot.tooManyRequests')
        : safeErrorMessage(e, t('forgot.requestFailed')));
    } finally { setBusy(false); }
  };

  const resetPassword = async () => {
    if (busy) return;
    if (!token.trim()) return setError(t('forgot.tokenRequired'));
    if (next.length < PASSWORD_MIN_LENGTH || next.length > 128) return setError(t('shared.newPasswordLength', { min: PASSWORD_MIN_LENGTH }));
    if (next !== confirm) return setError(t('shared.newPasswordMismatch'));
    setBusy(true); setError('');
    try {
      await api('/auth/reset-password', {
        method: 'POST', auth: false,
        body: { token: token.trim(), new_password: next },
      });
      setToken(''); setNext(''); setConfirm('');
      setStep('done');
    } catch (e: any) {
      setError(fieldError(e, 'new_password')
        ? t('forgot.newPasswordRejected', { reason: fieldError(e, 'new_password') })
        : e?.status === 422
        ? t('forgot.tokenInvalid')
        : e?.status === 429
          ? t('forgot.tooManyAttempts')
          : safeErrorMessage(e, t('forgot.resetFailed')));
    } finally { setBusy(false); }
  };

  const heroTitle = step === 'done' ? t('forgot.titleDone')
    : step === 'reset' ? t('forgot.titleReset')
    : t('forgot.titleRequest');
  const heroCopy = step === 'done'
    ? t('forgot.copyDone')
    : step === 'reset'
      ? t('forgot.copyReset')
      : t('forgot.copyRequest');

  return (
    <KeyboardScreen contentContainerStyle={{ padding: S.md, paddingBottom: 48, flexGrow: 1 }}>
      {/* Lime hero card */}
      <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md }}>
        <Text style={{ color: C.onPrimary, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.4 }}>{t('forgot.accountRecovery')}</Text>
        <Text accessibilityRole="header" style={{ color: C.onPrimary, fontSize: 27, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.6, lineHeight: 33, marginTop: 8 }}>
          {heroTitle}
        </Text>
        <Text style={{ color: C.onPrimary, fontSize: 14.5, lineHeight: 21, marginTop: 8 }}>{heroCopy}</Text>
      </View>

      {/* White form card */}
      <View style={{
        backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, borderRadius: 28, paddingHorizontal: 20, paddingTop: 24, paddingBottom: 14, marginTop: S.md,
        shadowColor: '#000', shadowOpacity: 0.22, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
      }}>
        {error ? <ErrorBox message={error} /> : null}
        {step === 'request' ? (
          <>
            <WhiteField t={t} label={t('forgot.workEmail')} value={email} onChangeText={setEmail}
              keyboardType="email-address" autoComplete="email" textContentType="emailAddress"
              placeholder="you@company.example" returnKeyType="go" onSubmitEditing={requestToken} />
            <BlackCta title={t('forgot.emailMeToken')} icon="arrowRight" onPress={requestToken} loading={busy} />
            <TextLink title={t('forgot.haveToken')} onPress={() => { setError(''); setStep('reset'); }} />
          </>
        ) : step === 'reset' ? (
          <>
            <WhiteField t={t} label={t('forgot.resetToken')} value={token} onChangeText={setToken}
              placeholder={t('forgot.tokenPlaceholder')} returnKeyType="next" />
            <WhiteField t={t} label={t('shared.newPassword')} secure value={next} onChangeText={setNext} autoComplete="new-password"
              textContentType="newPassword" returnKeyType="next" rules={passwordRules(next, undefined, confirm)} />
            <WhiteField t={t} label={t('shared.confirmNewPassword')} secure value={confirm} onChangeText={setConfirm} autoComplete="new-password"
              textContentType="newPassword" returnKeyType="go" onSubmitEditing={resetPassword} />
            <BlackCta title={t('forgot.resetPassword')} icon="check" onPress={resetPassword} loading={busy} />
            <TextLink title={t('forgot.requestNewToken')} onPress={() => { setError(''); setStep('request'); }} />
          </>
        ) : (
          <>
            <BlackCta title={t('shared.backToSignIn')} icon="arrowLeft" onPress={() => router.replace('/login')} />
            <View style={{ height: 10 }} />
          </>
        )}
      </View>

      {/* Enumeration-safe note (charcoal) */}
      <View style={{
        flexDirection: 'row', gap: 10, alignItems: 'flex-start', marginTop: S.md,
        backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 20, padding: 16,
      }}>
        <Icon name="checkCircle" size={19} color={C.okDark} />
        <Text style={{ color: C.muted, lineHeight: 20, fontSize: 13.5, flex: 1 }}>
          {t('forgot.note')}
        </Text>
      </View>
      {step !== 'done' ? (
        <Pressable accessibilityRole="button" accessibilityLabel={t('shared.backToSignIn')} onPress={() => goBackOrHome(router, '/login')}
          style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 48, marginTop: S.sm, paddingHorizontal: 4, alignSelf: 'flex-start', opacity: pressed ? 0.65 : 1 })}>
          <Icon name="arrowLeft" size={19} color={C.neutralIcon} />
          <Text style={{ color: C.text, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('shared.backToSignIn')}</Text>
        </Pressable>
      ) : null}
    </KeyboardScreen>
  );
}
