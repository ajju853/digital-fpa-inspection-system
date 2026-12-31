/** Screen 5 — Machine Pass / Profile (GET /auth/me, Obsidian Lime).
 * DEF-014: this screen lives ONLY under (tabs) so /profile always
 * renders inside the tab navigator with the tab bar.
 * Stacked white identity card + lime Machine QR card. There is no
 * machine linked to the user profile, so the lime card shows the real
 * user/role with an honest placeholder and a Scan CTA — never a fake
 * machine, template, area or QR code. Stat blocks are real on-device
 * pending-sync counts. Menu, language and guarded logout preserved. */
import React, { memo, useCallback, useMemo, useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { User } from '../../src/lib/types';
import { formatRoles } from '../../src/lib/format';
import { Screen, Skeleton } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { LOCALE_OPTIONS, Locale, translate } from '../../src/i18n';
import type { TranslationKey } from '../../src/i18n';
import { C, FONT, S } from '../../src/theme';
import { useLogoutFlow } from '../../src/components/useLogoutFlow';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useLayout, useTabBarInset } from '../../src/lib/layout';
import { canInspect as canInspectUser, inspectBlockedCopy } from '../../src/lib/roles';
import { useTheme } from '../../src/lib/themeContext';

const INK = '#121412'; // black text/icon on lime & white
const ON_WHITE_MUTED = '#4A4F4A';

// One icon style for all three rows: simple straight-line monoline
// glyphs (sliders / clipboard / list-checks) at one size + stroke.
// The old cog / wifi-off / layers glyphs are dense arc paths that
// rendered tiny and emoji-like on Android — mismatched optical size.
const MENU: { icon: IconName; labelKey: TranslationKey; href: string; hintKey?: TranslationKey }[] = [
  { icon: 'sliders', labelKey: 'settings.title', href: '/settings', hintKey: 'profile.menuSettingsHint' },
  { icon: 'clipboard', labelKey: 'offline.title', href: '/offline-drafts' },
  { icon: 'template', labelKey: 'profile.menuGradeRefs', href: '/grades', hintKey: 'profile.menuGradeHint' },
];

const LANG_LABEL: Record<string, string> = { en: 'EN', hi: 'हिन्दी', mr: 'मराठी' };

/** Memoized rows/blocks: the app store context re-renders this screen
 * on any store change (pending-sync counts etc.), but unchanged
 * menu/language/stat subtrees skip re-render. `isDaylight` busts the
 * memo on theme switch because palette `C` is mutated in place. */
const StatBlock = memo(function StatBlock({ label, value, highlight, isDaylight }: {
  label: string; value: number; highlight: boolean; isDaylight: boolean;
}) {
  void isDaylight;
  return (
    <View accessible accessibilityLabel={`${label}: ${value}`}
      style={{
        flex: 1, paddingHorizontal: 14, paddingVertical: 10,
        backgroundColor: highlight ? C.amberBg : 'transparent',
      }}>
      <Text style={{ color: highlight ? C.amberDark : C.text, fontSize: 26, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>
        {value}
      </Text>
      <Text numberOfLines={1} style={{ color: highlight ? C.amberDark : C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 3, lineHeight: 16 }}>
        {label}
      </Text>
    </View>
  );
});

const MenuRow = memo(function MenuRow({ icon, label, href, first, hint, hintTone, isDaylight, onNavigate }: {
  icon: IconName; label: string; href: string; first: boolean;
  hint?: string; hintTone?: 'muted' | 'ok' | 'amber';
  isDaylight: boolean; onNavigate: (href: string) => void;
}) {
  void isDaylight;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={() => onNavigate(href)}
      style={({ pressed }) => ({
        flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 52, paddingVertical: 3,
        opacity: pressed ? 0.7 : 1, borderTopWidth: first ? 0 : 1, borderTopColor: C.border,
      })}>
      <View style={{ width: 32, height: 32, borderRadius: 9, backgroundColor: C.surfaceMuted, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
        <Icon name={icon} size={20} color={C.neutralIcon} />
      </View>
      <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 15.5, flex: 1, lineHeight: 20 }} numberOfLines={2} ellipsizeMode="tail">{label}</Text>
      {hint ? (
        <View style={hintTone === 'ok' || hintTone === 'amber'
          ? { borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2.5, flexShrink: 0, backgroundColor: hintTone === 'ok' ? C.okBg : C.amberBg }
          : { flexShrink: 0 }}>
          <Text numberOfLines={1} style={{ color: hintTone === 'ok' ? C.okDark : hintTone === 'amber' ? C.amberDark : C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{hint}</Text>
        </View>
      ) : null}
      <Icon name="chevronRight" size={20} color={C.muted} />
    </Pressable>
  );
});

const LanguageOption = memo(function LanguageOption({ code, labelKey, selected, isDaylight, onSelect }: {
  code: Locale; labelKey: (typeof LOCALE_OPTIONS)[number]['labelKey']; selected: boolean; isDaylight: boolean;
  onSelect: (code: Locale) => void;
}) {
  return (
    <Pressable accessibilityRole="radio"
      accessibilityLabel={translate(code, labelKey)}
      accessibilityState={{ selected }}
      onPress={() => onSelect(code)}
      style={({ pressed }) => ({
        flex: 1, minHeight: 48, borderRadius: 999, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 5,
        paddingHorizontal: 6, backgroundColor: selected ? (isDaylight ? '#121412' : '#FFFFFF') : 'transparent',
        opacity: pressed && !selected ? 0.6 : 1,
      })}>
      {selected ? <Icon name="check" size={13} color={isDaylight ? '#FFFFFF' : '#121412'} /> : null}
      <Text style={{ color: selected ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted, fontFamily: code === 'en' ? FONT.semibold : FONT.devanagariSemibold, fontWeight: selected ? '700' : '500', fontSize: 14, textAlign: 'center' }}>
        {LANG_LABEL[code] ?? code}
      </Text>
    </Pressable>
  );
});

export default function Profile() {
  const { user, pendingSync, lang, setLang, t, canInspect, online } = useApp();
  const router = useRouter(); const confirmLogout = useLogoutFlow(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset(); const layout = useLayout(); const { isDaylight } = useTheme();
  const [me, setMe] = useState<User | null>(user); const [loading, setLoading] = useState(!user);
  // Tab screens stay mounted: a mount-only /auth/me kept a stale
  // role/name for the whole session. Refetch on focus, but throttled
  // (60s, same user) and deduped in-flight, so tab-hopping is free.
  // An unchanged payload keeps the previous object identity, so the
  // screen does not re-render when nothing actually changed.
  const meFetchRef = useRef<{ userId: string; at: number; inFlight: boolean }>({ userId: '', at: 0, inFlight: false });
  const userId = user?.id ?? '';
  useFocusEffect(useCallback(() => {
    const f = meFetchRef.current;
    if (f.inFlight || (f.userId === userId && Date.now() - f.at < 60_000)) return;
    f.inFlight = true;
    api<User>('/auth/me')
      .then((fresh) => {
        f.userId = userId; f.at = Date.now();
        setMe((prev) => (prev && fresh
          && prev.id === fresh.id && prev.username === fresh.username
          && prev.full_name === fresh.full_name && prev.is_active === fresh.is_active
          && (prev.roles ?? []).join(',') === (fresh.roles ?? []).join(',')
          ? prev : fresh));
      })
      .catch(() => {})
      .finally(() => { f.inFlight = false; setLoading(false); });
  }, [userId]));
  const onNavigate = useCallback((href: string) => { router.push(href as any); }, [router]);
  const onScan = useCallback(() => { router.push('/(tabs)/scan' as any); }, [router]);
  const contentStyle = useMemo(() => ({ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const }), [insets.top, tabBarInset]);
  const doLogout = confirmLogout; // pending-sync aware: warns with counts, sync-or-discard
  if (loading) return <Screen><View style={{ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset }}><Skeleton height={140} /><Skeleton /></View></Screen>;
  const rawName = me?.full_name || me?.username || '—';
  const isDemo = /\(DEMO\)\s*$/i.test(rawName) || (me?.username ?? '').startsWith('demo.');
  const displayName = rawName.replace(/\s*\(DEMO\)\s*$/i, '').trim() || rawName;
  const monogram = displayName.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
  const roleLabel = formatRoles(me?.roles ?? []);
  // Role card follows the fresh /auth/me user (me), not only the cached
  // store user: a permission/role change must not keep showing the
  // inspector Scan card (or label a non-admin as Administrator).
  const profileUser = me ?? user;
  const showScanCard = me ? canInspectUser(me) : canInspect;
  const blockedCopy = inspectBlockedCopy(profileUser);
  const isActive = me?.is_active !== false;
  const cardBg = isDaylight ? '#121412' : '#1C1F1C';
  return (
    <Screen><ScrollView contentContainerStyle={contentStyle}>
      <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 10 }}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" style={{ color: C.text, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 28 }}>
            {t('profile.title')}
          </Text>
          <Text numberOfLines={1} style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.body, lineHeight: 17, marginTop: 1 }}>
            {t('profile.subtitle')}
          </Text>
        </View>
        <View accessible accessibilityLabel={online ? t('profile.online') : t('profile.offline')}
          style={{ flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: 5, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 4, marginTop: 4, borderWidth: 1,
            backgroundColor: online ? C.okBg : C.amberBg, borderColor: online ? C.ok : C.amber }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: online ? C.ok : C.amber }} />
          <Text style={{ color: online ? C.okDark : C.amberDark, fontSize: 9.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8 }}>{online ? t('profile.onlineBadge') : t('profile.offlineBadge')}</Text>
        </View>
      </View>

      {/* Option A — Obsidian dark identity card (both themes) */}
      <View style={{
        backgroundColor: cardBg, borderRadius: 24, padding: layout.isNarrow ? 14 : 16, marginTop: S.sm,
        flexDirection: 'row', alignItems: 'center', gap: 13,
        borderWidth: isDaylight ? 0 : 1, borderColor: 'rgba(255,255,255,0.12)',
        shadowColor: '#000', shadowOpacity: isDaylight ? 0.18 : 0.22, shadowRadius: isDaylight ? 12 : 6,
        shadowOffset: { width: 0, height: 2 }, elevation: isDaylight ? 4 : 2,
      }}>
        <View accessible accessibilityLabel={t('profile.photoPlaceholder', { name: displayName })}
          style={{ width: 52, height: 52, borderRadius: 26, backgroundColor: '#1F231F', borderWidth: 2, borderColor: '#DCFF00', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: '#DCFF00', fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', includeFontPadding: Platform.OS === 'android' ? false : undefined }}>{monogram}</Text>
          <View style={{ position: 'absolute', right: -1, bottom: -1, width: 12, height: 12, borderRadius: 6, backgroundColor: isActive ? '#22C55E' : '#8A8F8A', borderWidth: 2, borderColor: cardBg }} />
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <Text numberOfLines={1} style={{ color: '#A6ABA6', fontSize: 9.5, letterSpacing: 1.2, fontFamily: FONT.medium, fontWeight: '500', flex: 1 }}>{showScanCard ? t('profile.operatorPass') : t('profile.adminPass')}</Text>
            <View accessible accessibilityLabel={isActive ? t('profile.active') : t('profile.inactive')} style={{ flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: 5, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 3, borderWidth: 1,
              backgroundColor: isActive ? 'rgba(34,197,94,0.14)' : 'rgba(138,143,138,0.14)', borderColor: isActive ? 'rgba(34,197,94,0.34)' : 'rgba(138,143,138,0.34)' }}>
              <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: isActive ? '#4ADE80' : '#8A8F8A' }} />
              <Text style={{ color: isActive ? '#4ADE80' : '#A6ABA6', fontSize: 9, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8 }}>{isActive ? t('profile.activeBadge') : t('profile.inactiveBadge')}</Text>
            </View>
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 2 }}>
            <Text style={{ color: '#FFFFFF', fontSize: layout.isNarrow ? 18 : 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, flexShrink: 1, lineHeight: 24 }} numberOfLines={2} ellipsizeMode="tail">{displayName}</Text>
            {isDemo ? (<View style={{ backgroundColor: 'rgba(255,255,255,0.12)', borderRadius: 999, paddingHorizontal: 7, paddingVertical: 2, flexShrink: 0 }}><Text style={{ color: '#E5E8E5', fontSize: 9.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6 }}>DEMO</Text></View>) : null}
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginTop: 4 }}>
            {roleLabel ? <Text accessible accessibilityLabel={t('profile.roleA11y', { role: roleLabel })} style={{ color: '#C5CCC7', fontSize: 12.5, fontFamily: FONT.medium }} numberOfLines={1} ellipsizeMode="tail">{roleLabel}</Text> : null}
            {me?.username ? (<View style={{ backgroundColor: 'rgba(220,255,0,0.12)', borderWidth: 1, borderColor: 'rgba(220,255,0,0.28)', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, maxWidth: '100%' }}><Text numberOfLines={1} ellipsizeMode="tail" style={{ color: '#DCFF00', fontSize: 10.5, fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'] }}>@{me.username}</Text></View>) : null}
          </View>
        </View>
      </View>

      {/* Second card — role-aware: inspectors get the lime Machine QR card;
          A user who cannot inspect gets a calm dark explainer, no
          scan hero (admin work lives on the Web Portal). Clean 12px dark
          gap below the identity card — no overlap seam / peeking corners. */}
      {showScanCard ? (
      <View style={{
        backgroundColor: C.primary, borderRadius: 28, padding: 16, marginTop: 12,
        shadowColor: '#000', shadowOpacity: 0.22, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 2,
      }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <Text numberOfLines={1} style={{ color: INK, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 1.3, flex: 1 }}>{t('profile.traceability')}</Text>
          <View style={{ backgroundColor: INK, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3, flexShrink: 0 }}>
            <Text style={{ color: C.white, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4 }}>{t('profile.notLinked')}</Text>
          </View>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md, marginTop: 8 }}>
          <View accessible accessibilityLabel={t('profile.noMachineQrA11y')}
            style={{
              width: layout.isNarrow ? 48 : 56, height: layout.isNarrow ? 48 : 56, borderRadius: 14, flexShrink: 0,
              backgroundColor: 'rgba(255,255,255,0.52)',
              borderWidth: 1.5, borderStyle: 'dashed', borderColor: 'rgba(18,20,18,0.55)',
              alignItems: 'center', justifyContent: 'center',
            }}>
            <Icon name="qr" size={30} color={INK} />
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text numberOfLines={1} style={{ color: INK, fontSize: layout.isNarrow ? 18 : 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>{t('profile.machineQr')}</Text>
            <Text style={{ color: INK, fontSize: 13, fontFamily: FONT.body, lineHeight: 18, marginTop: 2 }}>
              {t('profile.noMachineLinked')}
            </Text>
          </View>
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel={t('shared.scanMachineQr')} onPress={onScan}
          style={({ pressed }) => ({
            marginTop: 10, minHeight: 48, borderRadius: 999, backgroundColor: INK,
            flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
            paddingLeft: 20, paddingRight: 6, opacity: pressed ? 0.88 : 1,
            transform: [{ scale: pressed ? 0.988 : 1 }],
          })}>
          <Text style={{ color: C.white, fontSize: 15.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('shared.scanMachineQr')}</Text>
          <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: C.primary, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="arrowRight" size={20} color={INK} />
          </View>
        </Pressable>
      </View>
      ) : (
      <View style={{
        backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
        borderRadius: 24, padding: 16, marginTop: 12,
      }}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: S.md }}>
          <View accessible accessibilityLabel={blockedCopy.kind === 'admin' ? t('profile.adminAccount') : t('shared.blockedRestrictedTitle')}
            style={{
              width: 44, height: 44, borderRadius: 12, flexShrink: 0,
              backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border,
              alignItems: 'center', justifyContent: 'center',
            }}>
            <Icon name="tv" size={22} color={C.text} />
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2 }}>{blockedCopy.kind === 'admin' ? t('profile.adminAccount') : t('shared.blockedRestrictedTitle')}</Text>
            <Text style={{ color: C.muted, fontSize: 13, fontFamily: FONT.body, lineHeight: 18, marginTop: 3 }}>
              {blockedCopy.kind === 'admin'
                ? t('profile.adminHint')
                : t('shared.blockedRestrictedHint')}
            </Text>
          </View>
        </View>
        {blockedCopy.kind === 'admin' ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 7, marginTop: 12 }}>
            <Text numberOfLines={1} style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1, includeFontPadding: false }}>{t('profile.startFpaRoles')}</Text>
            <View style={{ backgroundColor: '#121412', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2.5, flexShrink: 0 }}>
              <Text numberOfLines={1} style={{ color: '#DCFF00', fontSize: 10, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.6, includeFontPadding: false }}>{t('profile.readOnlyBadge')}</Text>
            </View>
          </View>
        ) : null}
      </View>
      )}

      {/* Real on-device stat blocks */}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: S.md, marginBottom: 6 }}>
        <Text accessibilityRole="header" style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, flex: 1 }}>
          {t('profile.onThisDevice')}
        </Text>
        <View accessible accessibilityLabel={pendingSync.total === 0 ? t('profile.allSynced') : t('profile.pendingSyncCount', { count: pendingSync.total })}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 0 }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: pendingSync.total === 0 ? C.ok : C.amber }} />
          <Text style={{ color: pendingSync.total === 0 ? C.okDark : C.amberDark, fontSize: 10, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8 }}>
            {pendingSync.total === 0 ? t('profile.allSyncedBadge') : t('profile.pendingSyncBadge', { count: pendingSync.total })}
          </Text>
        </View>
      </View>
      <View style={{ flexDirection: 'row', backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, overflow: 'hidden' }}>
        <StatBlock label={t('status.PENDING')} value={pendingSync.total} highlight={pendingSync.total > 0} isDaylight={isDaylight} />
        <View style={{ width: 1, backgroundColor: C.border, marginVertical: 10 }} />
        <StatBlock label={t('shared.drafts')} value={pendingSync.drafts} highlight={pendingSync.drafts > 0} isDaylight={isDaylight} />
        <View style={{ width: 1, backgroundColor: C.border, marginVertical: 10 }} />
        <StatBlock label={t('profile.statQueuedOps')} value={pendingSync.outbox + pendingSync.voice} highlight={pendingSync.outbox + pendingSync.voice > 0} isDaylight={isDaylight} />
      </View>

      {/* Dark grouped menu */}
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 24, paddingHorizontal: 18, paddingVertical: 2, marginTop: S.md }}>
        {MENU.map(({ icon, labelKey, href, hintKey }, i) => (
          <MenuRow key={href} icon={icon} label={t(labelKey)} href={href} first={i === 0}
            hint={href === '/offline-drafts'
              ? (pendingSync.total === 0 ? t('profile.menuSynced') : t('profile.pendingSyncBadge', { count: pendingSync.total }))
              : hintKey ? t(hintKey) : undefined}
            hintTone={href === '/offline-drafts' ? (pendingSync.total === 0 ? 'ok' : 'amber') : 'muted'}
            isDaylight={isDaylight} onNavigate={onNavigate} />
        ))}
      </View>

      {/* Language — lime-active segmented */}
      <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, marginTop: S.md, marginBottom: 6, marginLeft: 4 }}>
        {t('profile.languageHeading')}
      </Text>
      <View style={{ flexDirection: 'row', backgroundColor: C.card2, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 4 }}
        accessibilityRole="radiogroup" accessibilityLabel={t('language.title')}>
        {LOCALE_OPTIONS.map(({ code, labelKey }) => (
          <LanguageOption key={code} code={code} labelKey={labelKey}
            selected={lang === code} isDaylight={isDaylight} onSelect={setLang} />
        ))}
      </View>
      <Text style={{ color: C.faint, fontSize: 11.5, fontFamily: FONT.body, lineHeight: 16, marginTop: 6, marginLeft: 6 }}>
        {t('profile.languageNote')}
      </Text>

      {/* Guarded logout — red outline */}
      <Pressable accessibilityRole="button" accessibilityLabel={t('shared.logout')} onPress={doLogout}
        style={({ pressed }) => ({
          marginTop: 12, minHeight: 52, borderRadius: 999, borderWidth: 1.5, borderColor: C.ng,
          backgroundColor: isDaylight ? 'rgba(217,45,32,0.06)' : 'transparent',
          flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
          gap: 8, opacity: pressed ? 0.7 : 1,
        })}>
        <Icon name="logout" size={20} color={C.ng} />
        <Text maxFontSizeMultiplier={1.3} style={{ color: C.ngDark, fontSize: 16, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('shared.logout')}</Text>
      </Pressable>
      <Text style={{ color: C.faint, fontSize: 10.5, fontFamily: FONT.mono, letterSpacing: 0.4, textAlign: 'center', marginTop: 12 }}>
        {t('profile.versionFooter')}
      </Text>
    </ScrollView></Screen>
  );
}
