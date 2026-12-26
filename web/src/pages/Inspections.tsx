import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { isInspectorOnly } from '../permissions';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, fmtDate, inspectionRefLabel } from '../ui';
import type { CursorPage, Inspection } from '../types';
import { INSPECTION_STATUSES, statusFromSearchParams } from '../listFilters';

const STATUSES = INSPECTION_STATUSES;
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
              <td><div className="td-main mono">{inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}</div><div className="td-sub">Rev {r.revision_number}{r.batch_lot ? ` · Lot ${r.batch_lot}` : ''}</div></td>
              <td><div className="td-main mono">{r.machine?.code ?? '—'}</div><div className="td-sub">{r.machine?.name ?? ''}</div></td>
              <td>{r.part ? <><span className="mono" style={{ fontWeight: 650 }}>{r.part.part_number}</span> <span className="tag">Rev {r.part.revision_code}</span></> : '—'}</td>
              <td>{r.inspector?.full_name ?? '—'}</td>
              <td><StatusPill status={r.status} /></td>
              <td className="muted">{fmtDate(r.submitted_at ?? r.created_at)}</td>
              <td><button type="button" className="btn btn-sm"
                aria-label={`View inspection ${inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}`}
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
  // Status filter lives in the URL (?status=APPROVED, or a comma list for
  // the dashboard Pending KPI) so KPI cards can deep-link a filtered list
  // and the filter survives back/forward navigation.
  const [searchParams, setSearchParams] = useSearchParams();
  const status = statusFromSearchParams(searchParams);
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  // Server-side search: debounce typing, reset to first page on change.
  useEffect(() => {
    const t = setTimeout(() => { setDebouncedSearch(search.trim()); setCursors([null]); }, 350);
    return () => clearTimeout(t);
  }, [search]);
  const setStatus = (s: string) => {
    setCursors([null]);
    setSearchParams(s === 'ALL' ? {} : { status: s }, { replace: true });
  };
  const cursor = cursors[cursors.length - 1];

  const q = useQuery({
    queryKey: ['inspections', status, cursor, debouncedSearch, dateFrom, dateTo],
    queryFn: () => api<CursorPage<Inspection>>(`/inspections${qs({
      status: status === 'ALL' ? undefined : status, limit: PAGE,
      cursor: cursor ?? undefined,
      search: debouncedSearch || undefined,
      // Date inputs are IST calendar days; send full-day UTC bounds.
      date_from: dateFrom ? `${dateFrom}T00:00:00+05:30` : undefined,
      date_to: dateTo ? `${dateTo}T23:59:59+05:30` : undefined,
    })}`),
  });
  const rows = q.data?.data ?? [];
  const filtering = !!debouncedSearch || !!dateFrom || !!dateTo;

  return (
    <>
      <PageHead title={own ? 'My Inspections' : 'Inspection Register'}
        sub={own ? 'Your First Piece Approvals — only your own records are visible.' : 'Every First Piece Approval, filterable by outcome.'} />
      <div className="toolbar">
        <div className="chip-row">
          {STATUSES.map((s) => (
            <button type="button" key={s} aria-pressed={status === s} className={`chip ${status === s ? 'active' : ''}`}
              onClick={() => setStatus(s)}>{s.replace('_', ' ')}</button>
          ))}
          {status.includes(',') && (
            <button type="button" aria-pressed={true} className="chip active" onClick={() => setStatus('ALL')}
              title="Clear this combined filter">
              {status.split(',').map((s) => s.replace('_', ' ')).join(' + ')} <Icon name="x" size={13} />
            </button>
          )}
        </div>
        <div className="search-box grow" style={{ maxWidth: 340, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search all: ref, machine, part, inspector, lot…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search inspections" />
        </div>
      </div>
      <div className="toolbar">
        <label className="date-filter" htmlFor="insp-date-from">Submitted from
          <input id="insp-date-from" type="date" className="input" value={dateFrom} max={dateTo || undefined}
            onChange={(e) => { setDateFrom(e.target.value); setCursors([null]); }} aria-label="Submitted from date" />
        </label>
        <label className="date-filter" htmlFor="insp-date-to">to
          <input id="insp-date-to" type="date" className="input" value={dateTo} min={dateFrom || undefined}
            onChange={(e) => { setDateTo(e.target.value); setCursors([null]); }} aria-label="Submitted to date" />
        </label>
        {filtering && (
          <button type="button" className="btn btn-sm"
            onClick={() => { setSearch(''); setDateFrom(''); setDateTo(''); setCursors([null]); }}>
            <Icon name="x" size={14} /> Clear search &amp; dates
          </button>
        )}
      </div>

      {q.isLoading ? <SkeletonRows rows={8} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="clipboard" title={filtering ? 'No inspections match search / dates' : 'No inspections found'}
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
