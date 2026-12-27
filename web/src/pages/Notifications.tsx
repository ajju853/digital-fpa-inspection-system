import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, errText, fmtDate, timeAgo, useToast } from '../ui';
import type { CursorPage, NotificationItem } from '../types';

const TYPE_ICON: Record<string, [string, string]> = {
  INSPECTION_APPROVED: ['check', 'ok'], INSPECTION_REJECTED: ['x', 'ng'],
  REVIEW_REQUESTED: ['eye', 'warn'], ESCALATION: ['alert', 'ng'],
  REVISION_REQUESTED: ['refresh', 'warn'],
};

export default function Notifications() {
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const q = useQuery({
    queryKey: ['notifications', cursor],
    queryFn: () => api<CursorPage<NotificationItem>>(`/notifications?limit=50${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`),
    refetchInterval: 60_000,
  });
  // Unread total comes from the API, not from counting the loaded page.
  const unreadQ = useQuery({
    queryKey: ['unread-count'],
    queryFn: () => api<{ unread_count: number }>('/notifications/unread-count'),
    refetchInterval: 60_000,
  });
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['notifications'] });
    qc.invalidateQueries({ queryKey: ['unread-count'] });
  };
  const markRead = useMutation({
    mutationFn: (id: string) => api(`/notifications/${id}/read`, { method: 'POST', body: {} }),
    onSuccess: invalidate,
    onError: (e) => toast('error', errText(e)),
  });
  const markAll = useMutation({
    mutationFn: () => api('/notifications/read-all', { method: 'POST', body: {} }),
    onSuccess: () => { toast('success', 'All notifications marked read'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  const rows = q.data?.data ?? [];
  const unread = unreadQ.data?.unread_count ?? rows.filter((n) => !n.is_read).length;

  return (
    <>
      <PageHead title="Notifications" sub={unread ? `${unread} unread` : 'You are all caught up'}
        actions={unread > 0 ? (
          <button type="button" className="btn" disabled={markAll.isPending} onClick={() => markAll.mutate()}>
            <Icon name="check" size={15} /> Mark all read
          </button>) : undefined} />

      {q.isLoading ? <SkeletonRows rows={5} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="alerts" title="No notifications" hint="Approvals, rejections and review requests that need you will appear here." />
          : (
            <div className="card" style={{ padding: '8px 22px' }}>
              {rows.map((n) => {
                const [icon, cls] = TYPE_ICON[n.type] ?? ['bell', 'info'];
                const openable = n.entity_type === 'inspection' && n.entity_id;
                return (
                  <button type="button" key={n.id} className={`feed-item feed-btn ${n.is_read ? '' : 'notif-unread'}`}
                    style={{ margin: '0 -22px', padding: '14px 22px', width: 'calc(100% + 44px)' }}
                    aria-label={`${n.title}${openable ? ' — open inspection' : n.is_read ? '' : ' — mark read'}`}
                    onClick={() => {
                      if (!n.is_read) markRead.mutate(n.id);
                      if (openable) navigate(`/inspections/${n.entity_id}`);
                    }}>
                    <span className={`feed-dot ${cls}`}><Icon name={icon} size={17} /></span>
                    <span style={{ minWidth: 0, textAlign: 'left' }}>
                      <span style={{ fontWeight: n.is_read ? 600 : 750, display: 'flex', alignItems: 'center', gap: 9, flexWrap: 'wrap' }}>
                        <span style={{ overflowWrap: 'anywhere' }}>{n.title}</span>
                        {!n.is_read && <span className="pill pill-grad">New</span>}</span>
                      <span className="small muted" style={{ display: 'block', overflowWrap: 'anywhere' }}>{n.body}</span>
                      <span className="small muted" style={{ display: 'block' }}>{fmtDate(n.created_at)} · {timeAgo(n.created_at)}</span>
                    </span>
                    {openable && <span style={{ marginLeft: 'auto' }}><Icon name="chevronRight" size={16} className="muted" /></span>}
                  </button>
                );
              })}
            </div>
          )}
      {/* No pager under the empty/loading/error states — "Page 1" with
          both buttons disabled is dead chrome. A later page that comes
          back empty keeps the pager so Previous stays reachable. */}
      {(rows.length > 0 || cursors.length > 1) && (
      <div className="pager">
        <span>Page {cursors.length}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevronLeft" size={14} /> Previous
          </button>
          <button type="button" className="btn btn-sm" disabled={!q.data?.has_more}
            onClick={() => q.data?.next_cursor && setCursors((c) => [...c, q.data!.next_cursor])}>
            Next <Icon name="chevronRight" size={14} />
          </button>
        </span>
      </div>
      )}
    </>
  );
}
