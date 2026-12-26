/** Screen 4 — Profile (GET /auth/me) */
import React, { useEffect, useState } from 'react';
import { Alert, Pressable, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { User } from '../src/lib/types';
import { Card, IconTile, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
import { Icon, IconName } from '../src/components/icons';
import { LinearGradient } from 'expo-linear-gradient';
import { GRAD_HERO } from '../src/theme';
import { C, S } from '../src/theme';

export default function Profile() {
  const { user, logout } = useApp(); const router = useRouter();
  const [me, setMe] = useState<User | null>(user); const [loading, setLoading] = useState(!user);
  useEffect(() => { api<User>('/auth/me').then(setMe).catch(() => {}).finally(() => setLoading(false)); }, []);
  const doLogout = () => Alert.alert('Log out?', 'Local drafts, sync queue and tokens will be cleared from this device.', [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Log out', style: 'destructive', onPress: async () => { await logout(); router.replace('/login'); } }]);
  if (loading) return <Screen><View style={{ padding: S.md }}><Skeleton height={140} /><Skeleton /></View></Screen>;
  return (
    <Screen><View style={{ padding: S.md }}>
      <Card style={{ alignItems: 'center', paddingVertical: S.lg }}>
        <LinearGradient colors={[...GRAD_HERO]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
          style={{ width: 84, height: 84, borderRadius: 42, alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: '#E7F0FE' }}>
          <Text style={{ color: '#fff', fontSize: 34, fontWeight: '900' }}>{(me?.full_name || me?.username || '?').slice(0, 1).toUpperCase()}</Text>
        </LinearGradient>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4, marginTop: S.md }} numberOfLines={1} ellipsizeMode="tail">{me?.full_name || me?.username}</Text>
        <Text style={{ color: C.muted, marginTop: 2 }} numberOfLines={1} ellipsizeMode="tail">@{me?.username}</Text>
        {(me?.roles ?? []).length ? (
          <View style={{ backgroundColor: '#E7F0FE', borderWidth: 1, borderColor: '#B9D2FB', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5, marginTop: 10 }}>
            <Text style={{ color: C.primaryDeep, fontWeight: '800', fontSize: 11, letterSpacing: 0.6 }}>{(me?.roles ?? []).join(' · ').toUpperCase()}</Text>
          </View>
        ) : null}
      </Card>
      <Card style={{ marginTop: S.md }}>
        <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Permissions</Text>
        <Text style={{ color: C.muted, lineHeight: 21 }}>{(me?.permissions ?? []).join(', ') || '—'}</Text>
      </Card>
      <Card style={{ marginTop: S.md, paddingVertical: 4 }}>
        {([
          ['gear', 'Settings', '/settings'],
          ['wifiOff', 'Offline drafts & sync', '/offline-drafts'],
          ['layers', 'Surface grade references', '/grades'],
        ] as [IconName, string, string][]).map(([icon, label, href], i) => (
          <Pressable key={href} accessibilityRole="button" accessibilityLabel={label} onPress={() => router.push(href as any)}
            style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 60, paddingVertical: 8, opacity: pressed ? 0.7 : 1, borderTopWidth: i ? 1 : 0, borderTopColor: C.surfaceMuted })}>
            <IconTile name={icon} size={42} iconSize={21} />
            <Text style={{ color: C.text, fontWeight: '700', fontSize: 15, flex: 1 }}>{label}</Text>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Pressable>
        ))}
      </Card>
      <View style={{ marginTop: S.md }}>
        <PrimaryButton title="Log out" icon="logout" danger onPress={doLogout} />
      </View>
    </View></Screen>
  );
}
