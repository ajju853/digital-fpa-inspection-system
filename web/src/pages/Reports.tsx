import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob, qs } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, StatusPill, errText, fmtDate, useToast,
} from '../ui';
import type { Area, CursorPage, Inspection, Machine, Page, ReportCatalogItem, ReportExport, User } from '../types';
import { cleanReportParams } from '../validation';
import {
  areaOptions, inspectorOptionsFromInspections, inspectorOptionsFromUsers, machineOptions,
  type SelectOption,
} from '../listFilters';

const PARAM_LABELS: Record<string, string> = {
  inspection_id: 'Inspection ID', machine_id: 'Machine', area_id: 'Area',
  part_number: 'Part number', barcode: 'Barcode value', inspector_id: 'Inspector',
  date_from: 'Date from', date_to: 'Date to',
};

/** Params chosen by name from a dropdown; the submitted value stays the id. */
const DROPDOWN_PARAMS = new Set(['machine_id', 'area_id', 'inspector_id']);

export default function Reports() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<ReportCatalogItem | null>(null);
  const [format, setFormat] = useState<'EXCEL' | 'PDF'>('EXCEL');
  const [params, setParams] = useState<Record<string, string>>({});

  const catalog = useQuery({ queryKey: ['report-catalog'], queryFn: () => api<ReportCatalogItem[]>('/reports/catalog') });
  const exportsQ = useQuery({ queryKey: ['report-exports'], queryFn: () => api<ReportExport[]>('/reports/exports'), refetchInterval: 30_000 });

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
  // (no users:read) — for them inspector names come from real inspections.
  const canReadUsers = can(user, 'users:read');
  const usersQ = useQuery({
    queryKey: ['users'],
    queryFn: () => api<Page<User>>(`/users${qs({ page_size: 200 })}`),
    enabled: needs('inspector_id') && canReadUsers,
  });
  const inspectorFallbackQ = useQuery({
    queryKey: ['report-inspector-options'],
    queryFn: () => api<CursorPage<Inspection>>('/inspections?limit=100'),
    enabled: needs('inspector_id') && !canReadUsers,
  });

  const dropdownFor = (p: string): { options: SelectOption[]; loading: boolean; failed: boolean } | null => {
    if (!DROPDOWN_PARAMS.has(p)) return null;
    if (p === 'machine_id') return { options: machineOptions(machinesQ.data?.data ?? []), loading: machinesQ.isLoading, failed: machinesQ.isError };
    if (p === 'area_id') return { options: areaOptions(areasQ.data ?? []), loading: areasQ.isLoading, failed: areasQ.isError };
    if (canReadUsers) return { options: inspectorOptionsFromUsers(usersQ.data?.data ?? []), loading: usersQ.isLoading, failed: usersQ.isError };
    return { options: inspectorOptionsFromInspections(inspectorFallbackQ.data?.data ?? []), loading: inspectorFallbackQ.isLoading, failed: inspectorFallbackQ.isError };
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
    try {
      const { blob, filename } = await apiBlob(`/reports/exports/${exp.id}/download`);
      downloadBlob(blob, filename ?? `${exp.report_code}.${exp.format === 'PDF' ? 'pdf' : 'xlsx'}`);
      toast('success', 'Report downloaded');
    } catch (e) { toast('error', errText(e)); }
  }

  return (
    <>
      <PageHead title="Reports Centre" sub="Ten audit-ready quality reports — Excel or PDF, every export logged" />

      {catalog.isLoading ? <SkeletonRows rows={4} />
        : catalog.isError ? <ErrorState error={catalog.error} onRetry={() => catalog.refetch()} />
        : (catalog.data ?? []).length === 0
          ? <EmptyState icon="chart" title="No reports in catalog" hint="The report catalog is served by the backend; nothing is available to generate yet." />
        : (
          <div className="grid-3" style={{ marginBottom: 22 }}>
            {(catalog.data ?? []).map((r, i) => (
              <div className="card report-card" key={r.code} style={{ animation: `pageIn .4s ${i * 45}ms ease both` }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
                  <span className="kpi-icon" style={{ margin: 0, width: 32, height: 32 }}><Icon name="chart" size={16} /></span>
                  <span className="pill pill-grad mono">{r.code}</span>
                </div>
                <h2>{r.name}</h2>
                <p className="small muted" style={{ margin: '4px 0 10px' }}>
                  {r.params.length ? `Filters: ${r.params.map((p) => PARAM_LABELS[p] ?? p).join(', ')}` : 'No filters — full report'}
                </p>
                <button type="button" className="btn btn-primary btn-sm" style={{ width: '100%', justifyContent: 'center' }}
                  onClick={() => { setSelected(r); setParams({}); setFormat('EXCEL'); }}>
                  <Icon name="download" size={15} /> Generate
                </button>
              </div>
            ))}
          </div>
        )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="card-head" style={{ padding: '20px 22px 0' }}>
          <div><h2>Recent Exports</h2><div className="sub">Your latest generated reports, ready to re-download</div></div>
          <button type="button" className="btn btn-sm right" onClick={() => exportsQ.refetch()}><Icon name="refresh" size={14} /> Refresh</button>
        </div>
        <div style={{ padding: '0 22px 20px' }}>
          {exportsQ.isLoading ? <SkeletonRows rows={3} />
            : exportsQ.isError ? <ErrorState error={exportsQ.error} onRetry={() => exportsQ.refetch()} />
            : (exportsQ.data ?? []).length === 0
              ? <EmptyState icon="chart" title="No exports yet" hint="Generate any report above — it will be listed here with row count and download." />
              : (
                <div className="table-wrap" style={{ boxShadow: 'none' }}><table>
                  <thead><tr><th>Report</th><th>Format</th><th>Status</th><th>Rows</th><th>Size</th><th>Generated</th><th style={{ textAlign: 'right' }}>Download</th></tr></thead>
                  <tbody>
                    {(exportsQ.data ?? []).slice(0, 10).map((e) => (
                      <tr key={e.id}>
                        <td className="td-main mono">{e.report_code}</td>
                        <td><span className="tag">{e.format}</span></td>
                        <td><StatusPill status={e.status} />{e.error_message && <div className="td-sub" style={{ color: 'var(--ng)' }}>{e.error_message}</div>}</td>
                        <td className="num">{e.row_count ?? '—'}</td>
                        <td className="num muted">{e.size_bytes ? `${Math.max(1, Math.round(e.size_bytes / 1024))} KB` : '—'}</td>
                        <td className="muted">{fmtDate(e.created_at)}</td>
                        <td style={{ textAlign: 'right' }}>
                          <button type="button" className="btn btn-sm" disabled={e.status !== 'COMPLETED'} onClick={() => download(e)}>
                            <Icon name="download" size={14} /> Download
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
        </div>
      </div>

      {selected && (
        <Modal title={`${selected.code} — ${selected.name}`} onClose={() => setSelected(null)}>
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
              return (
                <div className="field" key={p}>
                  <label htmlFor={`report-param-${p}`}>{PARAM_LABELS[p] ?? p} <span className="muted">(optional)</span></label>
                  {dd && !dd.failed ? (
                    <select id={`report-param-${p}`} className="input" value={params[p] ?? ''} disabled={dd.loading}
                      onChange={(e) => setParams({ ...params, [p]: e.target.value })}>
                      <option value="">{dd.loading ? 'Loading…' : `All ${(PARAM_LABELS[p] ?? p).toLowerCase()}s — no filter`}</option>
                      {dd.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  ) : (
                    <>
                      <input id={`report-param-${p}`} className="input" type={p.startsWith('date') ? 'date' : 'text'} value={params[p] ?? ''}
                        onChange={(e) => setParams({ ...params, [p]: e.target.value })} />
                      {dd?.failed && <span className="hint">Couldn’t load the {(PARAM_LABELS[p] ?? p).toLowerCase()} list — paste the ID, or leave blank for all.</span>}
                    </>
                  )}
                </div>
              );
            })}
            {selected.params.length === 0 && <p className="muted small full" style={{ margin: 0 }}>This report takes no filters.</p>}
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setSelected(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={generate.isPending} onClick={() => generate.mutate()}>
              {generate.isPending ? <span className="spinner" /> : <Icon name="zap" size={15} />}
              {generate.isPending ? 'Generating…' : `Generate ${format}`}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
