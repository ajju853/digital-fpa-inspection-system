import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { Tabs, usePathname, useRouter } from 'expo-router';
import { Icon, IconName } from '../../src/components/icons';
import { useApp } from '../../src/lib/store';
import { api } from '../../src/lib/api';
import { BOTTOM_TABS } from '../../src/lib/tabs';
import { C, FONT, GRAD } from '../../src/theme';
import { useTheme } from '../../src/lib/themeContext';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { TAB_BAR_BOTTOM_GAP, TAB_BAR_SIDE_GAP, useLayout } from '../../src/lib/layout';
import type { TranslationKey, Translator } from '../../src/i18n';

/**
 * Tab-switch performance (2026-12-28):
 * - Icon components, titles and every options object below are stable
 *   (module-level or useMemo). Previously this layout re-rendered on every
 *   pathname change and rebuilt screenOptions + all Tabs.Screen options +
 *   tabBarIcon closures each time, which changed every route descriptor
 *   identity and defeated React Navigation's memoised TabScene — so all
 *   already-loaded tab screens re-rendered on every tab switch.
 * - `lazy: true` (already the RN7 default, now explicit): a tab screen
 *   mounts on first visit only, keeping first paint / login -> Home fast.
 * - `freezeOnBlur: true`: inactive tab screens are suspended from
 *   re-rendering (react-native-screens >= 3.16; iOS/Android, no-op on web)
 *   until refocused, when queued updates flush. Safe here because
 *   Home/History/Alerts/Pending all reload via useFocusEffect, Profile is
 *   static per session, and the Scan tab holds no live camera (camera
 *   routes live on the root stack). State/scroll are preserved, unlike
 *   unmountOnBlur — deliberately NOT used: remounting History/Home lists
 *   (and refetching) on every return switch would feel slower and lose
 *   scroll position/filter state; the memory cost is 6 lightweight screens.
 * - `animation: 'none'` (already the default, now explicit): no fade/shift
 *   transition work or perceived delay between tabs.
 * - Badge fetch is throttled (see below) instead of one network request
 *   per navigation.
 */
const TITLE_KEYS: Record<string, TranslationKey> = {
  index: 'tabs.home', history: 'tabs.history', scan: 'shared.scanMachineQr',
  notifications: 'tabs.notifications', profile: 'tabs.profile', pending: 'shared.reviewQueue',
};
/** Short tab-bar labels (Notifications truncates in the 5-tab pill). */
const LABEL_KEYS: Record<string, TranslationKey> = {
  index: 'tabs.home', history: 'tabs.history', scan: 'tabs.scan',
  notifications: 'tabs.alerts', profile: 'tabs.profile',
};

/** Stable tabBarIcon components, built once — not per layout render. */
const TAB_ICONS: Record<string, ({ color }: any) => React.JSX.Element> =
  Object.fromEntries(BOTTOM_TABS.map((tab) => [
    tab.name,
    tab.centre
      ? () => <View />
      : ({ color }: any) => <Icon name={tab.icon as IconName} size={24} color={color} />,
  ]));

/** Minimum gap between badge refreshes triggered by plain navigation. */
const BADGE_REFRESH_MS = 30_000;

/** Raised circular centre Scan orb — the inspector's main action. */
function CentreScanButton({ onPress, accessibilityState, orbSize = 54, labelFontSize = 11, hideLabel = false, t }: any & { t: Translator }) {
  const focused = !!accessibilityState?.selected;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={t('shared.scanMachineQr')}
      accessibilityState={accessibilityState} onPress={onPress}
      style={({ pressed }) => ({
        flex: 1, alignItems: 'center', justifyContent: 'flex-start',
        opacity: pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.96 : 1 }],
      })}>
      <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
        style={{
          width: orbSize, height: orbSize, borderRadius: orbSize / 2, marginTop: -(orbSize - 35),
          alignItems: 'center', justifyContent: 'center',
          borderWidth: 3, borderColor: C.bg,
          shadowColor: '#000000', shadowOpacity: 0.22,
          shadowRadius: 6, shadowOffset: { width: 0, height: 3 }, elevation: 4,
        }}>
        <Icon name="qr" size={26} color={C.onPrimary} strokeWidth={2} />
      </LinearGradient>
      {hideLabel ? null : <Text maxFontSizeMultiplier={1.3} style={{ color: focused ? C.accentText : C.faint, fontSize: labelFontSize, fontFamily: FONT.semibold, fontWeight: '600', lineHeight: 14, marginTop: 2 }}>{t('tabs.scan')}</Text>}
    </Pressable>
  );
}

export default function TabsLayout() {
  const { user, ready, t } = useApp(); const router = useRouter();
  const [unread, setUnread] = useState(0);
  useEffect(() => { if (ready && !user) router.replace('/login'); }, [ready, user, router]);
  const pathname = usePathname();
  const insets = useSafeAreaInsets(); const layout = useLayout();
  // C is a mutated-in-place palette (theme.ts); subscribing to mode makes
  // the memos below rebuild on Obsidian <-> Daylight switches only.
  const { mode } = useTheme();
  const userId = user?.id ?? null;

  // Badge: refetch on login, when leaving Alerts (so it clears after
  // reading — the one transition where freshness matters), and at most
  // once per BADGE_REFRESH_MS on other navigation. Previously every
  // pathname change (each tab switch, each stack push) fired a request,
  // and out-of-order responses could resurrect a stale count.
  const lastBadgeFetchRef = useRef(0);
  const prevPathRef = useRef<string | null>(null);
  const badgeSeqRef = useRef(0);
  const badgeUserRef = useRef<string | null>(null);
  useEffect(() => {
    const prevPath = prevPathRef.current;
    prevPathRef.current = pathname;
    // Account switch without an intervening logout: never show (or
    // throttle against) the previous user's badge.
    if (badgeUserRef.current !== userId) {
      badgeUserRef.current = userId;
      lastBadgeFetchRef.current = 0;
      setUnread((n) => (n === 0 ? n : 0));
    }
    if (!userId) {
      badgeSeqRef.current += 1; // drop any in-flight response
      lastBadgeFetchRef.current = 0;
      setUnread((n) => (n === 0 ? n : 0));
      return;
    }
    const leavingAlerts = prevPath === '/notifications' && pathname !== '/notifications';
    const now = Date.now();
    if (!leavingAlerts && now - lastBadgeFetchRef.current < BADGE_REFRESH_MS) return;
    lastBadgeFetchRef.current = now;
    const seq = ++badgeSeqRef.current;
    api<any>('/notifications/unread-count')
      .then((d) => {
        if (seq !== badgeSeqRef.current) return; // superseded / logged out
        const count = d?.count ?? d?.unread_count ?? 0;
        setUnread((n) => (n === count ? n : count)); // no re-render if same
      })
      .catch(() => { /* keep last known badge; next window retries */ });
  }, [userId, pathname]);

  const { tabBarHeight, tabLabelFontSize, scanOrbSize, isShortHeight } = layout;
  const bottomInset = insets.bottom;

  // Floating dark pill: absolute, 14pt margin, radius 32, charcoal fill
  // with a hairline; lime active tint + lime centre QR orb. Screens own
  // their bottom padding so content scrolls clear of / under the pill.
  const screenOptions = useMemo(() => ({
    // Titles live in-page on tab screens; `title` options stay for
    // accessibility / document title.
    headerShown: false,
    headerStyle: { backgroundColor: C.card }, headerTintColor: C.text,
    headerTitleStyle: { fontFamily: FONT.heading, fontWeight: '700' as const, color: C.text, letterSpacing: -0.2 },
    headerShadowVisible: false,
    lazy: true,
    freezeOnBlur: true,
    animation: 'none' as const,
    tabBarStyle: {
      // Constrained by the centred web shell (app/_layout.tsx); the
      // maxWidth cap keeps the pill phone-width even if the shell
      // width ever changes (560 shell - 14pt margins each side).
      position: 'absolute' as const, left: TAB_BAR_SIDE_GAP, right: TAB_BAR_SIDE_GAP, maxWidth: 532, alignSelf: 'center' as const,
      bottom: bottomInset + TAB_BAR_BOTTOM_GAP,
      height: tabBarHeight, paddingTop: 8, paddingBottom: 12,
      borderRadius: 32, borderTopWidth: 0,
      borderWidth: 1, borderColor: C.border,
      backgroundColor: C.tabBarBg,
      shadowColor: '#000000', shadowOpacity: 0.25, shadowRadius: 6,
      shadowOffset: { width: 0, height: 2 }, elevation: 3,
      ...(Platform.OS === 'web'
        ? { backdropFilter: 'blur(20px) saturate(180%)', WebkitBackdropFilter: 'blur(20px) saturate(180%)' }
        : {}),
    } as any,
    tabBarActiveTintColor: C.accentText, tabBarInactiveTintColor: C.faint,
    tabBarLabelStyle: { fontSize: tabLabelFontSize, letterSpacing: -0.2, fontFamily: FONT.semibold, fontWeight: '600' as const, lineHeight: 14, marginTop: 2 },
    tabBarAllowFontScaling: false, // dense chrome: labels must not wrap/clip at large font scales; body text scales freely
    tabBarHideOnKeyboard: true,
    tabBarBadgeStyle: { backgroundColor: C.ng, color: C.onNg, fontSize: 10, fontFamily: FONT.semibold, fontWeight: '600' as const },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mode: C palette swap
  }), [bottomInset, tabBarHeight, tabLabelFontSize, mode]);

  // Per-tab options without the badge: stable across badge updates, so a
  // badge change re-renders only the Alerts descriptor, not every scene.
  const baseOptions = useMemo(() => Object.fromEntries(BOTTOM_TABS.map((tab) => [tab.name, {
    title: t(TITLE_KEYS[tab.name]),
    tabBarLabel: t(LABEL_KEYS[tab.name]),
    tabBarIcon: TAB_ICONS[tab.name],
    ...(tab.centre ? { tabBarButton: (props: any) => <CentreScanButton {...props} t={t} orbSize={scanOrbSize} labelFontSize={tabLabelFontSize + 1} hideLabel={isShortHeight} /> } : {}),
  }])), [scanOrbSize, tabLabelFontSize, isShortHeight, t]);
  const pendingOptions = useMemo(() => ({ title: t('shared.reviewQueue'), href: null } as const), [t]);

  const alertsOptions = useMemo(
    () => (unread > 0 ? { ...baseOptions.notifications, tabBarBadge: unread } : baseOptions.notifications),
    [baseOptions, unread],
  );

  return (
    <Tabs screenOptions={screenOptions}>
      {BOTTOM_TABS.map((tab) => (
        <Tabs.Screen key={tab.name} name={tab.name}
          options={tab.name === 'notifications' ? alertsOptions : baseOptions[tab.name]} />
      ))}
      {/* Review queue / pending drafts: reachable from Home + History,
          intentionally not a bottom tab. */}
      <Tabs.Screen name="pending" options={pendingOptions} />
    </Tabs>
  );
}
