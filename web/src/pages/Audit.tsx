import { useMemo, useState } from 'react';
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, errText, fmtDate, fmtDay, useDebouncedValue } from '../ui';
import type { AuditLog, CursorPage, Page, User } from '../types';
import { auditActorLabel } from '../listFilters';
import {
  AUDIT_ENTITY_OPTIONS, auditActionLabel, auditActionTone, auditActorDisplay,
  auditChainSummary, auditDateRangeInvalid, auditEntityLabel, type AuditChainResult,
} from '../auditUi';

export default function Audit() {
  const { user } = useAuth();
  const [search, setSearch] = useState('');
  const [entityType, setEntityType] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const resetPage = () => setCursors([null]);
  const invalidRange = auditDateRangeInvalid(dateFrom, dateTo);
  // Server-side filters: search matches action/entity/actor name/username.
  const debouncedSearch = useDebouncedValue(search.trim());
  const q = useQuery({
    enabled: !invalidRange,
    queryKey: ['audit', cursor, debouncedSearch, entityType, dateFrom, dateTo],
    queryFn: () => api<CursorPage<AuditLog>>(`/audit-logs${qs({
      limit: 50, cursor: cursor ?? undefined,
      search: debouncedSearch || undefined,
      entity_type: entityType || undefined,
      date_from: dateFrom ? `${dateFrom}T00:00:00+05:30` : undefined,
      date_to: dateTo ? `${dateTo}T23:59:59+05:30` : undefined,
    })}`),
    placeholderData: keepPreviousData,
  });
  // The audit API now returns actor_name; the users list is only a
  // fallback for rows from older responses.
  const usersQ = useQuery({
    queryKey: ['users'],
    queryFn: () => api<Page<User>>(`/users${qs({ page_size: 200 })}`),
    enabled: can(user, 'users:read'),
  });
  const usersById = useMemo(
    () => new Map((usersQ.data?.data ?? []).map((u) => [u.id, u])),
    [usersQ.data],
  );
  // Read-only chain verification (audit:read): recomputes every
  // entry_hash server-side. Result stays until re-run; a broken chain
  // is a red banner, never a toast that disappears.
  const verify = useMutation({
    mutationFn: () => api<AuditChainResult>('/audit-logs/verify-chain'),
  });
  const rows = q.data?.data ?? [];
  const filtering = !!search.trim() || !!entityType || !!dateFrom || !!dateTo;

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Audit Logs" sub="Hash-chained, tamper-evident record of every significant action" />
      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 360 }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search action, entity, user…" value={search}
            onChange={(e) => { setSearch(e.target.value); resetPage(); }} aria-label="Search audit logs" />
        </div>
        <select className="input filter-select" value={entityType} aria-label="Filter by entity type"
          onChange={(e) => { setEntityType(e.target.value); resetPage(); }}>
          <option value="">All entities</option>
          {AUDIT_ENTITY_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
        {/* IMP-08: see Inspections — DD/MM/YYYY in label/aria/hint so
            an en-US mm/dd/yyyy placeholder never conflicts; ISO values. */}
        <label className="date-filter" htmlFor="audit-date-from">From (DD/MM/YYYY)
          <input id="audit-date-from" type="date" lang="en-GB" className="input" value={dateFrom} max={dateTo || undefined}
            title="Date format: DD/MM/YYYY (day/month/year)"
            aria-describedby="audit-date-format"
            onChange={(e) => { setDateFrom(e.target.value); resetPage(); }} aria-label="Audit from date, format DD/MM/YYYY" />
        </label>
        <label className="date-filter" htmlFor="audit-date-to">to (DD/MM/YYYY)
          <input id="audit-date-to" type="date" lang="en-GB" className="input" value={dateTo} min={dateFrom || undefined}
            title="Date format: DD/MM/YYYY (day/month/year)"
            aria-describedby="audit-date-format"
            onChange={(e) => { setDateTo(e.target.value); resetPage(); }} aria-label="Audit to date, format DD/MM/YYYY" />
        </label>
        <span className="date-hint" id="audit-date-format">Format: DD/MM/YYYY{dateFrom || dateTo ? ` · ${dateFrom ? fmtDay(dateFrom) : '…'} to ${dateTo ? fmtDay(dateTo) : '…'}` : ''}</span>
        {filtering && (
          <button type="button" className="btn btn-sm"
            onClick={() => { setSearch(''); setEntityType(''); setDateFrom(''); setDateTo(''); resetPage(); }}>
            <Icon name="x" size={14} /> Clear
          </button>
        )}
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn" disabled={verify.isPending} onClick={() => verify.mutate()}>
            {verify.isPending ? <span className="spinner" /> : <Icon name="shield" size={15} />}
            {verify.isPending ? 'Verifying chain…' : 'Verify hash chain'}
          </button>
          <button type="button" className="btn" onClick={() => q.refetch()}><Icon name="sync" size={15} /> Refresh</button>
        </span>
      </div>

      {verify.isError && (
        <div className="banner banner-warn" role="alert"><Icon name="alertTriangle" size={18} />
          <div><b>Chain verification could not run</b> — {errText(verify.error)}</div>
        </div>
      )}
      {verify.data && (
        <div className={`banner ${verify.data.ok ? 'banner-info' : 'banner-warn'}`} role={verify.data.ok ? 'status' : 'alert'}>
          <Icon name={verify.data.ok ? 'checkCircle' : 'alertTriangle'} size={18} />
          <div><b>{verify.data.ok ? 'Audit chain verified' : 'Audit chain broken'}</b>
            {' '}{auditChainSummary(verify.data)}
            <span className="muted"> Verified {fmtDate(verify.data.verified_at)}.</span>
          </div>
        </div>
      )}

      {invalidRange && (
        <div className="banner banner-warn" role="alert"><Icon name="alertTriangle" size={18} />
          <div><b>From date is after To date</b> — swap or clear the dates to see audit entries.</div>
        </div>
      )}
      {invalidRange ? null
        : q.isLoading ? <SkeletonRows rows={8} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="audit" title={filtering ? 'No audit entries match filters' : 'No audit entries'} hint="Logins, reviews, configuration changes and exports are recorded here automatically." />
          : (
            <div className="table-wrap"><table style={{ minWidth: 940 }}>
              <thead><tr><th>When</th><th>Action</th><th>Entity</th><th>Actor</th><th>Entity ID</th></tr></thead>
              <tbody>
                {rows.map((a) => {
                  const actor = auditActorDisplay(a, auditActorLabel(a, usersById));
                  return (
                    <tr key={a.id}>
                      <td className="muted" style={{ whiteSpace: 'nowrap' }}>{fmtDate(a.created_at)}</td>
                      {/* One pill family for actions (was pill for danger,
                          square tag for everything else); role stays a
                          quiet tag so the action reads first. */}
                      <td><span className={`pill ${auditActionTone(a.action) === 'ng' ? 'pill-ng' : 'pill-info'}`}
                        title={a.action}><i className="pill-dot" />{auditActionLabel(a.action)}</span></td>
                      <td style={{ fontWeight: 600 }} title={a.entity_type}>{auditEntityLabel(a.entity_type)}</td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{actor.name}</div>
                        {actor.username && <div className="td-sub">@{actor.username}</div>}
                        {actor.role && <span className="tag" style={{ marginTop: 3 }}>{actor.role}</span>}
                      </td>
                      <td className="mono small muted" title={a.entity_id ?? undefined}>{a.entity_id ? a.entity_id.slice(0, 13) + '…' : '—'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table></div>
          )}

      <div className="pager">
        <span>Page {cursors.length}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-sm" disabled={cursors.length <= 1 || q.isFetching} onClick={() => setCursors((c) => c.slice(0, -1))}>
            <Icon name="chevronLeft" size={14} /> Previous</button>
          <button type="button" className="btn btn-sm" disabled={invalidRange || !q.data?.has_more || q.isFetching}
            onClick={() => q.data?.next_cursor && setCursors((c) => [...c, q.data!.next_cursor])}>
            Next <Icon name="chevronRight" size={14} /></button>
        </span>
      </div>
    </>
  );
}
