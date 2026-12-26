import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, qs } from '../api';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, fmtDate } from '../ui';
import type { AuditLog, CursorPage } from '../types';

export default function Audit() {
  const [search, setSearch] = useState('');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const q = useQuery({
    queryKey: ['audit', cursor],
    queryFn: () => api<CursorPage<AuditLog>>(`/audit-logs${qs({ limit: 50, cursor: cursor ?? undefined })}`),
  });
  const rows = useMemo(() => {
    const data = q.data?.data ?? [];
    const needle = search.trim().toLowerCase();
    if (!needle) return data;
    return data.filter((a) => `${a.action} ${a.entity_type} ${a.actor_role ?? ''}`.toLowerCase().includes(needle));
  }, [q.data, search]);

  return (
    <>
      <PageHead title="Audit Logs" sub="Hash-chained, tamper-evident record of every significant action" />
      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 360 }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Filter this page: action, entity, role…" value={search}
            onChange={(e) => setSearch(e.target.value)} aria-label="Filter audit logs" />
        </div>
        <button type="button" className="btn" style={{ marginLeft: 'auto' }} onClick={() => q.refetch()}><Icon name="refresh" size={15} /> Refresh</button>
      </div>

      {q.isLoading ? <SkeletonRows rows={8} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="scroll" title={search ? 'No matches on this page' : 'No audit entries'} hint="Logins, reviews, configuration changes and exports are recorded here automatically." />
          : (
            <div className="table-wrap"><table>
              <thead><tr><th>When</th><th>Action</th><th>Entity</th><th>Actor Role</th><th>Entity ID</th></tr></thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.id}>
                    <td className="muted" style={{ whiteSpace: 'nowrap' }}>{fmtDate(a.created_at)}</td>
                    <td><span className="tag mono">{a.action}</span></td>
                    <td style={{ fontWeight: 600 }}>{a.entity_type}</td>
                    <td>{a.actor_role ? <span className="pill pill-info">{a.actor_role.replace(/_/g, ' ')}</span> : <span className="muted">system</span>}</td>
                    <td className="mono small muted">{a.entity_id ? a.entity_id.slice(0, 13) + '…' : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

      <div className="pager">
        <span>Page {cursors.length}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevL" size={14} /> Previous</button>
          <button type="button" className="btn btn-sm" disabled={!q.data?.has_more}
            onClick={() => q.data?.next_cursor && setCursors((c) => [...c, q.data!.next_cursor])}>
            Next <Icon name="chevR" size={14} /></button>
        </span>
      </div>
    </>
  );
}
