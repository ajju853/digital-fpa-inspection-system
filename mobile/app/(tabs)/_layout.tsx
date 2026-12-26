import React, { useEffect, useState } from 'react';
import { Tabs, useRouter } from 'expo-router';
import { Text } from 'react-native';
import { useApp } from '../../src/lib/store';
import { api } from '../../src/lib/api';
import { C } from '../../src/theme';

const icon = (g: string) => ({ color }: any) => <Text style={{ fontSize: 20, color }}>{g}</Text>;
export default function TabsLayout() {
  const { user, ready, isReviewer } = useApp(); const router = useRouter();
  const [unread, setUnread] = useState(0);
  useEffect(() => { if (ready && !user) router.replace('/login'); }, [ready, user, router]);
  useEffect(() => { if (user) api<any>('/notifications/unread-count').then((d) => setUnread(d?.count ?? d?.unread_count ?? 0)).catch(() => {}); }, [user]);
  return (
    <Tabs screenOptions={{ headerStyle: { backgroundColor: C.ink }, headerTintColor: C.text, headerTitleStyle: { fontWeight: '800' }, tabBarStyle: { backgroundColor: C.ink2, borderTopColor: C.border, height: 64, paddingBottom: 8 }, tabBarActiveTintColor: C.cyan, tabBarInactiveTintColor: C.faint }}>
      <Tabs.Screen name="index" options={{ title: 'Home', tabBarIcon: icon('⌂') }} />
      <Tabs.Screen name="history" options={{ title: 'History', tabBarIcon: icon('☰') }} />
      <Tabs.Screen name="pending" options={{ title: isReviewer ? 'Review' : 'Pending', tabBarIcon: icon('◐') }} />
      <Tabs.Screen name="notifications" options={{ title: 'Alerts', tabBarIcon: icon('🔔'), tabBarBadge: unread > 0 ? unread : undefined }} />
      <Tabs.Screen name="profile" options={{ title: 'Profile', tabBarIcon: icon('👤') }} />
    </Tabs>
  );
}
