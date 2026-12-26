import React, { useEffect, useState } from 'react';
import { Tabs, usePathname, useRouter } from 'expo-router';
import { Icon, IconName } from '../../src/components/icons';
import { useApp } from '../../src/lib/store';
import { api } from '../../src/lib/api';
import { C } from '../../src/theme';

const icon = (name: IconName) => ({ color, focused }: any) => <Icon name={name} size={24} color={color} strokeWidth={focused ? 2.1 : 1.8} />;
export default function TabsLayout() {
  const { user, ready, isReviewer } = useApp(); const router = useRouter();
  const [unread, setUnread] = useState(0);
  useEffect(() => { if (ready && !user) router.replace('/login'); }, [ready, user, router]);
  const pathname = usePathname();
  // Refetch on navigation so the badge clears after reading notifications.
  useEffect(() => { if (user) api<any>('/notifications/unread-count').then((d) => setUnread(d?.count ?? d?.unread_count ?? 0)).catch(() => {}); }, [user, pathname]);
  return (
    <Tabs screenOptions={{ headerStyle: { backgroundColor: C.card }, headerTintColor: C.text, headerTitleStyle: { fontWeight: '800', color: C.text, letterSpacing: -0.2 }, headerShadowVisible: false, tabBarStyle: { backgroundColor: C.card, borderTopColor: C.border, borderTopWidth: 1, height: 68, paddingBottom: 8, paddingTop: 6, shadowColor: '#0A1B33', shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: -4 }, elevation: 8 }, tabBarActiveTintColor: C.primary, tabBarInactiveTintColor: C.faint, tabBarLabelStyle: { fontSize: 11, fontWeight: '700' }, tabBarBadgeStyle: { backgroundColor: C.ng, color: '#fff', fontSize: 10, fontWeight: '800' } }}>
      <Tabs.Screen name="index" options={{ title: 'Home', tabBarIcon: icon('home') }} />
      <Tabs.Screen name="history" options={{ title: 'History', tabBarIcon: icon('history') }} />
      <Tabs.Screen name="pending" options={{ title: isReviewer ? 'Review' : 'Pending', tabBarIcon: icon('clock') }} />
      <Tabs.Screen name="notifications" options={{ title: 'Alerts', tabBarIcon: icon('bell'), tabBarBadge: unread > 0 ? unread : undefined }} />
      <Tabs.Screen name="profile" options={{ title: 'Profile', tabBarIcon: icon('user') }} />
    </Tabs>
  );
}
