/** Screen 26 — Notifications */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { api } from '../../src/lib/api';
import { AppNotification } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, IconTile, Screen, Skeleton } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';

export default function Notifications() {
  const [items, setItems] = useState<AppNotification[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const d = await api<any>('/notifications'); setItems(d.data ?? d ?? []); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const markRead = async (id: string, alreadyRead: boolean) => { if (alreadyRead) return; setItems((p) => p.map((n) => (n.id === id ? { ...n, is_read: true } : n))); try { await api(`/notifications/${id}/read`, { method: 'POST' }); } catch { load(); } };
  const markAll = async () => { setItems((p) => p.map((n) => ({ ...n, is_read: true }))); try { await api('/notifications/read-all', { method: 'POST' }); } catch { load(); } };
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(n) => n.id} contentContainerStyle={{ padding: S.md, paddingBottom: 120 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
        ListHeaderComponent={<><Text style={{ color: C.text, fontSize: 30, fontWeight: '700', letterSpacing: -0.6, marginBottom: S.md }}>Alerts</Text>{error ? <ErrorBox message={error} onRetry={load} /> : null}
          {items.some((n) => !n.is_read) ? <View style={{ marginBottom: S.sm, alignSelf: 'flex-start' }}><GhostButton size="small" title="Mark all read" icon="check" onPress={markAll} /></View> : null}</>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : <EmptyState icon="bell" title="No notifications" hint="Approvals, rejections and review requests will appear here." />}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`${item.is_read ? '' : 'Unread: '}${item.title}`} onPress={() => markRead(item.id, item.is_read)}>
            <Card style={{ marginBottom: S.sm, flexDirection: 'row', gap: S.md, borderColor: item.is_read ? C.border : C.primary + '66', backgroundColor: item.is_read ? C.card : '#F5F9FF' }}>
              <IconTile name="bell" size={44} iconSize={22} bg={item.is_read ? C.surfaceMuted : '#E7F0FE'} color={item.is_read ? C.faint : C.primary} />
              <View style={{ flex: 1 }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
                  {!item.is_read ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: C.primary }} /> : null}
                  <Text style={{ color: C.text, fontWeight: item.is_read ? '500' : '700', flex: 1 }} numberOfLines={2} ellipsizeMode="tail">{item.title}</Text>
                </View>
                {item.body ? <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }} numberOfLines={4} ellipsizeMode="tail">{item.body}</Text> : null}
                {item.created_at ? <Text style={{ color: C.faint, marginTop: 6, fontSize: 12 }}>{formatDateTimeIST(item.created_at)}</Text> : null}
              </View>
            </Card>
          </Pressable>)} />
    </Screen>
  );
}
