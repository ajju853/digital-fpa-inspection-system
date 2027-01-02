import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob, qs } from '../api';
import { useAuth } from '../auth';
import { can, hasRole } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, StatusPill, errText, fmtDate, useToast,
} from '../ui';
import type { Area, Machine, Page, ReportCatalogItem, ReportExport, ReportInspectorOption, User } from '../types';
import { cleanReportParams } from '../validation';
import {
  areaOptions, inspectorOptionsFromReportOptions, inspectorOptionsFromUsers, machineOptions,
  type SelectOption,
} from '../listFilters';
import {
  PARAM_LABELS, REPORT_STATUS_OPTIONS, blankOptionLabel, formatExportSize,
  isParamRequired, paramInputType, reportParamSummary, requiredParamsMissing,
} from '../reportsUi';
import AuditDossierTab from '../ai/AuditDossierTab';
import { useAiHealth } from '../ai/aiApi';

const PARAM_PLACEHOLDERS: Record<string, string> = {
  inspection_id: 'Paste the inspection ID',
  barcode: 'Scan or type the barcode value',
  part_number: 'Exact part number',
};
const PARAM_HINTS: Record<string, string> = {
  inspection_id: 'Required — copy the ID from the inspection detail page URL.',
  barcode: 'Required — internal, external or bin-card barcode.',
  month: 'Leave blank for all time.',
};

/** Params chosen by name from a dropdown; the submitted value stays the id. */
const DROPDOWN_PARAMS = new Set(['machine_id', 'area_id', 'inspector_id', 'status']);

export default function Reports() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<ReportCatalogItem | null>(null);
  const [format, setFormat] = useState<'EXCEL' | 'PDF'>('EXCEL');
  const [params, setParams] = useState<Record<string, string>>({});
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  // V2 audit dossier tab — only when AI is enabled (zero dead UI);
  // ?tab=dossier deep-links it.
  const [searchParams, setSearchParams] = useSearchParams();
  const { aiEnabled } = useAiHealth();
  // Backend POST /ai/dossier is QE/QM-only (_require_roles) — an
  // Administrator-only user would get a guaranteed 403, so the tab
  // is hidden for them (Admin+QM still qualifies via QM).
  const canDossier = hasRole(
    user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER');
  const view = aiEnabled && canDossier
    && searchParams.get('tab') === 'dossier'
    ? 'dossier' : 'reports';

  const catalog = useQuery({ queryKey: ['report-catalog'], queryFn: () => api<ReportCatalogItem[]>('/reports/catalog'), enabled: view === 'reports' });
  const exportsQ = useQuery({ queryKey: ['report-exports'], queryFn: () => api<ReportExport[]>('/reports/exports'), refetchInterval: view === 'reports' ? 30_000 : false, enabled: view === 'reports' });

  // Name dropdowns for machine/area/inspector params — fetched only when the
  // open report actually takes that filter. Values submitted are still ids,
  // so report generation behaviour is unchanged.
  const needs = (p: string) => !!selected?.params.includes(p);
  const machinesQ = useQuery({
    queryKey: ['machines'],
    queryFn: () => api<Page<Machine>>(`/machines${qs({ page_size: 200 })}`),
    enabled: needs('machine_id'),
  });
  const areasQ = useQuery({
    queryKey: ['areas'],
    queryFn: () => api<Area[]>('/production-areas'),
    enabled: needs('area_id'),
  });
  // Quality Engineers may generate reports but cannot read the users list
  // (no users:read) — for them inspector names come from the dedicated
  // inspector-options endpoint (every inspector with inspections).
  const canReadUsers = can(user, 'users:read');
  const usersQ = useQuery({
    queryKey: ['users'],
    queryFn: () => api<Page<User>>(`/users${qs({ page_size: 200 })}`),
    enabled: needs('inspector_id') && canReadUsers,
  });
  const inspectorFallbackQ = useQuery({
    queryKey: ['report-inspector-options'],
    queryFn: () => api<ReportInspectorOption[]>('/reports/inspector-options'),
    enabled: needs('inspector_id') && !canReadUsers,
  });

  const dropdownFor = (p: string): { options: SelectOption[]; loading: boolean; failed: boolean } | null => {
    if (!DROPDOWN_PARAMS.has(p)) return null;
    if (p === 'status') return { options: REPORT_STATUS_OPTIONS, loading: false, failed: false };
    if (p === 'machine_id') return { options: machineOptions(machinesQ.data?.data ?? []), loading: machinesQ.isLoading, failed: machinesQ.isError };
    if (p === 'area_id') return { options: areaOptions(areasQ.data ?? []), loading: areasQ.isLoading, failed: areasQ.isError };
    if (canReadUsers) return { options: inspectorOptionsFromUsers(usersQ.data?.data ?? []), loading: usersQ.isLoading, failed: usersQ.isError };
    return { options: inspectorOptionsFromReportOptions(inspectorFallbackQ.data ?? []), loading: inspectorFallbackQ.isLoading, failed: inspectorFallbackQ.isError };
  };

  const generate = useMutation({
    mutationFn: () => {
      const { values, error } = cleanReportParams(params);
      if (error) throw new Error(error);
      return api<ReportExport>('/reports/exports', {
        method: 'POST',
        body: { report_code: selected!.code, format, parameters: values },
      });
    },
    onSuccess: (exp) => {
      if (exp.status === 'FAILED') {
        toast('error', `${exp.report_code} generation failed${exp.error_message ? `: ${exp.error_message}` : ''}`);
      } else {
        toast('success', `${exp.report_code} ${exp.format} generated${exp.row_count !== null ? ` · ${exp.row_count} rows` : ''}`);
      }
      setSelected(null); setParams({});
      qc.invalidateQueries({ queryKey: ['report-exports'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  async function download(exp: ReportExport) {
    if (downloadingId) return;
    setDownloadingId(exp.id);
    try {
      const { blob, filename } = await apiBlob(`/reports/exports/${exp.id}/download`);
      downloadBlob(blob, filename ?? `${exp.report_code}.${exp.format === 'PDF' ? 'pdf' : 'xlsx'}`);
      toast('success', 'Report downloaded');
    } catch (e) { toast('error', errText(e)); }
    finally { setDownloadingId(null); }
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      {/* IMP-09: 10 cards never strand R9/R10. >=1240px styles.css
          gives 5x2 and <=767px 2/1-col rows divide evenly; in between
          a 6-col grid tiles 3/3/2/2 (last four cards span 3) so every
          row fills the full width instead of 4/4/2 with a half row. */}
      <style>{'@media(min-width:768px) and (max-width:1239px){.reports-grid[data-balanced-grid]{grid-template-columns:repeat(6,minmax(0,1fr))} .reports-grid[data-balanced-grid]>*{grid-column:span 2} .reports-grid[data-balanced-grid]>*:nth-child(n+7){grid-column:span 3}}'}</style>
      <PageHead title="Reports Centre" sub="Ten audit-ready quality reports — Excel or PDF, every export logged" />

      {aiEnabled && canDossier && (
        <div className="chip-row" role="tablist" aria-label="Reports sections"
          style={{ marginBottom: 18 }}>
          <button type="button" role="tab" aria-selected={view === 'reports'}
            className={`chip ${view === 'reports' ? 'active' : ''}`}
            onClick={() => setSearchParams({})}>R1–R10 Reports</button>
          <button type="button" role="tab" aria-selected={view === 'dossier'}
            className={`chip ${view === 'dossier' ? 'active' : ''}`}
            onClick={() => setSearchParams({ tab: 'dossier' })}>
            ✦ Audit Dossier
          </button>
        </div>
      )}
      {view === 'dossier' ? <AuditDossierTab /> : (<>

      {catalog.isLoading ? <SkeletonRows rows={4} />
        : catalog.isError ? <ErrorState error={catalog.error} onRetry={() => catalog.refetch()} />
        : (catalog.data ?? []).length === 0
          ? <EmptyState icon="report" title="No reports in catalog" hint="The report catalog is served by the backend; nothing is available to generate yet." />
        : (
          <div className="reports-grid" data-balanced-grid style={{ marginBottom: 22 }}>
            {(catalog.data ?? []).map((r, i) => (
              <div className="card report-card" key={r.code} style={{ display: 'flex', flexDirection: 'column', animation: `pageIn .4s ${i * 45}ms ease both` }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
                  <span className="kpi-icon" style={{ margin: 0, width: 32, height: 32 }}><Icon name="report" size={16} /></span>
                  <span className="pill pill-grad mono">{r.code}</span>
                </div>
                <h2>{r.name}</h2>
                <p className="small muted" style={{ margin: '4px 0 10px' }}>
                  {r.params.length ? `Filters: ${r.params.map((p) => PARAM_LABELS[p] ?? p).join(', ')}` : 'No filters — full report'}
                </p>
                <button type="button" className="btn report-generate" aria-label={`Generate ${r.code} — ${r.name}`}
                  style={{ width: '100%', justifyContent: 'center', marginTop: 'auto', minHeight: 42, fontWeight: 750 }}
                  onClick={() => { setSelected(r); setParams({}); setFormat('EXCEL'); }}>
                  <Icon name="download" size={15} /> Generate
                </button>
              </div>
            ))}
          </div>
        )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="card-head" style={{ padding: '20px 22px 0' }}>
          <div><h2>Recent Exports</h2><div className="sub">Your latest generated reports, ready to re-download{(exportsQ.data ?? []).length > 10 ? ` · showing latest 10 of ${exportsQ.data!.length}` : ''}</div></div>
          <button type="button" className="btn btn-sm right" onClick={() => exportsQ.refetch()}><Icon name="sync" size={14} /> Refresh</button>
        </div>
        <div style={{ padding: '0 22px 20px' }}>
          {exportsQ.isLoading ? <SkeletonRows rows={3} />
            : exportsQ.isError ? <ErrorState error={exportsQ.error} onRetry={() => exportsQ.refetch()} />
            : (exportsQ.data ?? []).length === 0
              ? <EmptyState icon="report" title="No exports yet" hint="Generate any report above — it will be listed here with row count and download." />
              : (
                <div className="table-wrap" style={{ boxShadow: 'none' }}><table style={{ minWidth: 1040 }}>
                  <thead><tr><th>Report</th><th>Format</th><th>Status</th><th>Rows</th><th>Size</th><th>Generated</th><th style={{ textAlign: 'right' }}>Download</th></tr></thead>
                  <tbody>
                    {(exportsQ.data ?? []).slice(0, 10).map((e) => (
                      <tr key={e.id}>
                        <td className="td-main mono" style={{ minWidth: 280 }}>{e.report_code}
                          <div className="td-sub" style={{ fontWeight: 400 }} title={JSON.stringify(e.parameters)}>{reportParamSummary(e.parameters)}</div></td>
                        <td><span className="tag">{e.format}</span></td>
                        <td style={{ minWidth: 230 }}><StatusPill status={e.status} />{e.error_message && <div className="td-sub" style={{ color: 'var(--ng)' }}>{e.error_message}</div>}</td>
                        <td className="num">{e.row_count ?? '—'}</td>
                        <td className="num muted">{formatExportSize(e.size_bytes)}</td>
                        <td className="muted" style={{ whiteSpace: 'nowrap' }}>{fmtDate(e.created_at)}</td>
                        <td style={{ textAlign: 'right' }}>
                          <button type="button" className="btn btn-sm" disabled={e.status !== 'COMPLETED' || downloadingId !== null}
                            title={e.status !== 'COMPLETED' ? `Not downloadable — export is ${e.status.toLowerCase()}` : undefined}
                            aria-label={`Download ${e.report_code} ${e.format} export`}
                            onClick={() => download(e)}>
                            {downloadingId === e.id ? <span className="spinner" /> : <Icon name="download" size={14} />}
                            {downloadingId === e.id ? 'Downloading…' : 'Download'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
        </div>
      </div>

      </>)}
      {selected && (
        <Modal title={`${selected.code} — ${selected.name}`}
          onClose={() => { if (!generate.isPending) setSelected(null); }}>
          <div className="form-grid">
            <div className="field full"><label>Format</label>
              <div className="chip-row">
                {(['EXCEL', 'PDF'] as const).map((f) => (
                  <button key={f} type="button" aria-pressed={format === f} className={`chip ${format === f ? 'active' : ''}`} onClick={() => setFormat(f)}>
                    {f === 'EXCEL' ? 'Excel (.xlsx)' : 'PDF'}
                  </button>
                ))}
              </div></div>
            {selected.params.map((p) => {
              const dd = dropdownFor(p);
              const required = isParamRequired(selected.code, p);
              return (
                <div className="field" key={p}>
                  <label htmlFor={`report-param-${p}`}>{PARAM_LABELS[p] ?? p} <span className="muted">({required ? 'required' : 'optional'})</span></label>
                  {dd && !dd.failed ? (
                    <>
                      <select id={`report-param-${p}`} className="input" value={params[p] ?? ''} disabled={dd.loading}
                        onChange={(e) => setParams({ ...params, [p]: e.target.value })}>
                        <option value="">{dd.loading ? 'Loading…' : blankOptionLabel(p)}</option>
                        {dd.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                      </select>
                      {!dd.loading && dd.options.length === 0 && (
                        <span className="hint">No {(PARAM_LABELS[p] ?? p).toLowerCase()}s available to filter by yet.</span>
                      )}
                    </>
                  ) : (
                    <>
                      <input id={`report-param-${p}`} className="input" type={paramInputType(p)} lang="en-GB"
                        required={required} aria-required={required}
                        placeholder={PARAM_PLACEHOLDERS[p]}
                        min={p === 'date_to' ? params.date_from || undefined : undefined}
                        max={p === 'date_from' ? params.date_to || undefined : undefined}
                        value={params[p] ?? ''}
                        onChange={(e) => setParams({ ...params, [p]: e.target.value })} />
                      {dd?.failed
                        ? <span className="hint">Couldn’t load the {(PARAM_LABELS[p] ?? p).toLowerCase()} list — paste the ID, or leave blank{p === 'inspector_id' ? ' for your own inspections' : ' for all'}.</span>
                        : paramInputType(p) === 'date'
                          ? <span className="hint">DD/MM/YYYY{PARAM_HINTS[p] ? ` — ${PARAM_HINTS[p]}` : ''}</span>
                          : PARAM_HINTS[p] && <span className="hint">{PARAM_HINTS[p]}</span>}
                    </>
                  )}
                </div>
              );
            })}
            {selected.params.length === 0 && <p className="muted small full" style={{ margin: 0 }}>This report takes no filters.</p>}
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" disabled={generate.isPending} onClick={() => setSelected(null)}>Cancel</button>
            <button type="button" className="btn btn-primary"
              disabled={generate.isPending || requiredParamsMissing(selected.code, params)}
              title={requiredParamsMissing(selected.code, params) ? 'Fill the required filter first' : undefined}
              onClick={() => generate.mutate()}>
              {generate.isPending ? <span className="spinner" /> : <Icon name="report" size={15} />}
              {generate.isPending ? 'Generating…' : `Generate ${format}`}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
