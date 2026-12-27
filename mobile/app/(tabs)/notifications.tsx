/** Screen 26 — Notifications (Obsidian Lime: Notifications — distinct from repeat-defect alerts, unread lime border/dot) */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { api } from '../../src/lib/api';
import { AppNotification } from '../../src/lib/types';
import { EmptyState, ErrorBox, Screen, Skeleton } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { stripDuplicateFpaPrefix } from '../../src/lib/format';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';

export default function Notifications() {
  const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<AppNotification[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const d = await api<any>('/notifications'); setItems(d.data ?? d ?? []); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const markRead = async (id: string, alreadyRead: boolean) => { if (alreadyRead) return; setItems((p) => p.map((n) => (n.id === id ? { ...n, is_read: true } : n))); try { await api(`/notifications/${id}/read`, { method: 'POST' }); } catch { load(); } };
  const markAll = async () => { setItems((p) => p.map((n) => ({ ...n, is_read: true }))); try { await api('/notifications/read-all', { method: 'POST' }); } catch { load(); } };
  const hasUnread = items.some((n) => !n.is_read);
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(n) => n.id} contentContainerStyle={{ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%', maxWidth: 760, alignSelf: 'center' }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.md }}>
            {/* Spacer mirrors the Mark-all pill so the title stays centred. */}
            <View style={{ flex: 1, minWidth: 0 }} />
            <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.4, flexShrink: 1, textAlign: 'center' }}>Notifications</Text>
            <View style={{ flex: 1, minWidth: 0, alignItems: 'flex-end' }}>
              {hasUnread ? (
                <Pressable accessibilityRole="button" accessibilityLabel="Mark all read" onPress={markAll}
                  style={({ pressed }) => ({ minHeight: 48, justifyContent: 'center', alignItems: 'center', borderRadius: 999, borderWidth: 1.5, borderColor: C.hairline, paddingHorizontal: 14, paddingVertical: 0, opacity: pressed ? 0.8 : 1 })}>
                  <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>Mark all</Text>
                </Pressable>) : null}
            </View>
          </View>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
        </>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : error ? null : <EmptyState icon="alerts" title="No notifications" hint="Approvals, rejections and review requests will appear here." />}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`${item.is_read ? '' : 'Unread: '}${stripDuplicateFpaPrefix(item.title)}`} onPress={() => markRead(item.id, item.is_read)}
            style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.9 : 1 })}>
            <View style={{
              marginBottom: S.sm, borderRadius: 20, padding: S.md, minHeight: 48,
              backgroundColor: C.card, borderWidth: 1.5,
              borderColor: item.is_read ? C.border : C.hairline,
            }}>
              <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8 }}>
                {!item.is_read ? <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: C.amber, marginTop: 6, flexShrink: 0 }} /> : null}
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.text, fontWeight: item.is_read ? '600' : '800', fontSize: 15, lineHeight: 20 }} numberOfLines={2} ellipsizeMode="tail">{stripDuplicateFpaPrefix(item.title)}</Text>
                  {item.created_at ? <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: 'Inter_600SemiBold', fontWeight: '600', marginTop: 2 }}>{formatDateTimeIST(item.created_at)}</Text> : null}
                </View>
              </View>
              {item.body ? <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20, paddingLeft: item.is_read ? 0 : 17 }} numberOfLines={4} ellipsizeMode="tail">{stripDuplicateFpaPrefix(item.body)}</Text> : null}
            </View>
          </Pressable>)} />
    </Screen>
  );
}
