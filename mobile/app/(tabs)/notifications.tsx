/** Screen 26 — Notifications / Alerts Hub (Obsidian Lime: live unread, All/Unread filter, intentional empty card, related queues) */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { AppNotification } from '../../src/lib/types';
import { ErrorBox, Screen, Skeleton } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { C, FONT, S } from '../../src/theme';
import { useTheme } from '../../src/lib/themeContext';
import { useApp } from '../../src/lib/store';
import { canViewIntelligence, canViewReviewQueue } from '../../src/lib/roles';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { stripDuplicateFpaPrefix } from '../../src/lib/format';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';

/** Semantic icon tile from the real title/body hints — never invents a status. */
function notificationVisual(n: AppNotification): { icon: IconName; bg: string; color: string } {
  const hay = `${n.title ?? ''} ${n.body ?? ''}`.toLowerCase();
  if (/approv/.test(hay)) return { icon: 'checkCircle', bg: C.okBg, color: C.okDark };
  if (/reject/.test(hay)) return { icon: 'xCircle', bg: C.ngBg, color: C.ngDark };
  if (/review|pending|revision/.test(hay)) return { icon: 'review', bg: C.amberBg, color: C.amberDark };
  return { icon: 'alerts', bg: C.surfaceMuted, color: C.muted };
}

export default function Notifications() {
  const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const { isDaylight } = useTheme(); const { isReviewer, canInspect, user } = useApp(); const router = useRouter();
  const queueView = canViewReviewQueue(user); const qiView = canViewIntelligence(user);
  const [items, setItems] = useState<AppNotification[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = useState<'ALL' | 'UNREAD'>('ALL');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const d = await api<any>('/notifications'); setItems(d.data ?? d ?? []); setLoaded(true); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const markRead = async (id: string, alreadyRead: boolean) => { if (alreadyRead) return; setItems((p) => p.map((n) => (n.id === id ? { ...n, is_read: true } : n))); try { await api(`/notifications/${id}/read`, { method: 'POST' }); } catch { load(); } };
  const markAll = async () => { setItems((p) => p.map((n) => ({ ...n, is_read: true }))); try { await api('/notifications/read-all', { method: 'POST' }); } catch { load(); } };
  const unreadCount = items.filter((n) => !n.is_read).length;
  const hasUnread = unreadCount > 0;
  const filteredItems = filter === 'UNREAD' ? items.filter((n) => !n.is_read) : items;

  const segment = (key: 'ALL' | 'UNREAD', label: string, count: number) => {
    const active = filter === key;
    return (
      <Pressable key={key} accessibilityRole="button" accessibilityState={{ selected: active }} accessibilityLabel={`${label}, ${count}`}
        onPress={() => setFilter(key)} hitSlop={4}
        style={({ pressed }) => ({ flex: 1, minHeight: 40, borderRadius: 999, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 6, backgroundColor: active ? (isDaylight ? '#121412' : C.white) : 'transparent', opacity: pressed ? 0.85 : 1 })}>
        <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: active ? (isDaylight ? '#FFFFFF' : C.obsidian) : C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{label}</Text>
        <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: active ? (isDaylight ? '#DCFF00' : C.obsidian) : C.faint, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'] }}>{count}</Text>
      </Pressable>
    );
  };

  const queueRow = (icon: IconName, tileBg: string, iconColor: string, title: string, subtitle: string, onPress: () => void, last: boolean) => (
    <Pressable accessibilityRole="button" accessibilityLabel={title} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 14, paddingVertical: 12, minHeight: 56, borderBottomWidth: last ? 0 : 1, borderBottomColor: C.border, opacity: pressed ? 0.85 : 1 })}>
      <View style={{ width: 38, height: 38, borderRadius: 12, backgroundColor: tileBg, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
        <Icon name={icon} size={20} color={iconColor} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text numberOfLines={1} style={{ color: C.text, fontSize: 14.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{title}</Text>
        <Text numberOfLines={1} style={{ color: C.muted, fontSize: 12, marginTop: 1 }}>{subtitle}</Text>
      </View>
      <Icon name="chevronRight" size={18} color={C.faint} />
    </Pressable>
  );

  const relatedQueues = (
    <View style={{ marginTop: S.md }}>
      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8, marginBottom: 8 }}>RELATED QUEUES</Text>
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 20, overflow: 'hidden' }}>
        {qiView ? queueRow('alertTriangle', C.amberBg, C.amberDark, 'Repeat-defect alerts', 'Auto-raised NG checkpoint patterns', () => router.push('/alerts'), !queueView && !canInspect) : null}
        {queueView
          ? queueRow('review', C.surfaceMuted, C.muted, 'Review queue', 'Rejected & under-review items', () => router.push('/(tabs)/pending'), true)
          : canInspect
            ? queueRow('sync', C.surfaceMuted, C.muted, 'Offline drafts & sync', 'Drafts waiting on this device', () => router.push('/offline-drafts'), true)
            : null}
      </View>
    </View>
  );

  const emptyCard = (
    <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 22, padding: 22, alignItems: 'center' }}>
      <View style={{ width: 72, height: 72, borderRadius: 36, backgroundColor: isDaylight ? 'rgba(220,255,0,0.16)' : 'rgba(220,255,0,0.08)', alignItems: 'center', justifyContent: 'center' }}>
        <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center' }}>
          <Icon name="alerts" size={24} color={C.text} />
        </View>
      </View>
      <Text accessibilityRole="header" style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', marginTop: 14, textAlign: 'center' }}>
        {filter === 'ALL' ? "You're all caught up" : 'No unread notifications'}
      </Text>
      <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19, marginTop: 6, textAlign: 'center' }}>
        Approvals, rejections and review requests will appear right here.
      </Text>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 14, marginTop: 14 }}>
        {([['Approved', C.ok], ['Rejected', C.ng], ['Review', C.amber]] as const).map(([label, dot]) => (
          <View key={label} style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}>
            <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: dot }} />
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{label}</Text>
          </View>
        ))}
      </View>
      <Pressable accessibilityRole="button" accessibilityLabel="Check for updates" onPress={load} hitSlop={4}
        style={({ pressed }) => ({ minHeight: 40, flexDirection: 'row', alignItems: 'center', gap: 7, borderRadius: 999, borderWidth: 1, borderColor: C.border, backgroundColor: C.bg, paddingHorizontal: 16, marginTop: 16, opacity: pressed ? 0.85 : 1 })}>
        <Icon name="sync" size={16} color={C.text} />
        <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>Check for updates</Text>
      </Pressable>
    </View>
  );

  return (
    <Screen>
      <FlatList data={filteredItems} keyExtractor={(n) => n.id} contentContainerStyle={{ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%', maxWidth: 760, alignSelf: 'center' }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.md }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text accessibilityRole="header" numberOfLines={1} style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>Notifications</Text>
              <Text numberOfLines={1} style={{ color: C.muted, fontSize: 12.5, marginTop: 2, fontVariant: ['tabular-nums'] }}>
                {loaded ? `${unreadCount} unread · updated` : `${unreadCount} unread`}
              </Text>
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 0 }}>
              {hasUnread ? (
                <Pressable accessibilityRole="button" accessibilityLabel="Mark all read" onPress={markAll} hitSlop={4}
                  style={({ pressed }) => ({ minHeight: 40, justifyContent: 'center', alignItems: 'center', borderRadius: 999, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, paddingHorizontal: 14, opacity: pressed ? 0.8 : 1 })}>
                  <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>Mark all</Text>
                </Pressable>) : null}
              <Pressable accessibilityRole="button" accessibilityLabel="Refresh notifications" onPress={load} hitSlop={6}
                style={({ pressed }) => ({ width: 40, height: 40, borderRadius: 20, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
                <Icon name="sync" size={19} color={C.text} />
              </Pressable>
            </View>
          </View>
          <View style={{ flexDirection: 'row', backgroundColor: C.card2, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 3, marginBottom: S.md }}>
            {segment('ALL', 'All', items.length)}
            {segment('UNREAD', 'Unread', unreadCount)}
          </View>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
        </>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : error ? null : emptyCard}
        ListFooterComponent={loading ? null : relatedQueues}
        renderItem={({ item }) => {
          const visual = notificationVisual(item);
          return (
            <Pressable accessibilityRole="button" accessibilityLabel={`${item.is_read ? '' : 'Unread: '}${stripDuplicateFpaPrefix(item.title)}`} onPress={() => markRead(item.id, item.is_read)}
              style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.9 : 1 })}>
              <View style={{
                marginBottom: S.sm, borderRadius: 20, padding: S.md, minHeight: 48, flexDirection: 'row', gap: 10,
                backgroundColor: C.card, borderWidth: 1,
                borderColor: item.is_read ? C.border : C.hairline,
              }}>
                <View style={{ width: 3, borderRadius: 2, backgroundColor: item.is_read ? 'transparent' : C.amber, flexShrink: 0 }} />
                <View style={{ width: 32, height: 32, borderRadius: 10, backgroundColor: visual.bg, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                  <Icon name={visual.icon} size={18} color={visual.color} />
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.text, fontWeight: item.is_read ? '600' : '700', fontSize: 15, lineHeight: 20 }} numberOfLines={2} ellipsizeMode="tail">{stripDuplicateFpaPrefix(item.title)}</Text>
                  {item.created_at ? <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 2 }}>{formatDateTimeIST(item.created_at)}</Text> : null}
                  {item.body ? <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }} numberOfLines={4} ellipsizeMode="tail">{stripDuplicateFpaPrefix(item.body)}</Text> : null}
                </View>
              </View>
            </Pressable>
          );
        }} />
    </Screen>
  );
}
