/** Screen 28 — Settings (Obsidian Lime): server URL (HTTPS enforced in
 * production, SEC-FPA-001; host changes need explicit confirmation,
 * incl. pre-login where a swapped server would harvest the next
 * sign-in), language, change password. Dark grouped sections;
 * security logic unchanged. */
import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { DEFAULT_BASE, api, getBase, setBase } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { goBackOrHome } from '../src/lib/navigation';
import { Screen, ScreenHeader, StickyFooter } from '../src/components/ui';
import { Icon, IconName } from '../src/components/icons';
import { PASSWORD_MIN_LENGTH, passwordRules, PasswordRule } from '../src/lib/password';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage, validateServerUrl } from '../src/lib/validate';
import { LOCALE_OPTIONS, Locale, translate } from '../src/i18n';
import type { TranslationKey, Translator } from '../src/i18n';
import { useLogoutFlow } from '../src/components/useLogoutFlow';
import { PendingSyncError, pendingSyncMessage } from '../src/lib/pendingSync';
import { WEB_NO_OUTLINE, keyboardBehavior } from '../src/lib/layout';
import { useTheme } from '../src/lib/themeContext';

const LANG_LABEL: Record<string, string> = { en: 'EN', hi: 'हिन्दी', mr: 'मराठी' };

/** Dark grouped card (charcoal). */
function Group({ children, style }: { children: React.ReactNode; style?: object }) {
  return (
    <View style={{
      backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
      borderRadius: 24, padding: 18, ...style,
    }}>{children}</View>
  );
}

function GroupLabel({ children }: { children: string }) {
  const devanagari = /[\u0900-\u097F]/.test(children);
  return (
    <Text accessibilityRole="header"
      style={{ color: C.muted, fontSize: 11.5, fontFamily: devanagari ? FONT.devanagariSemibold : FONT.medium, fontWeight: '500', letterSpacing: devanagari ? 0 : 1.2, textTransform: 'uppercase', marginBottom: 12 }}>
      {children}
    </Text>
  );
}

/** Dark pill field inside a charcoal group; optional eye + live rules. */
const DarkField = memo(function DarkField({ label, error, secure, rules, mono, hideLabel, isDaylight, t, ...props }: {
  isDaylight?: boolean; // memo-buster: palette C is mutated in place on theme switch
  label: string; error?: string; secure?: boolean; rules?: PasswordRule[]; mono?: boolean; hideLabel?: boolean; t: Translator;
} & Record<string, any>) {
  void isDaylight;
  const [show, setShow] = useState(false);
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ marginBottom: S.md }}>
      {!hideLabel ? (
        <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, marginBottom: 8, lineHeight: 16 }}>
          {label.toUpperCase()}
        </Text>
      ) : null}
      <View style={{
        flexDirection: 'row', alignItems: 'center', minHeight: 48,
        backgroundColor: C.bg, borderRadius: 14, paddingLeft: 14, paddingRight: secure ? 4 : 14,
        borderWidth: focused || error ? 1.5 : 1,
        borderColor: error ? C.ng : focused ? C.text : C.border,
      }}>
        <TextInput placeholderTextColor={C.muted} accessibilityLabel={label}
          secureTextEntry={secure ? !show : undefined} autoCapitalize="none" autoCorrect={false}
          onFocus={(e: any) => { setFocused(true); props.onFocus?.(e); }}
          onBlur={(e: any) => { setFocused(false); props.onBlur?.(e); }}
          style={[{ flex: 1, minWidth: 0, color: C.text, fontSize: mono ? 13 : 15.5, fontFamily: mono ? FONT.mono : undefined, paddingVertical: 12, backgroundColor: 'transparent', includeFontPadding: false }, WEB_NO_OUTLINE]}
          {...props} />
        {secure ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={show ? t('shared.hideField', { label: label.toLowerCase() }) : t('shared.showField', { label: label.toLowerCase() })}
            accessibilityState={{ selected: show }}
            onPress={() => setShow(!show)} hitSlop={4}
            style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.65 : 1 })}>
            <Icon name={show ? 'eyeOff' : 'eye'} size={22} color={show ? C.text : C.muted} />
          </Pressable>
        ) : null}
      </View>
      {error ? (
        <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 6, lineHeight: 18 }}>{error}</Text>
      ) : null}
      {rules?.length ? (
        <View style={{ marginTop: 8, gap: 4 }} accessibilityLabel={t('shared.passwordRules')}>
          {rules.map((r) => (
            <View key={r.id} style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
              <Icon name={r.met ? 'checkCircle' : 'circle'} size={16} color={r.met ? C.ok : C.muted} />
              <Text style={{ color: r.met ? C.text : C.muted, fontSize: 13, fontWeight: r.met ? '700' : '600', flex: 1, lineHeight: 18 }}>{r.id === 'length' ? t('shared.pwRuleLength', { min: PASSWORD_MIN_LENGTH }) : r.id === 'different' ? t('shared.pwRuleDifferent') : r.id === 'match' ? t('shared.pwRuleMatch') : r.label}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
});

/** Lime CTA with black orb. */
const LimeCta = memo(function LimeCta({ title, icon, onPress, loading, disabled, isDaylight }: {
  title: string; icon: IconName; onPress: () => void; loading?: boolean; disabled?: boolean;
  isDaylight?: boolean; // memo-buster (see DarkField)
}) {
  void isDaylight;
  const off = disabled || loading;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title} accessibilityState={{ disabled: !!off }}
      disabled={off} onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 58, borderRadius: 999,
        flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
        paddingLeft: 22, paddingRight: 7, opacity: loading ? 0.65 : pressed && !disabled ? 0.9 : 1, backgroundColor: disabled ? C.card2 : C.primary, borderWidth: disabled ? 1 : 0, borderColor: C.border,
        transform: [{ scale: pressed ? 0.988 : 1 }],
      })}>
      {loading ? <ActivityIndicator color={C.onPrimary} style={{ flex: 1 }} /> : (
        <>
          <Text numberOfLines={1} style={{ color: disabled ? C.muted : C.onPrimary, fontSize: 16, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>{title}</Text>
          <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: disabled ? C.border : C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Icon name={icon} size={21} color={disabled ? C.muted : C.lime} />
          </View>
        </>
      )}
    </Pressable>
  );
});


const APPEARANCE_OPTIONS: [string, TranslationKey, TranslationKey][] = [
  ['obsidian', 'settings.obsidian', 'settings.obsidianA11y'],
  ['daylight', 'settings.daylight', 'settings.daylightA11y'],
];
const NAV_ROWS: { icon: IconName; labelKey: TranslationKey; href: string }[] = [
  { icon: 'wifiOff', labelKey: 'shared.offlineDraftsSync', href: '/offline-drafts' },
  { icon: 'grade', labelKey: 'settings.surfaceGradeRefs', href: '/grades' },
];

/** Memoized sections: typing in the server/password fields re-renders
 * Settings, but these subtrees (segmented controls, nav rows) skip
 * re-render while their primitive props are unchanged. */
const AppearanceGroup = memo(function AppearanceGroup({ themeMode, isDaylight, onSelect, t }: {
  themeMode: string; isDaylight: boolean; onSelect: (m: 'obsidian' | 'daylight') => void; t: Translator;
}) {
  return (
    <Group>
      <GroupLabel>{t('settings.appearance')}</GroupLabel>
      <Text style={{ color: C.muted, fontSize: 12, marginBottom: 10 }}>{t('settings.appearanceNote')}</Text>
      <View style={{ flexDirection: 'row', backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 3 }}
        accessibilityRole="radiogroup" accessibilityLabel={t('settings.appearance')}>
        {APPEARANCE_OPTIONS.map(([value, labelKey, a11yKey]) => {
          const selected = themeMode === value;
          return (
            <Pressable key={value} accessibilityRole="radio" accessibilityLabel={t(a11yKey)}
              accessibilityState={{ selected }} onPress={() => onSelect(value as 'obsidian' | 'daylight')} hitSlop={4}
              style={({ pressed }) => ({
                flex: 1, minHeight: 40, borderRadius: 999, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 5,
                paddingHorizontal: 6, backgroundColor: selected ? (isDaylight ? '#121412' : C.white) : 'transparent',
                opacity: pressed && !selected ? 0.6 : 1,
              })}>
              {selected ? <Icon name="check" size={13} color={isDaylight ? '#FFFFFF' : '#121412'} /> : null}
              <Text numberOfLines={1} style={{ color: selected ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted, fontWeight: selected ? '700' : '600', fontSize: 13.5, textAlign: 'center', includeFontPadding: false }}>{t(labelKey)}</Text>
            </Pressable>
          );
        })}
      </View>
      <Text style={{ color: C.muted, fontSize: 12, marginTop: 10, lineHeight: 17 }}>
        {t('settings.daylightNote')}
      </Text>
    </Group>
  );
});

const LanguageGroup = memo(function LanguageGroup({ title, note, lang, isDaylight, onSelect }: {
  title: string; note: string; lang: Locale; isDaylight: boolean;
  onSelect: (code: Locale) => void;
}) {
  return (
    <Group style={{ marginTop: S.md }}>
      <GroupLabel>{title}</GroupLabel>
      <View style={{ flexDirection: 'row', backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 3 }}
        accessibilityRole="radiogroup" accessibilityLabel={title}>
        {LOCALE_OPTIONS.map(({ code, labelKey }) => {
          const selected = lang === code;
          return (
            <Pressable key={code} accessibilityRole="radio"
              accessibilityLabel={translate(code, labelKey)}
              accessibilityState={{ selected }}
              onPress={() => onSelect(code)} hitSlop={4}
              style={({ pressed }) => ({
                flex: 1, minHeight: 40, borderRadius: 999, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 5,
                paddingHorizontal: 6, backgroundColor: selected ? (isDaylight ? '#121412' : C.white) : 'transparent',
                opacity: pressed && !selected ? 0.6 : 1,
              })}>
              {selected ? <Icon name="check" size={13} color={isDaylight ? '#FFFFFF' : '#121412'} /> : null}
              <Text style={{ color: selected ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted, fontFamily: code === 'en' ? FONT.semibold : FONT.devanagariSemibold, fontWeight: selected ? '700' : '600', fontSize: 14.5, textAlign: 'center', includeFontPadding: false }}>
                {LANG_LABEL[code] ?? code}
              </Text>
            </Pressable>
          );
        })}
      </View>
      <Text style={{ color: C.muted, fontSize: 12, marginTop: 10, lineHeight: 17 }}>
        {note}
      </Text>
    </Group>
  );
});

const NavRows = memo(function NavRows({ isDaylight, onNavigate, t }: {
  isDaylight: boolean; onNavigate: (href: string) => void; t: Translator;
}) {
  void isDaylight; // memo-buster (see DarkField)
  return (
    <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 24, paddingHorizontal: 18, paddingVertical: 4, marginTop: S.md }}>
      {NAV_ROWS.map(({ icon, labelKey, href }, i) => (
        <Pressable key={href} accessibilityRole="button" accessibilityLabel={t(labelKey)} onPress={() => onNavigate(href)}
          style={({ pressed }) => ({
            flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 50, paddingVertical: 6,
            opacity: pressed ? 0.7 : 1, borderTopWidth: i ? 1 : 0, borderTopColor: C.border,
          })}>
          <Icon name={icon} size={22} color={C.neutralIcon} />
          <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 15.5, flex: 1, lineHeight: 20 }} numberOfLines={2} ellipsizeMode="tail">{t(labelKey)}</Text>
          <Icon name="chevronRight" size={20} color={C.muted} />
        </Pressable>
      ))}
    </View>
  );
});

export default function Settings() {
  const { user, t, lang, setLang, logout, login, pendingSync } = useApp();
  const { mode: themeMode, setMode: setThemeMode, isDaylight } = useTheme();
  const router = useRouter(); const confirmLogout = useLogoutFlow();
  const [url, setUrl] = useState(''); const [urlError, setUrlError] = useState('');
  const [devHelpOpen, setDevHelpOpen] = useState(false);
  const [cur, setCur] = useState(''); const [next, setNext] = useState(''); const [busy, setBusy] = useState(false);
  const [urlBusy, setUrlBusy] = useState(false);
  const busyRef = useRef(false); const urlBusyRef = useRef(false);
  useEffect(() => { let live = true; getBase().then((b) => { if (live) setUrl(b); }); return () => { live = false; }; }, []);
  const onSelectTheme = useCallback((m: 'obsidian' | 'daylight') => setThemeMode(m), [setThemeMode]);
  const onNavigate = useCallback((href: string) => { router.push(href as any); }, [router]);
  const saveUrl = useCallback(async () => {
    if (urlBusyRef.current) return; // double-tap / submit-editing
    urlBusyRef.current = true; setUrlBusy(true);
    const release = () => {
      urlBusyRef.current = false; setUrlBusy(false);
    };
    const v = validateServerUrl(url);
    if (!v.ok) { release(); return setUrlError(v.error!); }
    setUrlError('');
    const previous = await getBase();
    if (previous !== v.value && pendingSync.hasPending) {
      // Changing server forces a logout that wipes local data (and, when
      // logged out, would strand a previous session's unsynced work on
      // the wrong server) — never destroy/orphan it via a settings edit.
      release();
      return showAlert(t('settings.unsyncedTitle'),
        t('settings.unsyncedBody', { message: pendingSyncMessage(pendingSync) }));
    }
    const apply = async () => {
      try {
        // Revoke/logout against the OLD base FIRST: logoutSession POSTs
        // {refresh_token} to the current base, so repointing first would
        // leak the old server's token to the new host and never revoke
        // the old session. Only switch base once logout has succeeded —
        // if it throws (e.g. PendingSyncError), base and session stay put.
        if (user && previous !== v.value) await logout();
        await setBase(v.value);
        if (user && previous !== v.value) {
          showAlert(t('settings.serverChanged'), t('settings.serverChangedBody'), [{ text: 'OK', onPress: () => router.replace('/login') }]);
        } else showAlert(t('settings.serverSaved'), t('settings.apiBase', { url: v.value }));
      } catch (e) {
        showAlert(t('settings.serverNotChanged'), e instanceof PendingSyncError
          ? t('settings.stillSignedIn', { message: e.message })
          : safeErrorMessage(e, t('settings.serverChangeFailed')));
      } finally { urlBusyRef.current = false; setUrlBusy(false); }
    };
    if (previous === v.value) return apply();
    // SEC-FPA-001 gate: repointing the app at another host is a
    // security-sensitive change — before login it decides where the
    // next username/password will be sent. Require an explicit
    // confirmation naming both hosts; never apply it silently.
    const hostOf = (u: string) => { try { return new URL(u).host; } catch { return u; } };
    return showAlert(
      t('settings.changeServerQ'),
      user
        ? t('settings.changeServerBodyUser', { current: hostOf(previous), next: hostOf(v.value) })
        : t('settings.changeServerBodyGuest', { current: hostOf(previous), next: hostOf(v.value) }),
      [
        { text: t('common.cancel'), style: 'cancel',
          onPress: release },
        { text: t('settings.changeServer'), style: 'destructive',
          onPress: () => { void apply(); } },
      ]);
  }, [url, user, pendingSync, logout, router, t]);
  const changePassword = useCallback(async () => {
    if (busyRef.current) return;
    if (!cur) return showAlert(t('settings.currentPasswordRequiredTitle'), t('settings.currentPasswordRequiredBody'));
    if (next.length < PASSWORD_MIN_LENGTH || next.length > 128) return showAlert(t('settings.weakPassword'), t('shared.newPasswordLength', { min: PASSWORD_MIN_LENGTH }));
    if (next === cur) return showAlert(t('settings.weakPassword'), t('shared.newPasswordDifferent'));
    busyRef.current = true; setBusy(true);
    try {
      await api('/auth/change-password', { method: 'POST', body: { current_password: cur, new_password: next } });
      const changedTo = next; setCur(''); setNext('');
      // The server revokes every session on password change — sign
      // straight back in, otherwise this screen keeps a dead token and
      // every later call fails as if the change had broken the app.
      try {
        if (!user?.username) throw new Error('no username');
        await login(user.username, changedTo);
        showAlert(t('common.done'), t('settings.passwordChanged'));
      } catch {
        showAlert(t('settings.passwordChangedTitle'), t('settings.autoSignInFailed'));
      }
    } catch (e: any) {
      const fieldMsg = e?.details?.fields?.new_password?.[0];
      showAlert(t('settings.couldNotChange'),
        typeof fieldMsg === 'string' ? fieldMsg.replace(/^Value error,\s*/i, '')
        : e?.status === 401 || e?.status === 403 || e?.status === 422 ? t('shared.currentPasswordIncorrect')
        : safeErrorMessage(e));
    }
    finally { busyRef.current = false; setBusy(false); }
  }, [cur, next, user, login, t]);
  const rules = useMemo(() => passwordRules(next, cur), [next, cur]);
  return (
    <Screen><ScreenHeader title={t('settings.title')} /><KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}><ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.md }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets>
      {/* Appearance — per-device Obsidian / Daylight */}
      <AppearanceGroup themeMode={themeMode} isDaylight={isDaylight} onSelect={onSelectTheme} t={t} />

      {/* Language — obsidian-active segmented */}
      <LanguageGroup title={t('language.title')} note={`${t('language.note')} ${t('language.reviewNote')}`}
        lang={lang} isDaylight={isDaylight} onSelect={setLang} />

      {/* Server API base */}
      <Group style={{ marginTop: S.md }}>
        <GroupLabel>{t('settings.serverApiBase')}</GroupLabel>
        <DarkField t={t} label={t('settings.apiBaseUrl')} mono hideLabel isDaylight={isDaylight} value={url} onChangeText={setUrl} error={urlError}
          placeholder={DEFAULT_BASE} returnKeyType="done" onSubmitEditing={saveUrl} />
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: S.md }}>
          <Text style={{ color: C.muted, fontSize: 11.5, flex: 1 }}>{t('settings.httpsRequired')}</Text>
          <Pressable accessibilityRole="button" accessibilityLabel={devHelpOpen ? t('settings.hideSetupHelp') : t('settings.showSetupHelp')}
            accessibilityState={{ expanded: devHelpOpen }} onPress={() => setDevHelpOpen(!devHelpOpen)} hitSlop={6}
            style={({ pressed }) => ({ backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 5, opacity: pressed ? 0.65 : 1 })}>
            <Text style={{ color: C.text, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{devHelpOpen ? t('settings.hideHelp') : t('settings.setupHelp')}</Text>
          </Pressable>
        </View>
        {devHelpOpen ? (
        <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 19, marginBottom: S.md }}>
          {t('settings.devHelp', { base: DEFAULT_BASE })}
        </Text>
        ) : null}
        <LimeCta title={t('settings.saveServerUrl')} icon="check" onPress={saveUrl} loading={urlBusy} disabled={urlBusy} isDaylight={isDaylight} />
      </Group>

      {/* Grouped navigation rows (signed-in only: both need auth) */}
      {user ? <NavRows isDaylight={isDaylight} onNavigate={onNavigate} t={t} /> : null}

      {user ? (
        <Group style={{ marginTop: S.md }}>
          <GroupLabel>{t('settings.changePassword')}</GroupLabel>
          <DarkField t={t} label={t('shared.currentPassword')} secure isDaylight={isDaylight} value={cur} onChangeText={setCur} placeholder="••••••••"
            autoComplete="current-password" textContentType="password" returnKeyType="next" />
          <DarkField t={t} label={t('shared.newPassword')} secure isDaylight={isDaylight} value={next} onChangeText={setNext} placeholder={t('shared.minChars', { min: PASSWORD_MIN_LENGTH })}
            autoComplete="new-password" textContentType="newPassword" returnKeyType="go" onSubmitEditing={changePassword}
            rules={rules} />
          <LimeCta title={t('settings.changePassword')} icon="lock" onPress={changePassword} loading={busy} disabled={!cur || !next} isDaylight={isDaylight} />
        </Group>
      ) : null}

      <Group style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 10 }}>
          <Icon name="lock" size={21} color={C.neutralIcon} />
          <Text accessibilityRole="header" style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15.5, flex: 1 }}>{t('shared.security')}</Text>
        </View>
        <Text style={{ color: C.muted, lineHeight: 20, fontSize: 14 }}>
          {t('settings.securityNote')}
        </Text>
      </Group>

    </ScrollView>
      {/* Logout always visible in the sticky footer; tapping opens the
          confirmation modal (web modal / native alert) — never clipped
          at the end of the scroll. */}
      <StickyFooter>
      {user ? (
        <Pressable accessibilityRole="button" accessibilityLabel={t('settings.logoutClearA11y')} onPress={confirmLogout} hitSlop={4}
          style={({ pressed }) => ({
            minHeight: 46, borderRadius: 999, borderWidth: 1.5, borderColor: C.ng, backgroundColor: isDaylight ? 'rgba(217,45,32,0.06)' : 'transparent',
            flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
            gap: 8, paddingHorizontal: S.md, opacity: pressed ? 0.7 : 1,
          })}>
          <Icon name="logout" size={20} color={C.ng} />
          <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.ngDark, fontSize: 16, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>
            {t('settings.logoutClear')}
          </Text>
        </Pressable>
      ) : (
        <Pressable accessibilityRole="button" accessibilityLabel={t('shared.backToSignIn')} onPress={() => goBackOrHome(router, '/login')}
          style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 48, paddingHorizontal: 4, alignSelf: 'flex-start', opacity: pressed ? 0.65 : 1 })}>
          <Icon name="arrowLeft" size={19} color={C.neutralIcon} />
          <Text style={{ color: C.text, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('shared.backToSignIn')}</Text>
        </Pressable>
      )}
      </StickyFooter>
    </KeyboardAvoidingView></Screen>
  );
}
