import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, ageLabel, fmtDate, inspectionRefLabel } from '../ui';
import type { Area, CursorPage, Inspection } from '../types';
import { areaOptions, filterReviewRows, queueMachineOptions } from '../listFilters';
import { useReviewCounts } from '../reviewCount';
import { useAuth } from '../auth';
import { canReviewInspections } from '../permissions';
import { formatRevisionLabel } from '../displayLabels';

export default function ReviewQueue() {
  const { user } = useAuth();
  const canDecide = canReviewInspections(user); // QE/QM; Admin read-only queue
  const navigate = useNavigate();
  const [filter, setFilterRaw] = useState<'ALL' | 'REJECTED' | 'UNDER_REVIEW'>('ALL');
  const [areaId, setAreaIdRaw] = useState('');
  const [machineId, setMachineIdRaw] = useState('');
  const [search, setSearchRaw] = useState('');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  // Filters apply to the loaded page only, so any filter change returns
  // to the first (oldest) page — otherwise a filter set on page 2+
  // silently searches just that page and can report "no matches" while
  // matching records wait on page 1.
  const setFilter = (v: 'ALL' | 'REJECTED' | 'UNDER_REVIEW') => { setFilterRaw(v); setCursors([null]); };
  const setAreaId = (v: string) => { setAreaIdRaw(v); setCursors([null]); };
  const setMachineId = (v: string) => { setMachineIdRaw(v); setCursors([null]); };
  const setSearch = (v: string) => { setSearchRaw(v); setCursors([null]); };
  const cursor = cursors[cursors.length - 1];
  const q = useQuery({
    queryKey: ['review-queue', cursor],
    queryFn: () => api<CursorPage<Inspection>>(`/reviews/queue?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`),
    refetchInterval: 60_000,
  });
  const areasQ = useQuery({ queryKey: ['areas'], queryFn: () => api<Area[]>('/production-areas') });
  // Client-side filtering of the loaded page, same pattern as the status
  // chips and the Inspections search box.
  const rows = useMemo(
    () => filterReviewRows(q.data?.data ?? [], { status: filter, areaId, machineId, search }),
    [q.data, filter, areaId, machineId, search],
  );
  const machineOpts = useMemo(() => queueMachineOptions(q.data?.data ?? []), [q.data]);
  const filtering = filter !== 'ALL' || !!areaId || !!machineId || !!search.trim();
  // Exact totals from the shared count query (same cache as the
  // sidebar badge) — never this page's row count.
  const countsQ = useReviewCounts(true);
  const counts = countsQ.data;

  return (
    <>
      <PageHead title="Quality Review Queue" sub={canDecide
        ? 'Rejected and under-review FPAs awaiting a quality decision — oldest first. Four-eyes rule applies: you cannot approve your own inspection.'
        : 'Read-only view — rejected and under-review FPAs awaiting a QE/QM quality decision, oldest first.'} />
      <div className="toolbar">
        <div className="chip-row">
          <button type="button" aria-pressed={filter === 'ALL'} className={`chip ${filter === 'ALL' ? 'active' : ''}`} onClick={() => setFilter('ALL')}>All open · {counts ? counts.all : '…'}</button>
          <button type="button" aria-pressed={filter === 'REJECTED'} className={`chip ${filter === 'REJECTED' ? 'active' : ''}`} onClick={() => setFilter('REJECTED')}>Rejected · {counts ? counts.rejected : '…'}</button>
          <button type="button" aria-pressed={filter === 'UNDER_REVIEW'} className={`chip ${filter === 'UNDER_REVIEW' ? 'active' : ''}`} onClick={() => setFilter('UNDER_REVIEW')}>Under Review · {counts ? counts.review : '…'}</button>
        </div>
        <button type="button" className="btn" style={{ marginLeft: 'auto' }} onClick={() => { q.refetch(); countsQ.refetch(); }}><Icon name="sync" size={15} /> Refresh</button>
      </div>
      <div className="toolbar">
        <label className="small muted" htmlFor="review-area-filter" style={{ fontWeight: 650 }}>Area</label>
        <select id="review-area-filter" className="input filter-select" value={areaId} onChange={(e) => setAreaId(e.target.value)}
          title={areaOptions(areasQ.data ?? []).find((o) => o.value === areaId)?.label ?? 'All areas'}>
          <option value="">All areas</option>
          {areaOptions(areasQ.data ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        <label className="small muted" htmlFor="review-machine-filter" style={{ fontWeight: 650 }}>Machine</label>
        <select id="review-machine-filter" className="input filter-select" value={machineId} onChange={(e) => setMachineId(e.target.value)}
          title={machineOpts.find((o) => o.value === machineId)?.label ?? 'All machines'}>
          <option value="">All machines</option>
          {/* Options come from the loaded page only; keep a selected machine
              visible (honestly labelled) after paging/refetch drops it from
              the options, instead of the select silently reading
              "All machines" while the filter is still applied. */}
          {machineId && !machineOpts.some((o) => o.value === machineId) && (
            <option value={machineId}>Selected machine (not on this page)</option>
          )}
          {machineOpts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        <div className="search-box grow" style={{ maxWidth: 340, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search this page: ref, machine, part, inspector…" value={search}
            onChange={(e) => setSearch(e.target.value)} aria-label="Search review queue" />
        </div>
        {filtering && (
          <button type="button" className="btn btn-sm" onClick={() => { setFilter('ALL'); setAreaId(''); setMachineId(''); setSearch(''); }}>
            <Icon name="x" size={14} /> Clear filters
          </button>
        )}
      </div>
      {areasQ.isError && <p className="small muted" style={{ marginTop: -6 }}>Area list couldn’t load — area filter unavailable, other filters still work.</p>}
      {countsQ.isError && <p className="small muted" role="alert">Queue counts couldn’t load — chip totals may be stale. <button type="button" className="btn btn-sm" onClick={() => countsQ.refetch()}>Retry counts</button></p>}

      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="review" title={filtering ? 'No matches on this page' : 'Queue clear — excellent'}
              hint={filtering ? 'No queued inspection matches these filters. Clear them or check the next page.' : 'No inspection is waiting on a quality decision. New rejections and review requests land here automatically.'}
              action={filtering ? <button type="button" className="btn" onClick={() => { setFilter('ALL'); setAreaId(''); setMachineId(''); setSearch(''); }}><Icon name="x" size={14} /> Clear filters</button> : undefined} />
          : (
            <div className="table-wrap"><table style={{ minWidth: 880 }}>
              <thead><tr><th>Reference</th><th>Machine</th><th>Part</th><th>Inspector</th><th>Status</th><th>Waiting</th><th>Submitted</th><th aria-label="Action" /></tr></thead>
              <tbody>
                {rows.map((r) => {
                  const ageH = r.submitted_at ? (Date.now() - new Date(r.submitted_at).getTime()) / 3600_000 : null;
                  return (
                    <tr key={r.id} className="clickable" onClick={() => navigate(`/inspections/${r.id}`, { state: { from: '/reviews' } })}>
                      <td className="td-main mono" style={{ minWidth: 220 }}>{inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}</td>
                      <td className="mono" style={{ fontWeight: 650 }}>{r.machine?.code ?? '—'}</td>
                      <td className="mono" style={{ minWidth: 200 }}>{r.part?.part_number ?? '—'}{r.part ? <span className="tag">{formatRevisionLabel(r.part.revision_code)}</span> : null}</td>
                      <td style={{ minWidth: 150 }} title={r.inspector?.full_name ?? undefined}>{r.inspector?.full_name ?? '—'}</td>
                      <td><StatusPill status={r.status} /></td>
                      <td><span className={`pill ${ageH !== null && ageH > 8 ? 'pill-warn' : 'pill-muted'}`} title="Waiting time">
                        <Icon name="clock" size={12} />{ageLabel(ageH)}</span></td>
                      <td className="muted">{fmtDate(r.submitted_at ?? r.created_at)}</td>
                      <td><button type="button" className="btn btn-sm btn-white"
                        aria-label={`${canDecide ? 'Review' : 'View'} inspection ${inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}`}
                        onClick={(e) => { e.stopPropagation(); navigate(`/inspections/${r.id}`, { state: { from: '/reviews' } }); }}>{canDecide ? 'Review' : 'View'}</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table></div>
          )}
      {(cursors.length > 1 || q.data?.has_more) && <div className="pager">
        <span>Page {cursors.length} · showing {rows.length} of {(q.data?.data ?? []).length} on this page{counts ? ` · ${counts.all} open total` : ''}{q.data?.has_more ? ' · more waiting beyond this page' : ''}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1 || q.isFetching} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevronLeft" size={14} /> Previous
          </button>
          <button type="button" className="btn btn-sm" disabled={!q.data?.has_more || q.isFetching}
            onClick={() => q.data?.next_cursor && setCursors((c) => (c[c.length-1] === q.data!.next_cursor ? c : [...c, q.data!.next_cursor]))}>
            Next <Icon name="chevronRight" size={14} />
          </button>
        </span>
      </div>}
    </>
  );
}
