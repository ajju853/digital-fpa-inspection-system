import React, { useEffect, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { Tabs, usePathname, useRouter } from 'expo-router';
import { Icon, IconName } from '../../src/components/icons';
import { useApp } from '../../src/lib/store';
import { api } from '../../src/lib/api';
import { BOTTOM_TABS } from '../../src/lib/tabs';
import { C, GRAD } from '../../src/theme';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

const icon = (name: IconName) => ({ color, focused }: any) => (
  <Icon name={name} size={24} color={color} />
);

/** Raised circular centre Scan orb — the inspector's main action. */
function CentreScanButton({ onPress, accessibilityState }: any) {
  const focused = !!accessibilityState?.selected;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel="Scan machine QR"
      accessibilityState={accessibilityState} onPress={onPress}
      style={({ pressed }) => ({
        flex: 1, alignItems: 'center', justifyContent: 'flex-start',
        opacity: pressed ? 0.9 : 1, transform: [{ scale: pressed ? 0.96 : 1 }],
      })}>
      <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
        style={{
          width: 54, height: 54, borderRadius: 27, marginTop: -19,
          alignItems: 'center', justifyContent: 'center',
          borderWidth: 3, borderColor: C.bg,
          shadowColor: '#000000', shadowOpacity: 0.22,
          shadowRadius: 6, shadowOffset: { width: 0, height: 3 }, elevation: 4,
        }}>
        <Icon name="qr" size={26} color={C.onPrimary} strokeWidth={2} />
      </LinearGradient>
      <Text style={{ color: focused ? C.primary : C.faint, fontSize: 11, fontWeight: '600', lineHeight: 14, marginTop: 2 }}>Scan</Text>
    </Pressable>
  );
}

export default function TabsLayout() {
  const { user, ready } = useApp(); const router = useRouter();
  const [unread, setUnread] = useState(0);
  useEffect(() => { if (ready && !user) router.replace('/login'); }, [ready, user, router]);
  const pathname = usePathname();
  const insets = useSafeAreaInsets();
  // Refetch on navigation so the badge clears after reading notifications.
  useEffect(() => { if (user) api<any>('/notifications/unread-count').then((d) => setUnread(d?.count ?? d?.unread_count ?? 0)).catch(() => {}); }, [user, pathname]);
  const titles: Record<string, string> = {
    index: 'Home', history: 'History', scan: 'Scan machine QR',
    notifications: 'Notifications', profile: 'Profile', pending: 'Review queue',
  };
  // Floating dark pill: absolute, 14pt margin, radius 32, charcoal fill
  // with a hairline; lime active tint + lime centre QR orb. Screens own
  // their bottom padding so content scrolls clear of / under the pill.
  const frosted = Platform.OS === 'web'
    ? { backdropFilter: 'blur(20px) saturate(180%)', WebkitBackdropFilter: 'blur(20px) saturate(180%)' }
    : {};
  return (
    <Tabs screenOptions={{
      // Titles live in-page on tab screens; `title` options stay for
      // accessibility / document title.
      headerShown: false,
      headerStyle: { backgroundColor: C.card }, headerTintColor: C.text,
      headerTitleStyle: { fontWeight: '700', color: C.text, letterSpacing: -0.2 },
      headerShadowVisible: false,
      tabBarStyle: {
        // Constrained by the centred web shell (app/_layout.tsx); the
        // maxWidth cap keeps the pill phone-width even if the shell
        // width ever changes (560 shell - 14pt margins each side).
        position: 'absolute', left: 14, right: 14, maxWidth: 532, alignSelf: 'center',
        bottom: insets.bottom + 12,
        height: 78, paddingTop: 8, paddingBottom: 12,
        borderRadius: 32, borderTopWidth: 0,
        borderWidth: 1, borderColor: C.border,
        backgroundColor: 'rgba(30,32,30,0.92)',
        shadowColor: '#000000', shadowOpacity: 0.25, shadowRadius: 6,
        shadowOffset: { width: 0, height: 2 }, elevation: 3,
        ...frosted,
      } as any,
      tabBarActiveTintColor: C.primary, tabBarInactiveTintColor: C.faint,
      tabBarLabelStyle: { fontSize: 10, letterSpacing: -0.2, fontWeight: '600', lineHeight: 14, marginTop: 2 },
      tabBarAllowFontScaling: false,
      tabBarBadgeStyle: { backgroundColor: C.ng, color: '#121412', fontSize: 10, fontWeight: '700' },
    }}>
      {BOTTOM_TABS.map((t) => (
        <Tabs.Screen key={t.name} name={t.name}
          options={{
            title: titles[t.name],
            tabBarLabel: t.title,
            tabBarIcon: t.centre ? () => <View /> : icon(t.icon as IconName),
            ...(t.centre ? { tabBarButton: (props: any) => <CentreScanButton {...props} /> } : {}),
            ...(t.name === 'notifications' && unread > 0 ? { tabBarBadge: unread } : {}),
          }} />
      ))}
      {/* Review queue / pending drafts: reachable from Home + History,
          intentionally not a bottom tab. */}
      <Tabs.Screen name="pending" options={{ title: titles.pending, href: null }} />
    </Tabs>
  );
}
