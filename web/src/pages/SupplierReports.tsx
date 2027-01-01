import { useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { downloadBlob } from '../api';
import { useAuth } from '../auth';
import {
  canCloseScar, canConfigScorecard, canManageScar, canViewNcr,
} from '../permissions';
import {
  EmptyState, ErrorState, Icon, PageHead, SkeletonRows,
  TruncationBanner, errText, fmtDate, useToast,
} from '../ui';
import {
  closeScar, createScorecardConfig, downloadScarPdf,
  downloadSqmReport, fetchScars, fetchScorecardConfig,
  fetchScorecardSummary, fetchSqmReport, fetchTraceability,
  fmtMetric, logScarResponse, startScarMonitoring, tierLabel,
  tierPillClass, type SqmReportCode, type Traceability,
} from '../sqm';
import { deepLinkId, useDeepLinkHighlight } from '../ai/aiApi';
import '../ai/ai.css';

// SQM Phase 3: S1 scorecard summary, S2 monthly trend, S3 defects
// pareto, S4 open SCAR aging + hold lots, genealogy/recall search,
// QM scorecard config. Real API data only; null metrics render
// "No Data" (zero/below-min lots), never a fabricated score.
// Internal-only V1: QE logs the supplier reply; no supplier login.

const TABS: [SqmReportCode | 'TRACE' | 'SCARS', string][] = [
  ['S1', 'S1 Scorecard'], ['S2', 'S2 Monthly trend'],
  ['S3', 'S3 Defects pareto'], ['S4', 'S4 SCAR aging / holds'],
  ['SCARS', 'SCARs'], ['TRACE', 'Genealogy / recall'],
];

export default function SupplierReports() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [searchParams] = useSearchParams();
  // ?scar= deep link (Copilot evidence): land on SCARs, highlight row.
  const deepLinkScarId = deepLinkId(searchParams, 'scar');
  const [tab, setTab] = useState<SqmReportCode | 'TRACE' | 'SCARS'>(
    deepLinkScarId ? 'SCARS' : 'S1');
  const [batchNo, setBatchNo] = useState('');
  const [trace, setTrace] = useState<Traceability | null>(null);
  // Latest trace query issued: a slow earlier search must never
  // overwrite (or resurrect) results for a newer query.
  const traceQuery = useRef('');
  const [responseDraft, setResponseDraft] = useState<
    Record<string, string>>({});
  const [configForm, setConfigForm] = useState<
    Record<string, string> | null>(null);

  const summary = useQuery({
    queryKey: ['sqm-scorecard-summary'],
    queryFn: fetchScorecardSummary, enabled: tab === 'S1',
  });
  const report = useQuery({
    queryKey: ['sqm-report', tab],
    queryFn: () => fetchSqmReport(tab as SqmReportCode),
    enabled: tab === 'S2' || tab === 'S3' || tab === 'S4',
  });
  const scars = useQuery({
    queryKey: ['sqm-scars'],
    queryFn: () => fetchScars(), enabled: tab === 'SCARS',
  });
  const config = useQuery({
    queryKey: ['sqm-scorecard-config'],
    queryFn: fetchScorecardConfig,
  });

  const fail = (e: unknown) => toast('error', errText(e));
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['sqm-scars'] });
    qc.invalidateQueries({ queryKey: ['sqm-scorecard-summary'] });
    qc.invalidateQueries({ queryKey: ['sqm-report'] });
    qc.invalidateQueries({ queryKey: ['sqm-scorecard-config'] });
  };
  const act = useMutation({
    mutationFn: async (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => { invalidate(); toast('success', 'Done'); },
    onError: fail,
  });
  const saveConfig = useMutation({
    mutationFn: () => createScorecardConfig(Object.fromEntries(
      Object.entries(configForm ?? {}).map(([k, v]) => [
        k, k === 'sop_ref' ? (v || undefined) : Number(v)]))),
    onSuccess: () => {
      invalidate(); setConfigForm(null);
      toast('success', 'Scorecard config version saved');
    },
    onError: fail,
  });
  const searchTrace = useMutation({
    mutationFn: (query: string) => fetchTraceability(query),
    onSuccess: (data, query) => {
      if (traceQuery.current === query) setTrace(data);
    },
    onError: (e, query) => {
      // A failed search clears the previous tree: stale recall
      // results for a different lot must never stay on screen.
      if (traceQuery.current === query) setTrace(null);
      fail(e);
    },
  });
  const runTrace = () => {
    const query = batchNo.trim();
    if (!query) return;
    traceQuery.current = query;
    setTrace(null);
    searchTrace.mutate(query);
  };
  const exportReport = async (code: SqmReportCode,
                              format: 'csv' | 'pdf') => {
    try {
      const { blob, filename } = await downloadSqmReport(code, format);
      downloadBlob(blob, filename ?? `sqm-${code.toLowerCase()}.${format}`);
    } catch (e) { fail(e); }
  };

  useDeepLinkHighlight(
    !!deepLinkScarId && tab === 'SCARS'
      && (scars.data?.data ?? []).some(
        (x) => x.id === deepLinkScarId || x.ncr_number === deepLinkScarId),
    [tab, scars.data?.data.length]);
  const active = config.data?.active;
  const reportRows = report.data?.rows ?? [];
  const maxPareto = Math.max(
    1, ...reportRows.map((r) => Number(r.ng_count ?? 0)));

  return (
    <div>
      <PageHead
        title="Supplier Reports"
        sub="Scorecard, trend, pareto, SCAR aging and lot genealogy — computed from decided IQC lots only. No Data means zero or below-minimum lots, never a fake score."
      />
      {config.isError && (
        <ErrorState error={config.error} onRetry={() => config.refetch()} />)}
      {config.isLoading && <SkeletonRows rows={2} />}
      {active && (
        <div className="card" style={{ marginBottom: 16 }}>
          <b>Scorecard config v{active.version_no}</b>
          {' · '}{active.is_demo
            ? <span className="pill pill-warn">DEMO defaults</span>
            : <span className="pill pill-ok">
                SOP {active.sop_ref}</span>}
          {active.disclaimer && (
            <span className="hint"
              style={{ display: 'block', marginTop: 6 }}>
              {active.disclaimer}
            </span>)}
          <span className="hint">
            Weights acceptance {active.acceptance_weight} / SCAR
            on-time {active.scar_timeliness_weight} / repeat{' '}
            {active.repeat_penalty_weight} · Tier A ≥ {active.tier_a_min}
            {' '}(min {active.min_lots} lots) · B ≥ {active.tier_b_min}
            {' '}· C ≥ {active.tier_c_min} · Critical &lt;{' '}
            {active.tier_c_min} or {active.critical_reject_count}+
            rejects · Effectiveness {active.effectiveness_clean_lots}
            {' '}clean lots
          </span>
          {canConfigScorecard(user) && !configForm && (
            <button type="button" className="btn"
              style={{ marginLeft: 12 }}
              onClick={() => setConfigForm({
                acceptance_weight: String(active.acceptance_weight),
                scar_timeliness_weight:
                  String(active.scar_timeliness_weight),
                repeat_penalty_weight:
                  String(active.repeat_penalty_weight),
                tier_a_min: String(active.tier_a_min),
                tier_b_min: String(active.tier_b_min),
                tier_c_min: String(active.tier_c_min),
                min_lots: String(active.min_lots),
                effectiveness_clean_lots:
                  String(active.effectiveness_clean_lots),
                sop_ref: active.sop_ref ?? '',
              })}>
              <Icon name="settings" size={14} /> New config version (QM)
            </button>
          )}
          {configForm && (
            <div style={{ marginTop: 12 }}>
              <div className="form-grid">
                {Object.keys(configForm).map((field) => (
                  <label key={field}>{field.replace(/_/g, ' ')}
                    <input value={configForm[field]}
                      onChange={(e) => setConfigForm({
                        ...configForm, [field]: e.target.value })} />
                  </label>
                ))}
              </div>
              <p className="hint">
                Weights must sum to 100. Leave SOP ref empty to keep
                DEMO defaults; an official config needs an SOP ref.
              </p>
              <button type="button" className="btn btn-primary"
                disabled={saveConfig.isPending}
                onClick={() => saveConfig.mutate()}>
                Save new version
              </button>
              <button type="button" className="btn"
                onClick={() => setConfigForm(null)}>Cancel</button>
            </div>
          )}
        </div>
      )}

      <div className="chip-row" role="tablist"
        aria-label="Supplier reports" style={{ marginBottom: 16 }}>
        {TABS.map(([key, label]) => (
          <button type="button" key={key} role="tab"
            aria-selected={tab === key}
            className={tab === key ? 'btn btn-primary' : 'btn'}
            onClick={() => setTab(key)}>{label}</button>
        ))}
        {(tab === 'S1' || tab === 'S2' || tab === 'S3'
          || tab === 'S4') && (
          <>
            <button type="button" className="btn"
              onClick={() => exportReport(tab, 'csv')}>
              <Icon name="download" size={14} /> CSV
            </button>
            <button type="button" className="btn"
              onClick={() => exportReport(tab, 'pdf')}>
              <Icon name="download" size={14} /> PDF
            </button>
          </>
        )}
      </div>

      {tab === 'S1' && (summary.isLoading
        ? <SkeletonRows rows={5} />
        : summary.isError
          ? <ErrorState error={summary.error}
              onRetry={() => summary.refetch()} />
          : (
            (summary.data?.data ?? []).length === 0 ? (
              <EmptyState icon="analytics" title="No scorecard data yet"
                hint="Decided IQC lots feed the S1 scorecard — suppliers stay Unrated (No Data) until then." />
            ) : <>
              <p className="hint">
                Tier distribution:{' '}
                {Object.entries(
                  summary.data?.tier_distribution ?? {})
                  .map(([t, n]) => `${tierLabel(t as never)} ${n}`)
                  .join(' · ')}
              </p>
              <div className="table-wrap"><table>
                <thead><tr>
                  <th>Supplier</th><th>Decided</th><th>Accept %</th>
                  <th>Reject %</th><th>PPM</th><th>SCAR on-time</th>
                  <th>Composite</th><th>Tier</th><th>Open SCAR</th>
                </tr></thead>
                <tbody>
                  {(summary.data?.data ?? []).map((c) => (
                    <tr key={c.supplier_id}>
                      <td><b>{c.supplier_code}</b> {c.supplier_name}</td>
                      <td>{c.decided_lots} ({c.accepted_lots}✓/
                        {c.rejected_lots}✗)</td>
                      <td>{fmtMetric(c.acceptance_rate)}</td>
                      <td>{fmtMetric(c.rejection_rate)}</td>
                      <td>{fmtMetric(c.defect_ppm, '')}</td>
                      <td>{fmtMetric(c.on_time_scar_pct)}</td>
                      <td>{c.score_label}</td>
                      <td><span className={tierPillClass(c.tier)}>
                        {tierLabel(c.tier)}</span></td>
                      <td>{c.open_scars}
                        {c.overdue_scars > 0
                          ? ` (${c.overdue_scars} overdue)` : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            </>
          ))}

      {(tab === 'S2' || tab === 'S3' || tab === 'S4') && (
        report.isLoading ? <SkeletonRows rows={5} />
          : report.isError
            ? <ErrorState error={report.error}
                onRetry={() => report.refetch()} />
            : reportRows.length === 0
              ? <EmptyState icon="analytics" title="No Data"
                  hint="No rows for this report yet — decided IQC lots and SCARs feed it automatically." />
              : (
                <div className="table-wrap"><table>
                  <thead><tr>
                    {(report.data?.columns ?? []).map((c) => (
                      <th key={c}>{c.replace(/_/g, ' ')}</th>))}
                    {tab === 'S3' && <th>Share</th>}
                  </tr></thead>
                  <tbody>
                    {reportRows.map((row, i) => (
                      <tr key={i}>
                        {(report.data?.columns ?? []).map((c) => (
                          <td key={c}>
                            {row[c] === null || row[c] === undefined
                              ? 'No Data' : String(row[c])}
                          </td>))}
                        {tab === 'S3' && (
                          <td>
                            <div style={{
                              height: 10, minWidth: 80,
                              background: 'var(--surface-muted)',
                            }}>
                              <div style={{
                                height: '100%',
                                width: `${Number(row.ng_count ?? 0)
                                  / maxPareto * 100}%`,
                                background: 'var(--ng)',
                              }} />
                            </div>
                          </td>)}
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              ))}

      {tab === 'SCARS' && (<>
        <TruncationBanner shown={scars.data?.data.length}
          total={scars.data?.total} label="SCARs"
          hint="SCARs beyond this cap are not shown." />
        {scars.isLoading
        ? <SkeletonRows rows={5} />
        : scars.isError
          ? <ErrorState error={scars.error}
              onRetry={() => scars.refetch()} />
          : (scars.data?.data ?? []).length === 0
            ? <EmptyState icon="clipboardList" title="No SCARs yet"
                hint="Issue a SCAR from a rejected IQC lot; QE logs the supplier reply here (internal-only)." />
            : (
              <div className="table-wrap"><table>
                <thead><tr>
                  <th>SCAR</th><th>Supplier / lot</th><th>Defect</th>
                  <th>Discipline</th><th>Response due</th>
                  <th>Effectiveness</th><th>Status</th><th />
                </tr></thead>
                <tbody>
                  {(scars.data?.data ?? []).map((s) => (
                    <tr key={s.id} data-deeplink-id={s.id}
                      className={s.id === deepLinkScarId
                        || s.ncr_number === deepLinkScarId
                        ? 'ai-deeplink-highlight' : undefined}>
                      <td><b>{s.ncr_number}</b>
                        {s.reopened_count > 0
                          ? ` (re-opened ×${s.reopened_count})` : ''}
                      </td>
                      <td>{s.supplier_code} · {s.internal_lot_code}</td>
                      <td>{s.defect_category ?? '—'}</td>
                      <td>{s.scar_discipline} · {s.severity}</td>
                      <td>
                        {s.supplier_response_received_at
                          ? `Replied ${fmtDate(
                              s.supplier_response_received_at)}`
                          : s.supplier_response_due_at
                            ? fmtDate(s.supplier_response_due_at)
                            : '—'}
                        {s.supplier_response_overdue && (
                          <span className="pill pill-ng">Overdue</span>)}
                      </td>
                      <td>{s.effectiveness_clean_lots_count}/
                        {s.effectiveness_clean_lots_required ?? 3}
                        {' '}clean lots · {s.effectiveness_status}</td>
                      <td>{s.status}</td>
                      <td>
                        <button type="button" className="btn"
                          onClick={async () => {
                            try {
                              const { blob, filename } =
                                await downloadScarPdf(s.id);
                              downloadBlob(blob,
                                filename ?? `${s.ncr_number}.pdf`);
                            } catch (e) { fail(e); }
                          }}>PDF</button>
                        {s.status === 'OPEN' && canManageScar(user)
                          && !s.supplier_response_summary && (
                          <>
                            <input
                              placeholder="Supplier reply summary"
                              value={responseDraft[s.id] ?? ''}
                              onChange={(e) => setResponseDraft({
                                ...responseDraft,
                                [s.id]: e.target.value })} />
                            <button type="button" className="btn"
                              disabled={
                                !(responseDraft[s.id] ?? '').trim()}
                              onClick={() => act.mutate(() =>
                                logScarResponse(
                                  s.id,
                                  responseDraft[s.id].trim()))}>
                              Log reply</button>
                          </>)}
                        {s.status === 'OPEN' && canManageScar(user)
                          && s.supplier_response_summary
                          && !s.effectiveness_started_at && (
                          <button type="button" className="btn"
                            onClick={() => act.mutate(() =>
                              startScarMonitoring(s.id))}>
                            Start monitoring</button>)}
                        {s.status === 'OPEN' && canViewNcr(user) && (
                          <Link className="btn"
                            to={`/ncr?id=${s.id}`}>
                            CAPA / 8D</Link>)}
                        {s.status === 'OPEN' && canCloseScar(user)
                          && s.effectiveness_status === 'PASS' && (
                          <button type="button"
                            className="btn"
                            onClick={() => act.mutate(() =>
                              closeScar(s.id, 'Effectiveness verified'))}>
                            Close (QM)</button>)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}</>)}

      {tab === 'TRACE' && (
        <div>
          <div className="chip-row" style={{ marginBottom: 16 }}>
            <input value={batchNo} placeholder=
              "Supplier batch no / internal lot / GRN number"
              style={{ minWidth: 320 }}
              onChange={(e) => {
                setBatchNo(e.target.value);
                // Editing the query invalidates the shown tree.
                traceQuery.current = '';
                setTrace(null);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') runTrace();
              }} />
            <button type="button" className="btn btn-primary"
              disabled={!batchNo.trim() || searchTrace.isPending}
              onClick={runTrace}>
              <Icon name="search" size={14} /> Trace / recall impact
            </button>
          </div>
          {trace && (
            <div className="trace">
              <p className="hint">
                {trace.matches} of {trace.total} lot(s)
                {trace.truncated
                  ? ` — truncated at ${trace.limit}, refine the search`
                  : ''}
                {' · '}{trace.impact.machines_affected}
                {' '}machine(s) · {trace.impact.fpa_inspections} FPA
                {' '}· {trace.impact.open_holds} open hold(s) ·{' '}
                {trace.impact.open_scars} open SCAR(s)
              </p>
              {trace.trees.map((t) => (
                <div key={t.batch.id} className="card"
                  style={{ marginBottom: 12 }}>
                  <b>{t.supplier.supplier_code} {t.supplier.legal_name}
                  </b>
                  {' → '}{t.grn?.grn_number ?? 'GRN —'}
                  {' → '}{t.batch.internal_lot_code}
                  {' ('}{t.batch.supplier_batch_no}{')'}
                  {' → IQC '}{t.iqc.map((i) => i.verdict).join(', ')
                    || 'pending'}
                  {' → '}{t.machines.map((m) => m.code).join(', ')
                    || 'no machine yet'}
                  {' → '}{t.fpa_inspections.length} FPA
                  <div className="hint" style={{ marginTop: 6 }}>
                    Qty received {t.impact.qty_received} {t.impact.unit}
                    {' · quarantined '}{t.impact.qty_quarantined}
                    {' · available '}{t.impact.qty_available}
                    {' · consumed '}{t.impact.qty_consumed}
                    {t.quarantine.map((h) => (
                      <div key={h.id}>Hold {h.hold_tag_no} · {h.status}
                        {' · '}{h.qty_remaining} {h.qty_unit} · {h.reason}
                      </div>))}
                    {t.scars.map((s) => (
                      <div key={s.id}>SCAR {s.ncr_number} · {s.status}
                        {' · '}{s.defect_category}</div>))}
                    {t.fpa_inspections.map((f) => (
                      <div key={f.id}>FPA {f.inspection_number ?? f.id}
                        {' · '}{f.status} · {f.machine_code ?? '—'}
                        {' · lot '}{f.batch_lot ?? '—'}</div>))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
