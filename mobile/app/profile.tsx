/** Screen 4 — Profile (GET /auth/me) */
import React, { useEffect, useState } from 'react';
import { Alert, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { User } from '../src/lib/types';
import { Card, GhostButton, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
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
        <View style={{ width: 84, height: 84, borderRadius: 42, backgroundColor: C.indigo, alignItems: 'center', justifyContent: 'center' }}>
          <Text style={{ color: '#fff', fontSize: 34, fontWeight: '900' }}>{(me?.full_name || me?.username || '?').slice(0, 1).toUpperCase()}</Text>
        </View>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', marginTop: S.sm }}>{me?.full_name || me?.username}</Text>
        <Text style={{ color: C.muted }}>@{me?.username}</Text>
        <Text style={{ color: C.cyan, fontWeight: '800', marginTop: 6 }}>{(me?.roles ?? []).join(' · ')}</Text>
      </Card>
      <Card style={{ marginTop: S.md }}>
        <Text style={{ color: C.text, fontWeight: '800', marginBottom: 6 }}>Permissions</Text>
        <Text style={{ color: C.muted, lineHeight: 21 }}>{(me?.permissions ?? []).join(', ') || '—'}</Text>
      </Card>
      <View style={{ gap: S.sm, marginTop: S.md }}>
        <GhostButton title="⚙ Settings" onPress={() => router.push('/settings')} />
        <GhostButton title="📴 Offline drafts & sync" onPress={() => router.push('/offline-drafts')} />
        <GhostButton title="🎨 Surface grade references" onPress={() => router.push('/grades')} />
        <PrimaryButton title="Log out" danger onPress={doLogout} />
      </View>
    </View></Screen>
  );
}
