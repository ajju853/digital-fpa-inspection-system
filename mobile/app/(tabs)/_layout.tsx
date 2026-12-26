import React, { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { Tabs, usePathname, useRouter } from 'expo-router';
import { Icon, IconName } from '../../src/components/icons';
import { useApp } from '../../src/lib/store';
import { api } from '../../src/lib/api';
import { BOTTOM_TABS } from '../../src/lib/tabs';
import { C, GRAD } from '../../src/theme';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

const icon = (name: IconName) => ({ color, focused }: any) => (
  <Icon name={name} size={24} color={color} strokeWidth={focused ? 2.1 : 1.8} />
);

/** Raised circular centre Scan button — the inspector's main action. */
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
          width: 58, height: 58, borderRadius: 29, marginTop: -22,
          alignItems: 'center', justifyContent: 'center',
          borderWidth: 3, borderColor: C.card,
          shadowColor: C.primary, shadowOpacity: focused ? 0.45 : 0.3,
          shadowRadius: 12, shadowOffset: { width: 0, height: 5 }, elevation: 6,
        }}>
        <Icon name="qr" size={27} color="#fff" strokeWidth={2} />
      </LinearGradient>
      <Text style={{ color: focused ? C.primary : C.faint, fontSize: 11, fontWeight: '700', marginTop: 2 }}>Scan</Text>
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
    notifications: 'Alerts', profile: 'Profile', pending: 'Review queue',
  };
  return (
    <Tabs screenOptions={{ headerStyle: { backgroundColor: C.card }, headerTintColor: C.text, headerTitleStyle: { fontWeight: '800', color: C.text, letterSpacing: -0.2 }, headerShadowVisible: false, tabBarStyle: { backgroundColor: C.card, borderTopColor: C.border, borderTopWidth: 1, height: 60 + Math.max(insets.bottom, 8), paddingBottom: Math.max(insets.bottom, 8), paddingTop: 6, shadowColor: '#0A1B33', shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: -4 }, elevation: 8 }, tabBarActiveTintColor: C.primary, tabBarInactiveTintColor: C.faint, tabBarLabelStyle: { fontSize: 11, fontWeight: '700' }, tabBarAllowFontScaling: false, tabBarBadgeStyle: { backgroundColor: C.ng, color: '#fff', fontSize: 10, fontWeight: '800' } }}>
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
