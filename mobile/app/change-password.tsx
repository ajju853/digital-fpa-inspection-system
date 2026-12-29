/** Forced password change (Obsidian Lime) — backend blocks all other
 * routes while must_change_password is set; this is the only reachable
 * screen. Auth/logout logic unchanged. */
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, TextInput, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { ErrorBox, KeyboardScreen } from '../src/components/ui';
import { PASSWORD_MIN_LENGTH, passwordRules, PasswordRule } from '../src/lib/password';
import { C, FONT, S } from '../src/theme';
import { Icon } from '../src/components/icons';
import { safeErrorMessage } from '../src/lib/validate';
import { useLogoutFlow } from '../src/components/useLogoutFlow';
import type { Translator } from '../src/i18n';
import { WEB_NO_OUTLINE } from '../src/lib/layout';

const ON_WHITE_MUTED = C.onNestedMuted;
const INPUT_FILL = '#F1F2EF';
const INPUT_BORDER = '#E3E5E0';

const labelStyle = {
  color: ON_WHITE_MUTED, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' as const,
  letterSpacing: 1.2, marginBottom: 8, lineHeight: 16,
};

/** White-card password field: light pill input, eye toggle, live rules. */
function WhitePasswordField({ label, rules, t, ...props }: {
  label: string; rules?: PasswordRule[]; t: Translator;
} & Record<string, any>) {
  const [show, setShow] = useState(false);
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={labelStyle}>{label.toUpperCase()}</Text>
      <View style={{
        flexDirection: 'row', alignItems: 'center', minHeight: 56,
        backgroundColor: INPUT_FILL, borderRadius: 14, paddingLeft: 18, paddingRight: 6,
        borderWidth: focused ? 2 : 1, borderColor: focused ? C.onNested : INPUT_BORDER,
      }}>
        <TextInput placeholderTextColor={C.onNestedMuted} accessibilityLabel={label}
          secureTextEntry={!show} autoCapitalize="none" autoCorrect={false}
          onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
          onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
          style={[{ flex: 1, minWidth: 0, color: C.onNested, fontSize: 16, paddingVertical: 14, backgroundColor: 'transparent' }, WEB_NO_OUTLINE]}
          {...props} />
        <Pressable accessibilityRole="button"
          accessibilityLabel={show ? t('shared.hideField', { label: label.toLowerCase() }) : t('shared.showField', { label: label.toLowerCase() })}
          accessibilityState={{ selected: show }}
          onPress={() => setShow(!show)} hitSlop={4}
          style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
          <Icon name={show ? 'eyeOff' : 'eye'} size={22} color={show ? C.onNested : C.onNestedMuted} />
        </Pressable>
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


/** Backend 422s carry the real reason in details.fields (e.g. new
 * password too common) — surface it instead of blaming the current
 * password / reset token. */
function fieldError(e: any, field: string): string {
  const msg = e?.details?.fields?.[field]?.[0];
  return typeof msg === 'string' ? msg.replace(/^Value error,\s*/i, '') : '';
}

export default function ChangePassword() {
  const { user, login, t } = useApp(); const router = useRouter(); const confirmLogout = useLogoutFlow();
  const [current, setCurrent] = useState(''); const [next, setNext] = useState(''); const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [changed, setChanged] = useState(false);
  // Navigate only once the store user actually clears
  // must_change_password: replacing to /(tabs) in the same tick as
  // login() races AuthGuard, which still sees the old must-change
  // user, bounces straight back here, and then nothing moves the
  // user on (reproduced after a 422-then-retry forced change).
  useEffect(() => {
    if (changed && user && !user.must_change_password) router.replace('/(tabs)');
  }, [changed, user, router]);
  const submit = async () => {
    if (busy) return;
    if (!current) return setError(t('changePw.currentRequired'));
    if (next.length < PASSWORD_MIN_LENGTH || next.length > 128) return setError(t('shared.newPasswordLength', { min: PASSWORD_MIN_LENGTH }));
    if (next === current) return setError(t('shared.newPasswordDifferent'));
    if (next !== confirm) return setError(t('shared.newPasswordMismatch'));
    setBusy(true); setError('');
    try {
      await api('/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next } });
      // The server revokes every session on password change, so the old
      // token is dead: sign straight back in with the new password
      // instead of refreshing /auth/me with a revoked token (which
      // surfaced as an error even though the change had succeeded).
      try {
        if (!user?.username) throw new Error('no username');
        const me = await login(user.username, next);
        if (me.must_change_password) throw new Error('still must change');
        setChanged(true);
      } catch {
        // Stay here: the stale session would bounce /login back to tabs.
        // The Log out button below is the safe exit to a fresh sign-in.
        setError(t('changePw.autoSignInFailed'));
      }
    } catch (e: any) {
      setError(fieldError(e, 'new_password')
        || (e?.status === 401 || e?.status === 403 || e?.status === 422 ? t('shared.currentPasswordIncorrect')
          : safeErrorMessage(e, t('changePw.failed'))));
    } finally { setBusy(false); }
  };
  return (
    <KeyboardScreen contentContainerStyle={{ padding: S.md, paddingBottom: 48, flexGrow: 1 }}>
      {/* Security heading + REQ pill */}
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md }}>
        <Text accessibilityRole="header" style={{ color: C.text, fontSize: 15, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.4, flexShrink: 1 }}>
          {t('shared.security')}
        </Text>
        <View accessible accessibilityLabel={t('changePw.required')}
          style={{ backgroundColor: C.primary, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5, flexShrink: 0 }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2 }}>{t('changePw.req')}</Text>
        </View>
      </View>
      <Text accessibilityRole="header" style={{ color: C.text, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.7, lineHeight: 36, marginTop: S.lg }}>
        {t('changePw.title')}
      </Text>
      <Text style={{ color: C.muted, fontSize: 14.5, lineHeight: 20, marginTop: 6 }}>
        {t('changePw.subtitle')}
      </Text>

      {/* White form card */}
      <View style={{
        backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, borderRadius: 28, paddingHorizontal: 20, paddingTop: 24, paddingBottom: 20, marginTop: S.lg,
        shadowColor: '#000', shadowOpacity: 0.22, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
      }}>
        {error ? <ErrorBox message={error} /> : null}
        <WhitePasswordField t={t} label={t('shared.currentPassword')} value={current} onChangeText={setCurrent} autoComplete="current-password" textContentType="password" returnKeyType="next" placeholder="••••••••" />
        <WhitePasswordField t={t} label={t('shared.newPassword')} value={next} onChangeText={setNext} autoComplete="new-password" textContentType="newPassword" returnKeyType="next"
          placeholder={t('shared.minChars', { min: PASSWORD_MIN_LENGTH })} rules={passwordRules(next, current, confirm)} />
        <WhitePasswordField t={t} label={t('shared.confirmNewPassword')} value={confirm} onChangeText={setConfirm} autoComplete="new-password" textContentType="newPassword" returnKeyType="go" onSubmitEditing={submit} placeholder={t('changePw.repeatPlaceholder')} />
        {/* Lime CTA with black check orb */}
        <Pressable accessibilityRole="button" accessibilityLabel={t('changePw.updateContinueA11y')} accessibilityState={{ disabled: busy }}
          disabled={busy} onPress={submit}
          style={({ pressed }) => ({
            minHeight: 60, borderRadius: 999, backgroundColor: C.primary,
            flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
            paddingLeft: 22, paddingRight: 8, opacity: busy ? 0.6 : pressed ? 0.9 : 1,
            transform: [{ scale: pressed ? 0.988 : 1 }],
          })}>
          {busy ? <ActivityIndicator color={C.onPrimary} style={{ flex: 1 }} /> : (
            <>
              <Text numberOfLines={1} style={{ color: C.onPrimary, fontSize: 16.5, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>{t('changePw.updateContinue')}</Text>
              <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Icon name="check" size={21} color={C.lime} />
              </View>
            </>
          )}
        </Pressable>
      </View>

      {/* Guarded logout — pending-sync aware, unchanged */}
      <Pressable accessibilityRole="button" accessibilityLabel={t('shared.logout')} onPress={confirmLogout}
        style={({ pressed }) => ({
          marginTop: S.lg, minHeight: 56, borderRadius: 999, borderWidth: 1.5, borderColor: C.ng,
          flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
          paddingHorizontal: S.md, opacity: pressed ? 0.7 : 1,
        })}>
        <Icon name="logout" size={20} color={C.ng} />
        <Text maxFontSizeMultiplier={1.3} style={{ color: C.ngDark, fontSize: 16, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('shared.logout')}</Text>
      </Pressable>
    </KeyboardScreen>
  );
}
