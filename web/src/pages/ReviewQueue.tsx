import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, ageLabel, fmtDate } from '../ui';
import type { CursorPage, Inspection } from '../types';

export default function ReviewQueue() {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<'ALL' | 'REJECTED' | 'UNDER_REVIEW'>('ALL');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const q = useQuery({
    queryKey: ['review-queue', cursor],
    queryFn: () => api<CursorPage<Inspection>>(`/reviews/queue?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`),
    refetchInterval: 60_000,
  });
  const rows = useMemo(() => (q.data?.data ?? []).filter((r) => filter === 'ALL' || r.status === filter), [q.data, filter]);
  const counts = useMemo(() => {
    const d = q.data?.data ?? [];
    return { all: d.length, rejected: d.filter((r) => r.status === 'REJECTED').length, review: d.filter((r) => r.status === 'UNDER_REVIEW').length };
  }, [q.data]);

  return (
    <>
      <PageHead title="Quality Review Queue" sub="Rejected and under-review FPAs awaiting a quality decision — oldest first. Four-eyes rule applies: you cannot approve your own inspection." />
      <div className="toolbar">
        <div className="chip-row">
          <button type="button" aria-pressed={filter === 'ALL'} className={`chip ${filter === 'ALL' ? 'active' : ''}`} onClick={() => setFilter('ALL')}>All open · {counts.all}{q.data?.has_more ? '+' : ''}</button>
          <button type="button" aria-pressed={filter === 'REJECTED'} className={`chip ${filter === 'REJECTED' ? 'active' : ''}`} onClick={() => setFilter('REJECTED')}>Rejected · {counts.rejected}</button>
          <button type="button" aria-pressed={filter === 'UNDER_REVIEW'} className={`chip ${filter === 'UNDER_REVIEW' ? 'active' : ''}`} onClick={() => setFilter('UNDER_REVIEW')}>Under Review · {counts.review}</button>
        </div>
        <button type="button" className="btn" style={{ marginLeft: 'auto' }} onClick={() => q.refetch()}><Icon name="refresh" size={15} /> Refresh</button>
      </div>

      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="shield" title="Queue clear — excellent" hint="No inspection is waiting on a quality decision. New rejections and review requests land here automatically." />
          : (
            <div className="table-wrap"><table>
              <thead><tr><th>Reference</th><th>Machine</th><th>Part</th><th>Inspector</th><th>Status</th><th>Waiting</th><th>Submitted</th><th /></tr></thead>
              <tbody>
                {rows.map((r) => {
                  const ageH = r.submitted_at ? (Date.now() - new Date(r.submitted_at).getTime()) / 3600_000 : null;
                  return (
                    <tr key={r.id} className="clickable" onClick={() => navigate(`/inspections/${r.id}`)}>
                      <td className="td-main mono">{r.inspection_number ?? '—'}</td>
                      <td className="mono" style={{ fontWeight: 650 }}>{r.machine?.code ?? '—'}</td>
                      <td className="mono">{r.part?.part_number ?? '—'}{r.part ? <span className="tag">Rev {r.part.revision_code}</span> : null}</td>
                      <td>{r.inspector?.full_name ?? '—'}</td>
                      <td><StatusPill status={r.status} /></td>
                      <td><span className={`pill ${ageH !== null && ageH > 24 ? 'pill-ng' : ageH !== null && ageH > 8 ? 'pill-warn' : 'pill-muted'}`}>
                        <Icon name="clock" size={12} />{ageLabel(ageH)}</span></td>
                      <td className="muted">{fmtDate(r.submitted_at ?? r.created_at)}</td>
                      <td><button type="button" className="btn btn-sm btn-primary"
                        aria-label={`Review inspection ${r.inspection_number ?? r.id.slice(0, 8)}`}
                        onClick={(e) => { e.stopPropagation(); navigate(`/inspections/${r.id}`); }}>Review</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table></div>
          )}
      <div className="pager">
        <span>Page {cursors.length}{q.data?.has_more ? ' · more waiting beyond this page' : ''}</span>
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
