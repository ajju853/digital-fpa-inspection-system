/** Screen 26 — Notifications */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { api } from '../../src/lib/api';
import { AppNotification } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, Screen, Skeleton } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';

export default function Notifications() {
  const [items, setItems] = useState<AppNotification[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const d = await api<any>('/notifications'); setItems(d.data ?? d ?? []); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const markRead = async (id: string) => { setItems((p) => p.map((n) => (n.id === id ? { ...n, is_read: true } : n))); try { await api(`/notifications/${id}/read`, { method: 'POST' }); } catch { load(); } };
  const markAll = async () => { setItems((p) => p.map((n) => ({ ...n, is_read: true }))); try { await api('/notifications/read-all', { method: 'POST' }); } catch { load(); } };
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(n) => n.id} contentContainerStyle={{ padding: S.md }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.cyan} />}
        ListHeaderComponent={<>{error ? <ErrorBox message={error} onRetry={load} /> : null}
          {items.some((n) => !n.is_read) ? <View style={{ marginBottom: S.md }}><GhostButton title="Mark all read" onPress={markAll} /></View> : null}</>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : <EmptyState glyph="🔔" title="No notifications" hint="Approvals, rejections and review requests will appear here." />}
        renderItem={({ item }) => (
          <Pressable onPress={() => markRead(item.id)}>
            <Card style={{ marginBottom: S.sm, borderColor: item.is_read ? C.border : C.cyan + '88' }}>
              <Text style={{ color: C.text, fontWeight: item.is_read ? '600' : '900' }}>{item.is_read ? '' : '● '}{item.title}</Text>
              {item.body ? <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{item.body}</Text> : null}
              {item.created_at ? <Text style={{ color: C.faint, marginTop: 6, fontSize: 12 }}>{new Date(item.created_at).toLocaleString()}</Text> : null}
            </Card>
          </Pressable>)} />
    </Screen>
  );
}
