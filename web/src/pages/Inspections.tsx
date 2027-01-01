import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { isInspectorOnly } from '../permissions';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, fmtDate, fmtDay, inspectionRefLabel } from '../ui';
import type { CursorPage, Inspection } from '../types';
import { INSPECTION_STATUSES, createdFromFromSearchParams, statusFromSearchParams } from '../listFilters';
import { cleanMachineDisplayName, formatRevisionLabel } from '../displayLabels';

const STATUSES = INSPECTION_STATUSES;
const PAGE = 25;

export function InspectionTable({ rows }: { rows: Inspection[] }) {
  const navigate = useNavigate();
  return (
    <div className="table-wrap">
      <table style={{ minWidth: 1020 }}>
        <thead><tr><th>Reference</th><th>Machine</th><th>Part / Revision</th><th>Inspector</th><th>Status</th><th>Submitted</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="clickable" onClick={() => navigate(`/inspections/${r.id}`)}>
              <td style={{ minWidth: 220 }}><div className="td-main mono">{inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}</div><div className="td-sub">Rev {r.revision_number}{r.batch_lot ? ` · Lot ${r.batch_lot}` : ''}</div></td>
              <td style={{ minWidth: 220 }}><div className="td-main mono">{r.machine?.code ?? '—'}</div><div className="td-sub">{r.machine ? cleanMachineDisplayName(r.machine.name, r.machine.code).name : ''}</div></td>
              <td style={{ minWidth: 220 }}>{r.part ? <><span className="mono" style={{ fontWeight: 650 }}>{r.part.part_number}</span> <span className="tag">{formatRevisionLabel(r.part.revision_code)}</span></> : '—'}</td>
              <td style={{ minWidth: 150 }}>{r.inspector?.full_name ?? '—'}</td>
              <td><StatusPill status={r.status} /></td>
              {/* Drafts have no submitted_at: never present created_at as a
                  submission time (the Submitted date filter excludes them). */}
              <td className="muted" style={{ whiteSpace: 'nowrap' }}>
                {r.submitted_at ? fmtDate(r.submitted_at)
                  : <><span>Not submitted</span><div className="td-sub">Created {fmtDate(r.created_at)}</div></>}
              </td>
              <td><button type="button" className="btn btn-sm"
                aria-label={`View inspection ${inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}`}
                onClick={(e) => { e.stopPropagation(); navigate(`/inspections/${r.id}`); }}>
                View <Icon name="chevronRight" size={14} /></button></td>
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
  // Dashboard KPI deep-link window (created_at, matching the KPI count).
  const createdFrom = createdFromFromSearchParams(searchParams);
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
    const next: Record<string, string> = {};
    if (s !== 'ALL') next.status = s;
    if (createdFrom) next.created_from = createdFrom;
    setSearchParams(next, { replace: true });
  };
  const clearCreatedFrom = () => {
    setCursors([null]);
    setSearchParams(status === 'ALL' ? {} : { status }, { replace: true });
  };
  const cursor = cursors[cursors.length - 1];

  const q = useQuery({
    queryKey: ['inspections', status, cursor, debouncedSearch, dateFrom, dateTo, createdFrom],
    queryFn: () => api<CursorPage<Inspection>>(`/inspections${qs({
      status: status === 'ALL' ? undefined : status, limit: PAGE,
      cursor: cursor ?? undefined,
      search: debouncedSearch || undefined,
      // Date inputs are IST calendar days; send full-day UTC bounds.
      date_from: dateFrom ? `${dateFrom}T00:00:00+05:30` : undefined,
      // End of the IST day to microsecond precision (backend compares
      // submitted_at <= date_to; plain 23:59:59 dropped the last second).
      date_to: dateTo ? `${dateTo}T23:59:59.999999+05:30` : undefined,
      created_from: createdFrom || undefined,
    })}`),
  });
  const kind = searchParams.get('kind');
  const allRows = q.data?.data ?? [];
  const rows = kind ? allRows.filter((r) => (r.inspection_kind ?? 'FPA') === kind) : allRows;
  const hasSearchOrDates = !!debouncedSearch || !!dateFrom || !!dateTo;
  const filtering = hasSearchOrDates || !!createdFrom;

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
          {/* maxLength mirrors the API's search limit (120) — longer input
              would 422 and blank the whole register. */}
          <input className="input" placeholder="Search all: ref, machine, part, inspector, lot…" value={search} maxLength={120} onChange={(e) => setSearch(e.target.value)} aria-label="Search inspections" />
        </div>
      </div>
      <div className="toolbar">
        {/* IMP-08: lang="en-GB" asks the native picker for DD/MM/YYYY;
            the explicit format in label/aria/hint means an en-US
            browser's mm/dd/yyyy placeholder can never be mistaken
            for the entry order. Values stay ISO for the API. */}
        <label className="date-filter" htmlFor="insp-date-from">Submitted from (DD/MM/YYYY)
          <input id="insp-date-from" type="date" lang="en-GB" className="input" value={dateFrom} max={dateTo || undefined}
            title="Date format: DD/MM/YYYY (day/month/year)"
            aria-describedby="insp-date-format"
            onChange={(e) => { setDateFrom(e.target.value); setCursors([null]); }} aria-label="Submitted from date, format DD/MM/YYYY" />
        </label>
        <label className="date-filter" htmlFor="insp-date-to">to (DD/MM/YYYY)
          <input id="insp-date-to" type="date" lang="en-GB" className="input" value={dateTo} min={dateFrom || undefined}
            title="Date format: DD/MM/YYYY (day/month/year)"
            aria-describedby="insp-date-format"
            onChange={(e) => { setDateTo(e.target.value); setCursors([null]); }} aria-label="Submitted to date, format DD/MM/YYYY" />
        </label>
        <span className="date-hint" id="insp-date-format">Format: DD/MM/YYYY{dateFrom || dateTo ? ` · ${dateFrom ? fmtDay(dateFrom) : '…'} to ${dateTo ? fmtDay(dateTo) : '…'}` : ''}</span>
        {kind && <span className="chip active" title="Backend has no kind filter yet — filtered on this page">{kind} only (this page)</span>}
        {createdFrom && (
          <button type="button" className="chip active" onClick={clearCreatedFrom}
            title="Clear the dashboard window filter">
            Created since {fmtDay(createdFrom)} (dashboard window) <Icon name="x" size={13} />
          </button>
        )}
        {hasSearchOrDates && (
          <button type="button" className="btn btn-sm"
            // Clear the debounced term too (else the filtered query lingers
            // for the debounce window); the dashboard created_from window
            // has its own chip above and is left untouched here.
            onClick={() => { setSearch(''); setDebouncedSearch(''); setDateFrom(''); setDateTo(''); setCursors([null]); }}>
            <Icon name="x" size={14} /> Clear search &amp; dates
          </button>
        )}
      </div>

      {q.isLoading ? <SkeletonRows rows={8} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="inspections" title={filtering ? 'No inspections match search / dates' : 'No inspections found'}
              hint={own ? 'Submit your first FPA from the mobile app — it will appear here instantly.' : 'Try a different status filter, or wait for the next submission from the floor.'} />
          : <InspectionTable rows={rows} />}

      <div className="pager" style={{ flexWrap: 'wrap' }}>
        <span>Page {cursors.length}{q.data ? ` · ${rows.length} shown` : ''}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          {/* Disabled while fetching: a double-click on Next used to push
              the same cursor twice, landing on a duplicate page. */}
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1 || q.isFetching} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevronLeft" size={14} /> Previous
          </button>
          <button type="button" className="btn btn-sm" disabled={!q.data?.has_more || q.isFetching}
            onClick={() => {
              const next = q.data?.next_cursor;
              if (next) setCursors((c) => (c[c.length - 1] === next ? c : [...c, next]));
            }}>
            Next <Icon name="chevronRight" size={14} />
          </button>
        </span>
      </div>
    </>
  );
}
