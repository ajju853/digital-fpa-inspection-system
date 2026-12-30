/** Notifications / Alerts Hub polish: live unread header, All/Unread
 * segmented filter, intentional empty card, related queues shortcuts.
 * API + mark-read logic preserved; zero fake notifications. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const src = read('app/(tabs)/notifications.tsx');

describe('notifications polish', () => {
  it('preserves API fetching, mark read / read-all, helpers, tab inset', () => {
    // Slice-E: cursor-walked fetch (was one default 25-row page).
    expect(src).toContain('fetchAllCursorPages');
    expect(src).toContain('/notifications?limit=100');
    expect(src).toContain('api(`/notifications/${id}/read`, { method: \'POST\' })');
    expect(src).toContain("api('/notifications/read-all', { method: 'POST' })");
    expect(src).toContain('cleanNotificationText(item.title)');
    expect(src).toContain('stripDuplicateFpaPrefix(text ?? \'\')');
    expect(src).toContain('formatDateTimeIST(item.created_at)');
    expect(src).toContain('useTabBarInset()');
    expect(src).toContain('refreshControl');
  });

  it('left-aligned header with live unread subtitle + refresh + Mark all', () => {
    expect(src).toContain("{t('tabs.notifications')}</Text>");
    expect(src).not.toContain('notif.unreadUpdated');
    expect(src).toContain("t('notif.unread', { count: unreadCount })");
    expect(src).toContain("t('notif.updatedAt', { time: updatedTimeFmt.format(updatedAt) })");
    expect(src).toContain("timeZone: 'Asia/Kolkata'");
    expect(src).toContain("accessibilityLabel={t('notif.refreshA11y')}");
    expect(src).toContain("accessibilityLabel={t('notif.markAllA11y')}");
    expect(src).toContain("{t('notif.markAll')}</Text>");
    expect(src).not.toContain("textAlign: 'center' }}>{t('tabs.notifications')}");
  });

  it('All | Unread segmented bar with real counts and theme-aware active fill', () => {
    expect(src).toContain("useState<'ALL' | 'UNREAD'>('ALL')");
    expect(src).toContain("segment('ALL', t('shared.all'), items.length)");
    expect(src).toContain("segment('UNREAD', t('notif.unreadLabel'), unreadCount)");
    expect(src).toContain("isDaylight ? '#121412' : C.white");
    expect(src).toContain('backgroundColor: C.card2');
  });

  it('intentional empty card: caught-up copy, legend, check for updates', () => {
    expect(src).toContain("filter === 'ALL' ? t('notif.caughtUp') : t('notif.noUnread')");
    expect(src).toContain("t('notif.emptyHint')");
    expect(src).not.toContain('will appear here.');
    expect(src).toContain("{t('notif.checkUpdates')}</Text>");
    expect(src).toContain("[['status.APPROVED', C.ok], ['status.REJECTED', C.ng], ['shared.review', C.amber]]");
    expect(src).not.toContain('EmptyState');
  });

  it('related queues: repeat-defect always, review queue reviewer-only', () => {
    expect(src).toContain("t('notif.relatedQueues')");
    expect(src).toContain("router.push('/alerts')");
    expect(src).toContain("router.push('/(tabs)/pending')");
    expect(src).toContain('isReviewer');
    expect(src).toContain("router.push('/offline-drafts')");
  });

  it('rows: 4px semantic accent (visual.accent) + icon tile from real hints', () => {
    expect(src).toContain('width: 4, borderRadius: 2, backgroundColor: visual.accent');
    expect(src).not.toContain("backgroundColor: item.is_read ? 'transparent' : C.amber");
    expect(src).toContain("icon: 'checkCircle', bg: C.okBg");
    expect(src).toContain("icon: 'xCircle', bg: C.ngBg");
    expect(src).toContain("icon: 'review', bg: C.amberBg");
    expect(src).toContain("icon: 'alerts', bg: C.amberBg");
    expect(src).not.toContain("icon: 'alerts', bg: C.surfaceMuted");
  });
});
