/** Screen 26 — Notifications / Alerts Hub (Obsidian Lime: live unread, All/Unread filter, intentional empty card, related queues)
 * Perf: memoized rows (theme-subscribed, since C.* mutates on theme
 * switch), stable FlatList callbacks, single-pass unread/filter,
 * memoized header/footer/empty, identity-preserving mark-all,
 * in-flight dedupe + silent/TTL-guarded refetch-on-focus. No
 * getItemLayout: title/body line counts make row heights variable. */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { fetchAllCursorPages } from '../../src/lib/pagination';
import { AppNotification } from '../../src/lib/types';
import { ErrorBox, Screen, Skeleton } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { C, FONT, S } from '../../src/theme';
import { useTheme } from '../../src/lib/themeContext';
import { useApp } from '../../src/lib/store';
import { canViewIntelligence, canViewReviewQueue } from '../../src/lib/roles';
import { notificationTarget } from '../../src/lib/notificationTarget';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { stripDuplicateFpaPrefix } from '../../src/lib/format';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';
import type { Translator } from '../../src/i18n';

/** Trim duplicate punctuation ("done..", "wait!!", "a . .") + stray
 * space before punctuation, on top of the duplicate-FPA-prefix strip. */
function cleanNotificationText(text?: string | null): string {
  return stripDuplicateFpaPrefix(text ?? '')
    .replace(/([.!?])(?:\s*\1)+/g, '$1')
    .replace(/([,;:])\1+/g, '$1')
    .replace(/\s+([.!?,;:])/g, '$1')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

const updatedTimeFmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit',
  hourCycle: 'h23',
});

/** Semantic icon tile from the real title/body hints — never invents a status.
 * FPA-required is checked BEFORE approved: "an approved FPA is still
 * required before production" is an action, never a green approval. */
function notificationVisual(n: AppNotification): {
  icon: IconName; bg: string; color: string; accent: string; action: boolean;
} {
  const hay = `${n.title ?? ''} ${n.body ?? ''}`.toLowerCase();
  if (/\bfpa\b[^.]*\brequired\b|\brequired\b[^.]*\b(before|approved|approval|production)\b|action required|pending requirement|requirement (was )?(created|raised|pending)/.test(hay)) {
    return { icon: 'alertTriangle', bg: C.ngBg, color: C.ngDark, accent: C.ng, action: true };
  }
  if (/approv/.test(hay)) return { icon: 'checkCircle', bg: C.okBg, color: C.okDark, accent: C.ok, action: false };
  if (/reject/.test(hay)) return { icon: 'xCircle', bg: C.ngBg, color: C.ngDark, accent: C.ng, action: false };
  if (/review|pending|revision/.test(hay)) return { icon: 'review', bg: C.amberBg, color: C.amberDark, accent: C.amber, action: false };
  return { icon: 'alerts', bg: C.amberBg, color: C.amberDark, accent: C.amber, action: false };
}

const keyExtractor = (n: AppNotification) => n.id;
/** Tab-bounce guard: refocus within this window reuses the just-loaded
 * list (explicit refresh/retry/mark-failure recovery always fetch). */
const FOCUS_REFETCH_TTL_MS = 5000;

/** Memoized so marking one read re-renders only that row. useTheme()
 * subscription is load-bearing: C.* is a mutated global palette, so
 * without it a theme switch would leave memoized rows in old colours. */
const NotificationRow = React.memo(function NotificationRow({ item, onOpen, t }:
  { item: AppNotification; onOpen: (item: AppNotification) => void; t: Translator }) {
  useTheme();
  const visual = notificationVisual(item);
  const title = cleanNotificationText(item.title);
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={item.is_read ? title : t('notif.unreadPrefix', { title })} onPress={() => onOpen(item)}
      style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.9 : 1 })}>
      <View style={{
        marginBottom: S.sm, borderRadius: 20, padding: S.md, minHeight: 48, flexDirection: 'row', gap: 10,
        backgroundColor: C.card, borderWidth: 1,
        borderColor: item.is_read ? C.border : C.hairline,
      }}>
        <View style={{ width: 4, borderRadius: 2, backgroundColor: visual.accent, flexShrink: 0 }} />
        <View style={{ width: 32, height: 32, borderRadius: 10, backgroundColor: visual.bg, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Icon name={visual.icon} size={18} color={visual.color} />
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            {!item.is_read ? (
              <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: visual.accent, flexShrink: 0 }} />
            ) : null}
            <Text style={{ flex: 1, minWidth: 0, color: C.text, fontWeight: item.is_read ? '600' : '700', fontSize: 15, lineHeight: 20 }} numberOfLines={2} ellipsizeMode="tail">{title}</Text>
            {visual.action ? (
              <View style={{ flexShrink: 0, borderRadius: 999, borderWidth: 1, borderColor: C.ng, backgroundColor: C.ngBg, paddingHorizontal: 7, paddingVertical: 2 }}>
                <Text numberOfLines={1} style={{ color: C.ngDark, fontFamily: FONT.mono, fontSize: 10, lineHeight: 14, letterSpacing: 0.8 }}>{t('notif.action')}</Text>
              </View>
            ) : null}
          </View>
          {item.created_at ? <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 2 }}>{formatDateTimeIST(item.created_at)}</Text> : null}
          {item.body ? <Text style={{ color: C.muted, marginTop: 4, lineHeight: 20 }} numberOfLines={4} ellipsizeMode="tail">{cleanNotificationText(item.body)}</Text> : null}
        </View>
      </View>
    </Pressable>
  );
});

export default function Notifications() {
  const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const { isDaylight } = useTheme(); const { isReviewer, canInspect, user, t } = useApp(); const router = useRouter();
  const queueView = canViewReviewQueue(user); const qiView = canViewIntelligence(user);
  const [items, setItems] = useState<AppNotification[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [filter, setFilter] = useState<'ALL' | 'UNREAD'>('ALL');
  const inFlightRef = useRef(false);
  const loadedRef = useRef(false);
  const lastFetchRef = useRef(0);
  const load = useCallback(async (force = false) => {
    if (inFlightRef.current) return; // identical request already running
    if (!force && loadedRef.current && Date.now() - lastFetchRef.current < FOCUS_REFETCH_TTL_MS) return;
    inFlightRef.current = true;
    // Silent background refetch once data is on screen (no spinner
    // flash / footer flicker on every tab focus); first load and
    // explicit refresh still show the spinner.
    if (force || !loadedRef.current) setLoading(true);
    setError('');
    try {
      // Cursor-walk every page (100/page): one default page capped
      // the hub at 25 rows and understated the unread count.
      const rows = await fetchAllCursorPages<AppNotification>(
        (cursor) => api<any>(
          `/notifications?limit=100${cursor
            ? `&cursor=${encodeURIComponent(cursor)}` : ''}`));
      setItems(rows); setLoaded(true);
      loadedRef.current = true; lastFetchRef.current = Date.now();
      setUpdatedAt(new Date(lastFetchRef.current));
    } catch (e: any) { setError(safeErrorMessage(e)); }
    finally { inFlightRef.current = false; setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const onRefresh = useCallback(() => { load(true); }, [load]);
  const markRead = useCallback(async (id: string, alreadyRead: boolean) => {
    if (alreadyRead) return;
    setItems((p) => p.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    try { await api(`/notifications/${id}/read`, { method: 'POST' }); } catch { load(true); }
  }, [load]);
  // PDF Ch12: tap marks read AND goes straight to the record.
  // Unknown/unmapped entity (or a role that cannot open the target)
  // is mark-read only — never a crash or a "not enabled" wall.
  const openNotification = useCallback((item: AppNotification) => {
    markRead(item.id, item.is_read);
    const target = notificationTarget(item, user);
    if (target) router.push(target as any);
  }, [markRead, router, user]);
  const markAll = useCallback(async () => {
    // Identity-preserving: already-read rows keep their object so
    // memoized rows don't all re-render for a mark-all.
    setItems((p) => (p.some((n) => !n.is_read) ? p.map((n) => (n.is_read ? n : { ...n, is_read: true })) : p));
    try { await api('/notifications/read-all', { method: 'POST' }); } catch { load(true); }
  }, [load]);
  // Single pass for unread count + unread subset (was two filters
  // over the whole list on every render, incl. each mark-read).
  const { unreadCount, filteredItems } = useMemo(() => {
    let unread = 0; const unreadItems: AppNotification[] = [];
    for (const n of items) if (!n.is_read) { unread += 1; unreadItems.push(n); }
    return { unreadCount: unread, filteredItems: filter === 'UNREAD' ? unreadItems : items };
  }, [items, filter]);
  const hasUnread = unreadCount > 0;

  const listHeader = useMemo(() => {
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
    return (<>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.md }}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1} style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>{t('tabs.notifications')}</Text>
          <Text numberOfLines={1} style={{ color: C.muted, fontSize: 12.5, marginTop: 2, fontVariant: ['tabular-nums'] }}>
            {loaded && updatedAt
              ? `${t('notif.unread', { count: unreadCount })} · ${t('notif.updatedAt', { time: updatedTimeFmt.format(updatedAt) })}`
              : t('notif.unread', { count: unreadCount })}
          </Text>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 0 }}>
          {hasUnread ? (
            <Pressable accessibilityRole="button" accessibilityLabel={t('notif.markAllA11y')} onPress={markAll} hitSlop={4}
              style={({ pressed }) => ({ minHeight: 40, justifyContent: 'center', alignItems: 'center', borderRadius: 999, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, paddingHorizontal: 14, opacity: pressed ? 0.8 : 1 })}>
              <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('notif.markAll')}</Text>
            </Pressable>) : null}
          <Pressable accessibilityRole="button" accessibilityLabel={t('notif.refreshA11y')} onPress={onRefresh} hitSlop={6}
            style={({ pressed }) => ({ width: 40, height: 40, borderRadius: 20, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
            <Icon name="sync" size={19} color={C.text} />
          </Pressable>
        </View>
      </View>
      <View style={{ flexDirection: 'row', backgroundColor: C.card2, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 3, marginBottom: S.md }}>
        {segment('ALL', t('shared.all'), items.length)}
        {segment('UNREAD', t('notif.unreadLabel'), unreadCount)}
      </View>
      {error ? <ErrorBox message={error} onRetry={onRefresh} /> : null}
    </>);
  }, [filter, isDaylight, loaded, updatedAt, unreadCount, hasUnread, items.length, error, markAll, onRefresh, t]);

  const relatedQueues = useMemo(() => {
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
    return (
      <View style={{ marginTop: S.md }}>
        <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.8, marginBottom: 8 }}>{t('notif.relatedQueues')}</Text>
        <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 20, overflow: 'hidden' }}>
          {qiView ? queueRow('alertTriangle', C.amberBg, C.amberDark, t('alerts.title'), t('notif.repeatAlertsSub'), () => router.push('/alerts'), !queueView && !canInspect) : null}
          {queueView
            ? queueRow('review', C.surfaceMuted, C.muted, t('shared.reviewQueue'), t('notif.reviewQueueSub'), () => router.push('/(tabs)/pending'), true)
            : canInspect
              ? queueRow('sync', C.surfaceMuted, C.muted, t('shared.offlineDraftsSync'), t('notif.offlineDraftsSub'), () => router.push('/offline-drafts'), true)
              : null}
        </View>
      </View>
    );
  }, [qiView, queueView, canInspect, router, isDaylight, t]);

  const emptyCard = useMemo(() => (
    <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 22, padding: 22, alignItems: 'center' }}>
      <View style={{ width: 72, height: 72, borderRadius: 36, backgroundColor: isDaylight ? 'rgba(220,255,0,0.16)' : 'rgba(220,255,0,0.08)', alignItems: 'center', justifyContent: 'center' }}>
        <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center' }}>
          <Icon name="alerts" size={24} color={C.text} />
        </View>
      </View>
      <Text accessibilityRole="header" style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', marginTop: 14, textAlign: 'center' }}>
        {filter === 'ALL' ? t('notif.caughtUp') : t('notif.noUnread')}
      </Text>
      <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19, marginTop: 6, textAlign: 'center' }}>
        {t('notif.emptyHint')}
      </Text>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 14, marginTop: 14 }}>
        {([['status.APPROVED', C.ok], ['status.REJECTED', C.ng], ['shared.review', C.amber]] as const).map(([labelKey, dot]) => (
          <View key={labelKey} style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}>
            <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: dot }} />
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{t(labelKey)}</Text>
          </View>
        ))}
      </View>
      <Pressable accessibilityRole="button" accessibilityLabel={t('notif.checkUpdates')} onPress={onRefresh} hitSlop={4}
        style={({ pressed }) => ({ minHeight: 40, flexDirection: 'row', alignItems: 'center', gap: 7, borderRadius: 999, borderWidth: 1, borderColor: C.border, backgroundColor: C.bg, paddingHorizontal: 16, marginTop: 16, opacity: pressed ? 0.85 : 1 })}>
        <Icon name="sync" size={16} color={C.text} />
        <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('notif.checkUpdates')}</Text>
      </Pressable>
    </View>
  ), [filter, isDaylight, onRefresh, t]);

  const renderItem = useCallback(({ item }: { item: AppNotification }) => (
    <NotificationRow item={item} onOpen={openNotification} t={t} />
  ), [openNotification, t]);
  const contentContainerStyle = useMemo(() => ({
    padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const,
  }), [insets.top, tabBarInset]);
  const refreshControl = useMemo(() => (
    <RefreshControl refreshing={loading} onRefresh={onRefresh} tintColor={C.muted} />
  ), [loading, onRefresh, isDaylight]);
  const listEmpty = useMemo(() => (loading ? <><Skeleton /><Skeleton /></> : error ? null : emptyCard),
    [loading, error, emptyCard]);

  return (
    <Screen>
      <FlatList data={filteredItems} keyExtractor={keyExtractor} contentContainerStyle={contentContainerStyle}
        refreshControl={refreshControl}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        ListHeaderComponent={listHeader}
        ListEmptyComponent={listEmpty}
        ListFooterComponent={loading ? null : relatedQueues}
        renderItem={renderItem} />
    </Screen>
  );
}
