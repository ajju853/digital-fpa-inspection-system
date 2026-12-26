import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { isInspectorOnly } from '../permissions';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, fmtDate } from '../ui';
import type { CursorPage, Inspection } from '../types';

const STATUSES = ['ALL', 'APPROVED', 'REJECTED', 'UNDER_REVIEW', 'PENDING', 'SUBMITTED', 'DRAFT', 'CLOSED'];
const PAGE = 25;

export function InspectionTable({ rows }: { rows: Inspection[] }) {
  const navigate = useNavigate();
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Reference</th><th>Machine</th><th>Part / Revision</th><th>Inspector</th><th>Status</th><th>Submitted</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="clickable" onClick={() => navigate(`/inspections/${r.id}`)}>
              <td><div className="td-main mono">{r.inspection_number ?? '—'}</div><div className="td-sub">Rev {r.revision_number}{r.batch_lot ? ` · Lot ${r.batch_lot}` : ''}</div></td>
              <td><div className="td-main mono">{r.machine?.code ?? '—'}</div><div className="td-sub">{r.machine?.name ?? ''}</div></td>
              <td>{r.part ? <><span className="mono" style={{ fontWeight: 650 }}>{r.part.part_number}</span> <span className="tag">Rev {r.part.revision_code}</span></> : '—'}</td>
              <td>{r.inspector?.full_name ?? '—'}</td>
              <td><StatusPill status={r.status} /></td>
              <td className="muted">{fmtDate(r.submitted_at ?? r.created_at)}</td>
              <td><button type="button" className="btn btn-sm"
                aria-label={`View inspection ${r.inspection_number ?? r.id.slice(0, 8)}`}
                onClick={(e) => { e.stopPropagation(); navigate(`/inspections/${r.id}`); }}>
                View <Icon name="chevR" size={14} /></button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Inspections() {
  const { user } = useAuth();
  const own = isInspectorOnly(user);
  const [status, setStatus] = useState('ALL');
  const [search, setSearch] = useState('');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];

  const q = useQuery({
    queryKey: ['inspections', status, cursor],
    queryFn: () => api<CursorPage<Inspection>>(`/inspections${qs({ status: status === 'ALL' ? undefined : status, limit: PAGE, cursor: cursor ?? undefined })}`),
  });

  const rows = useMemo(() => {
    const data = q.data?.data ?? [];
    const needle = search.trim().toLowerCase();
    if (!needle) return data;
    return data.filter((r) => [r.inspection_number, r.machine?.code, r.part?.part_number, r.inspector?.full_name, r.batch_lot]
      .some((v) => v?.toLowerCase().includes(needle)));
  }, [q.data, search]);

  return (
    <>
      <PageHead title={own ? 'My Inspections' : 'Inspection Register'}
        sub={own ? 'Your First Piece Approvals — only your own records are visible.' : 'Every First Piece Approval, filterable by outcome.'} />
      <div className="toolbar">
        <div className="chip-row">
          {STATUSES.map((s) => (
            <button type="button" key={s} aria-pressed={status === s} className={`chip ${status === s ? 'active' : ''}`}
              onClick={() => { setStatus(s); setCursors([null]); }}>{s.replace('_', ' ')}</button>
          ))}
        </div>
        <div className="search-box grow" style={{ maxWidth: 340, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search this page: ref, machine, part, inspector…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search inspections" />
        </div>
      </div>

      {q.isLoading ? <SkeletonRows rows={8} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="clipboard" title={search ? 'No matches on this page' : 'No inspections found'}
              hint={own ? 'Submit your first FPA from the mobile app — it will appear here instantly.' : 'Try a different status filter, or wait for the next submission from the floor.'} />
          : <InspectionTable rows={rows} />}

      <div className="pager">
        <span>Page {cursors.length}{q.data ? ` · ${rows.length} shown` : ''}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevL" size={14} /> Previous
          </button>
          <button type="button" className="btn btn-sm" disabled={!q.data?.has_more}
            onClick={() => q.data?.next_cursor && setCursors((c) => [...c, q.data!.next_cursor])}>
            Next <Icon name="chevR" size={14} />
          </button>
        </span>
      </div>
    </>
  );
}
