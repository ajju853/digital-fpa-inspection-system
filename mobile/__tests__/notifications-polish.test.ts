/** Notifications / Alerts Hub polish: live unread header, All/Unread
 * segmented filter, intentional empty card, related queues shortcuts.
 * API + mark-read logic preserved; zero fake notifications. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const src = read('app/(tabs)/notifications.tsx');

describe('notifications polish', () => {
  it('preserves API fetching, mark read / read-all, helpers, tab inset', () => {
    expect(src).toContain("api<any>('/notifications')");
    expect(src).toContain('api(`/notifications/${id}/read`, { method: \'POST\' })');
    expect(src).toContain("api('/notifications/read-all', { method: 'POST' })");
    expect(src).toContain('stripDuplicateFpaPrefix(item.title)');
    expect(src).toContain('formatDateTimeIST(item.created_at)');
    expect(src).toContain('useTabBarInset()');
    expect(src).toContain('refreshControl');
  });

  it('left-aligned header with live unread subtitle + refresh + Mark all', () => {
    expect(src).toContain('>Notifications</Text>');
    expect(src).toContain('`${unreadCount} unread · updated`');
    expect(src).toContain('accessibilityLabel="Refresh notifications"');
    expect(src).toContain('accessibilityLabel="Mark all read"');
    expect(src).toContain('>Mark all</Text>');
    expect(src).not.toContain("textAlign: 'center' }}>Notifications");
  });

  it('All | Unread segmented bar with real counts and theme-aware active fill', () => {
    expect(src).toContain("useState<'ALL' | 'UNREAD'>('ALL')");
    expect(src).toContain("segment('ALL', 'All', items.length)");
    expect(src).toContain("segment('UNREAD', 'Unread', unreadCount)");
    expect(src).toContain("isDaylight ? '#121412' : C.white");
    expect(src).toContain('backgroundColor: C.card2');
  });

  it('intentional empty card: caught-up copy, legend, check for updates', () => {
    expect(src).toContain('"You\'re all caught up"');
    expect(src).toContain("'No unread notifications'");
    expect(src).toContain('Approvals, rejections and review requests will appear right here.');
    expect(src).not.toContain('will appear here.');
    expect(src).toContain('>Check for updates</Text>');
    expect(src).toContain("['Approved', C.ok], ['Rejected', C.ng], ['Review', C.amber]");
    expect(src).not.toContain('EmptyState');
  });

  it('related queues: repeat-defect always, review queue reviewer-only', () => {
    expect(src).toContain('RELATED QUEUES');
    expect(src).toContain("router.push('/alerts')");
    expect(src).toContain("router.push('/(tabs)/pending')");
    expect(src).toContain('isReviewer');
    expect(src).toContain("router.push('/offline-drafts')");
  });

  it('unread rows: amber left accent + semantic icon tile from real hints', () => {
    expect(src).toContain("backgroundColor: item.is_read ? 'transparent' : C.amber");
    expect(src).toContain("icon: 'checkCircle', bg: C.okBg");
    expect(src).toContain("icon: 'xCircle', bg: C.ngBg");
    expect(src).toContain("icon: 'review', bg: C.amberBg");
    expect(src).toContain("icon: 'alerts', bg: C.surfaceMuted");
  });
});
