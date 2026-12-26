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
  const q = useQuery({
    queryKey: ['notifications'],
    queryFn: () => api<CursorPage<NotificationItem>>('/notifications?limit=50'),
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
  const unread = rows.filter((n) => !n.is_read).length;

  return (
    <>
      <PageHead title="Notifications" sub={unread ? `${unread} unread` : 'You are all caught up'}
        actions={unread > 0 ? (
          <button className="btn" disabled={markAll.isPending} onClick={() => markAll.mutate()}>
            <Icon name="check" size={15} /> Mark all read
          </button>) : undefined} />

      {q.isLoading ? <SkeletonRows rows={5} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="bell" title="No notifications" hint="Approvals, rejections and review requests that need you will appear here." />
          : (
            <div className="card" style={{ padding: '8px 22px' }}>
              {rows.map((n) => {
                const [icon, cls] = TYPE_ICON[n.type] ?? ['bell', 'info'];
                const openable = n.entity_type === 'inspection' && n.entity_id;
                return (
                  <div key={n.id} className={`feed-item ${n.is_read ? '' : 'notif-unread'}`}
                    style={{ margin: '0 -22px', padding: '14px 22px', cursor: openable ? 'pointer' : 'default' }}
                    onClick={() => {
                      if (!n.is_read) markRead.mutate(n.id);
                      if (openable) navigate(`/inspections/${n.entity_id}`);
                    }}>
                    <span className={`feed-dot ${cls}`}><Icon name={icon} size={17} /></span>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: n.is_read ? 600 : 750 }}>{n.title}
                        {!n.is_read && <span className="pill pill-grad" style={{ marginLeft: 9 }}>New</span>}</div>
                      <div className="small muted">{n.body}</div>
                      <div className="small muted">{fmtDate(n.created_at)} · {timeAgo(n.created_at)}</div>
                    </div>
                    {openable && <Icon name="chevR" size={16} className="muted" />}
                  </div>
                );
              })}
            </div>
          )}
    </>
  );
}
