import { Suspense, lazy, useEffect, useState, type MouseEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { useAuth } from '../auth';
// Tab-only (644 lines): code-split so Alerts/Health/Handover users
// never download it. Default export, same props (none).
const FpaTriggersTab = lazy(() => import('./FpaTriggersTab'));
import { canManageAlerts, canManageHandover } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonCards, SkeletonRows,
  errText, fmtDate, fmtDay, timeAgo, titleCase, useToast, IconTile, areaIcon } from '../ui';
import {
  ALERT_STATUSES, OPEN_ALERT_STATUSES, HEALTH_DISCLAIMER, SEVERITIES, alertActions, alertStatusPill,
  formatScore, handoverStatusPill, healthCategoryLabel, healthCategoryPill,
  intelligenceApi, isInsufficient, remarksRequired, scoreBarWidth, scoreColor,
  canAckHandover, severityPill, summaryNumber, trendPoints,
  type AlertAction, type Handover, type HealthPeriod, type MachineHealth, type QualityAlert,
} from '../intelligence';
import { areaLabel, menuTop, splitAlertActions } from '../webUi';
import { chartPalette, useThemeName } from '../theme';

type Tab = 'alerts' | 'health' | 'handover' | 'change-fpa';

function Kpi({ icon, label, value, sub, tint, color, delay }: {
  icon: string; label: string; value: string; sub: React.ReactNode; tint: string; color: string; delay: number;
}) {
  return (
    <div className="kpi" style={{ ['--kpi-tint' as string]: tint, ['--kpi-color' as string]: color, animationDelay: `${delay}ms`, minWidth: 0 }}>
      <div className="kpi-icon"><Icon name={icon} size={21} /></div>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-sub">{sub}</div>
    </div>
  );
}

function Pill({ cls, children }: { cls: string; children: React.ReactNode }) {
  return <span className={`pill ${cls}`}><i className="pill-dot" />{children}</span>;
}

export default function QualityIntelligence() {
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>('alerts');
  const manageAlerts = canManageAlerts(user); // QE/QM; Admin view-only
  const manageHandover = canManageHandover(user); // QE/QM; Admin view-only

  return (
    <>
      <PageHead
        title="Quality Intelligence"
        sub="Repeat-defect monitoring, machine quality-health ranking and shift handover — calculated by the backend from inspection records."
      />
      <div className="banner banner-warn" role="note">
        <Icon name="alertTriangle" size={18} />
        <div>
          <b>Proposed configuration — not official standards</b>
          Alert thresholds, health bands/weights and shift timings are DEMO/proposed values for Quality to
          configure. {HEALTH_DISCLAIMER}
        </div>
      </div>
      <div className="tabs" role="tablist" aria-label="Quality intelligence sections" style={{ marginBottom: 20, borderRadius: 18 }}>
        {([['alerts', 'Repeat-Defect Monitoring', 'alertTriangle'],
           ['health', 'Machine Health Ranking', 'machine'],
           ['handover', 'Shift Handover', 'handover'],
           ['change-fpa', 'Change-Trigger FPA', 'change4m']] as const).map(([v, label, icon]) => (
          <button type="button" key={v} role="tab" aria-selected={tab === v}
            className={`tab ${tab === v ? 'active' : ''}`} onClick={() => setTab(v)}>
            <Icon name={icon} size={15} />{label}
          </button>
        ))}
      </div>
      {tab === 'alerts' && <AlertsTab canManage={manageAlerts} />}
      {tab === 'health' && <HealthTab />}
      {tab === 'handover' && <HandoverTab canManage={manageHandover} meId={user?.id} />}
      {tab === 'change-fpa' && (
        <Suspense fallback={<SkeletonRows rows={4} />}>
          <FpaTriggersTab />
        </Suspense>
      )}
    </>
  );
}

/* ================= Repeat-defect monitoring + open alerts ================= */

const ACTION_LABEL: Record<AlertAction, string> = {
  acknowledge: 'Acknowledge', escalate: 'Escalate', resolve: 'Resolve', close: 'Close',
};

function AlertsTab({ canManage }: { canManage: boolean }) {
  const theme = useThemeName();
  const palette = chartPalette(theme);
  const daylight = theme === 'daylight';
  const toast = useToast();
  const qc = useQueryClient();
  const [days, setDays] = useState(7);
  const [status, setStatus] = useState('OPEN_STATUSES');
  const [severity, setSeverity] = useState('');
  const [acting, setActing] = useState<{ alert: QualityAlert; action: AlertAction } | null>(null);
  const [remarks, setRemarks] = useState('');
  const [menu, setMenu] = useState<{ alert: QualityAlert; top: number; right: number } | null>(null);
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    const onDown = (e: globalThis.MouseEvent) => {
      if (!(e.target as HTMLElement).closest('.menu,.menu-wrap')) close();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
    };
  }, [menu]);
  function toggleMenu(e: MouseEvent<HTMLButtonElement>, a: QualityAlert) {
    if (menu?.alert.id === a.id) { setMenu(null); return; }
    const r = e.currentTarget.getBoundingClientRect();
    const items = splitAlertActions(alertActions(a.status)).overflow.length;
    setMenu({ alert: a, top: menuTop(r.top, r.bottom, 16 + items * 38, window.innerHeight), right: Math.max(8, window.innerWidth - r.right) });
  }

  const dash = useQuery({ queryKey: ['qi-dashboard', days], queryFn: () => intelligenceApi.dashboard(days) });
  const alerts = useQuery({
    queryKey: ['qi-alerts', status, severity],
    queryFn: () => intelligenceApi.alerts(
      status && status !== 'OPEN_STATUSES' ? status : undefined,
      severity || undefined),
  });
  const visibleAlerts = (alerts.data ?? []).filter((a) =>
    status !== 'OPEN_STATUSES'
    || (OPEN_ALERT_STATUSES as string[]).includes(a.status));
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['qi-dashboard'] });
    qc.invalidateQueries({ queryKey: ['qi-alerts'] });
  };
  const runDetection = useMutation({
    mutationFn: intelligenceApi.runDetection,
    onSuccess: (r) => {
      toast('success', `Detection run: ${r.alerts_created.length} new, ${r.alerts_updated.length} updated, ${r.auto_escalated} auto-escalated`);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const act = useMutation({
    mutationFn: () => intelligenceApi.alertAction(acting!.alert.id, acting!.action, remarks),
    onSuccess: () => {
      const done = { acknowledge: 'acknowledged', escalate: 'escalated', resolve: 'resolved', close: 'closed' }[acting!.action];
      toast('success', `Alert ${done}`);
      setActing(null); setRemarks(''); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  if (dash.isLoading) return <><SkeletonCards /><div className="card"><SkeletonRows rows={5} /></div></>;
  if (dash.isError) return <ErrorState error={dash.error} onRetry={() => dash.refetch()} />;
  const d = dash.data!;
  const sev = d.alerts_by_severity;
  const trend = d.historical_trends.map((t) => ({
    date: fmtDay(t.date), 'Inspections with NG': t.inspections_with_ng, 'Alerts raised': t.alerts_raised,
  }));
  const maxNg = Math.max(1, ...d.most_frequent_ng_checkpoints.map((c) => c.ng_count));

  return (
    <div className="stack">
      <div className="toolbar" style={{ marginBottom: 0 }}>
        <div className="chip-row" role="group" aria-label="Window">
          {[7, 14, 30].map((v) => (
            <button type="button" key={v} aria-pressed={days === v}
              className={`chip ${days === v ? 'active' : ''}`} onClick={() => setDays(v)}>Last {v} days</button>
          ))}
        </div>
        <span className="grow" />
        {canManage && (
          <button type="button" className="btn btn-primary" disabled={runDetection.isPending}
            onClick={() => runDetection.mutate()}>
            {runDetection.isPending ? <span className="spinner" /> : <Icon name="sync" size={15} />}
            Run detection now
          </button>
        )}
      </div>

      <div className="kpi-grid" style={{ marginBottom: 0 }}>
        <Kpi icon="alertTriangle" label="Active Alerts" value={String(d.active_alerts)} delay={0}
          tint={daylight ? '#FBF0DA' : '#2A2110'} color={daylight ? '#92400E' : '#FBBF24'}
          sub={<>{sev.CRITICAL ?? 0} critical · {sev.HIGH ?? 0} high · {sev.MEDIUM ?? 0} medium · {sev.LOW ?? 0} low</>} />
        <Kpi icon="alertTriangle" label="Escalated" value={String(d.escalated_alerts)} delay={70}
          tint={daylight ? '#FDE7E8' : '#2A1414'} color={daylight ? '#B4232A' : '#FF7A70'} sub={<>Past escalation deadline or manually escalated</>} />
        <Kpi icon="machine" label="Machines with Repeats" value={String(d.machine_wise_repeated_defects.length)} delay={140}
          tint={daylight ? '#F0F2EE' : 'rgba(255,255,255,.05)'} color={daylight ? '#4A4F4A' : '#A6ABA6'}
          sub={<>{d.machine_wise_repeated_defects.reduce((a, m) => a + m.repeat_ng_count, 0)} repeat NGs in open alerts</>} />
        <Kpi icon="template" label="Unresolved Patterns" value={String(d.unresolved_patterns.length)} delay={210}
          tint={daylight ? '#DFF3E7' : '#12261A'} color={daylight ? '#166534' : '#3ECF6E'} sub={<>Active defect patterns being tracked</>} />
      </div>

      {/* Alerts table is full-width: inside the 2fr grid column its
          900px table clipped the actions column at 1440px. */}
      <div className="card">
            <div className="card-head">
              <div><h2>Open Alerts &amp; Escalations</h2>
                <div className="sub">Repeat NG patterns from the backend detector — acknowledge or escalate, resolve with remarks, then close</div></div>
            </div>
            <div className="toolbar">
              <select className="input" style={{ width: 180, maxWidth: '100%' }} aria-label="Filter by status"
                value={status} onChange={(e) => { setStatus(e.target.value); setMenu(null); }}>
                <option value="OPEN_STATUSES">Open statuses</option>
                <option value="">All statuses</option>
                {ALERT_STATUSES.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
              </select>
              <select className="input" style={{ width: 170, maxWidth: '100%' }} aria-label="Filter by severity"
                value={severity} onChange={(e) => { setSeverity(e.target.value); setMenu(null); }}>
                <option value="">All severities</option>
                {SEVERITIES.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
              </select>
            </div>
            {alerts.isLoading ? <SkeletonRows rows={4} />
              : alerts.isError ? <ErrorState error={alerts.error} onRetry={() => alerts.refetch()} />
              : visibleAlerts.length === 0
                ? <EmptyState icon="check" title="No alerts match"
                    hint="No repeat-defect alerts for this filter. Detection also runs automatically on inspection submission." />
                : (
                  <div className="table-wrap" style={{ boxShadow: 'none' }}>
                    <table style={{ minWidth: 900 }}>
                      <thead><tr>
                        <th>Severity</th><th>Machine / Area</th><th>Checkpoint</th><th>Repeats</th>
                        <th>Status</th><th>Raised</th>{canManage && <th aria-label="Actions" />}
                      </tr></thead>
                      <tbody>
                        {visibleAlerts.map((a) => (
                          <tr key={a.id}>
                            <td><Pill cls={severityPill(a.severity)}>{titleCase(a.severity)}</Pill></td>
                            <td>
                              <div className="td-main mono">{a.machine_code ?? 'Area-wide'}</div>
                              <div className="td-sub">{areaLabel(a.area_name, a.area_code)} · {a.scope.toLowerCase()}-scope</div>
                            </td>
                            <td><span className="tag mono">{a.checkpoint_code ?? '—'}</span>
                              <div className="td-sub">{titleCase(a.trigger)}</div></td>
                            <td className="num"><b>{a.repeat_count}</b> NG / {a.window_hours}h
                              <div className="td-sub">threshold {a.threshold_count}</div></td>
                            <td><Pill cls={alertStatusPill(a.status)}>{titleCase(a.status)}</Pill>
                              {a.status === 'OPEN' && a.escalation_deadline && (
                                <div className="td-sub">auto-escalates {fmtDate(a.escalation_deadline)} if unacknowledged</div>)}
                              {a.status === 'ESCALATED' && a.escalated_at && (
                                <div className="td-sub">escalated {fmtDate(a.escalated_at)}</div>)}
                              {a.resolution_remarks && <div className="td-sub">“{a.resolution_remarks}”</div>}</td>
                            <td>{timeAgo(a.created_at)}<div className="td-sub">{fmtDate(a.created_at)}</div></td>
                            {canManage && (() => {
                              const { primary, overflow } = splitAlertActions(alertActions(a.status));
                              return (
                              <td><div className="row-actions">
                                {primary && (
                                  <button type="button"
                                    className={`btn btn-sm ${primary === 'resolve' ? 'btn-ok' : 'btn-primary'}`}
                                    onClick={() => { setActing({ alert: a, action: primary }); setRemarks(''); }}>
                                    {ACTION_LABEL[primary]}
                                  </button>
                                )}
                                {overflow.length > 0 && (
                                  <span className="menu-wrap">
                                    <button type="button" className="btn btn-sm" aria-haspopup="menu"
                                      aria-expanded={menu?.alert.id === a.id}
                                      aria-label={`More actions for alert on ${a.machine_code ?? 'area'}`}
                                      onClick={(e) => toggleMenu(e, a)}>⋯</button>
                                  </span>
                                )}
                              </div></td>
                              );
                            })()}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
      </div>

      <div className="grid-main">
        <div className="stack">
          <div className="card">
            <div className="card-head">
              <div><h2>Historical Trend</h2><div className="sub">Inspections with NG vs alerts raised, last {days} days</div></div>
            </div>
            {trend.every((t) => t['Inspections with NG'] === 0 && t['Alerts raised'] === 0)
              ? <EmptyState icon="analytics" title="No NG activity in this window" hint="Trend bars appear as inspections with NG verdicts are submitted." />
              : (
                <ResponsiveContainer width="100%" height={230}>
                  <BarChart data={trend} margin={{ top: 8, right: 12, left: -14, bottom: 0 }} barCategoryGap="30%">
                    <CartesianGrid strokeDasharray="3 6" stroke={palette.grid} vertical={false} />
                    <XAxis dataKey="date" tick={{ fontSize: 12, fill: palette.axis }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: palette.axis }} axisLine={false} tickLine={false} />
                    <Tooltip contentStyle={palette.tooltip} cursor={{ fill: palette.grid }} />
                    <Bar dataKey="Inspections with NG" fill={palette.ng} radius={[6, 6, 0, 0]} />
                    <Bar dataKey="Alerts raised" fill={palette.slate} radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head">
              <div><h2>Most Frequent NG Checkpoints</h2><div className="sub">Checkpoint codes as configured — last {days} days</div></div>
            </div>
            {d.most_frequent_ng_checkpoints.length === 0
              ? <EmptyState icon="checkCircle" title="Zero NG verdicts" hint="No checkpoint failed in this window." />
              : d.most_frequent_ng_checkpoints.map((c) => (
                <div key={c.checkpoint_code} className="mini-row">
                  <span className="tag mono">{c.checkpoint_code}</span>
                  <div className="bar-track" style={{ flex: 1 }} role="img" aria-label={`${c.ng_count} NG inspections`}>
                    <div className="bar-fill" style={{ width: `${(c.ng_count / maxNg) * 100}%`, background: palette.ng }} />
                  </div>
                  <b className="num">{c.ng_count}</b>
                </div>
              ))}
          </div>
          <div className="card">
            <div className="card-head">
              <div><h2>Machine-wise Repeated Defects</h2><div className="sub">Open alerts per machine</div></div>
            </div>
            {d.machine_wise_repeated_defects.length === 0
              ? <EmptyState icon="machine" title="No machine repeats" hint="No machine currently has an open repeat-defect alert." />
              : d.machine_wise_repeated_defects.map((m) => (
                <div key={m.machine_code} className="mini-row">
                  <span className="td-main mono">{m.machine_code}</span>
                  <span style={{ flex: 1 }} />
                  <Pill cls="pill-warn">{m.open_alerts} open</Pill>
                  <b className="num">{m.repeat_ng_count} NG</b>
                </div>
              ))}
          </div>
          <div className="card">
            <div className="card-head">
              <div><h2>Unresolved Patterns</h2><div className="sub">Active patterns, most recent first</div></div>
            </div>
            {d.unresolved_patterns.length === 0
              ? <EmptyState icon="check" title="No active patterns" hint="Patterns appear when the same checkpoint repeats NG on a machine or area." />
              : d.unresolved_patterns.slice(0, 10).map((p) => (
                <div key={p.id} className="mini-row">
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="td-main mono" style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>{p.machine_code ?? areaLabel(p.area_name, p.area_code)} · {p.checkpoint_code ?? '—'}</div>
                    <div className="td-sub">{p.scope} · last seen {p.last_seen_at ? timeAgo(p.last_seen_at) : '—'}</div>
                  </div>
                  <b className="num">{p.total_ng_count} NG</b>
                </div>
              ))}
          </div>
        </div>
      </div>

      {menu && (
        <div className="menu" role="menu" style={{ top: menu.top, right: menu.right }}
          aria-label="More alert actions">
          {splitAlertActions(alertActions(menu.alert.status)).overflow.map((action) => (
            <button type="button" key={action} role="menuitem"
              className={`menu-item ${action === 'escalate' ? 'danger' : ''}`}
              onClick={() => { setActing({ alert: menu.alert, action }); setRemarks(''); setMenu(null); }}>
              {ACTION_LABEL[action]}
            </button>
          ))}
        </div>
      )}
      {acting && (
        <Modal title={`${ACTION_LABEL[acting.action]} alert — ${acting.alert.machine_code ?? areaLabel(acting.alert.area_name, acting.alert.area_code)} · ${acting.alert.checkpoint_code ?? ''}`}
          onClose={() => setActing(null)}>
          <p className="muted" style={{ marginTop: 0 }}>
            {titleCase(acting.alert.severity)} severity · {acting.alert.repeat_count} repeat NG in {acting.alert.window_hours}h ·
            currently {titleCase(acting.alert.status)}.
            {remarksRequired(acting.action) ? ' Remarks are required.' : ' Remarks are optional.'}
          </p>
          <div className="field">
            <label htmlFor="alert-remarks">Remarks{remarksRequired(acting.action) ? ' *' : ''}</label>
            <textarea id="alert-remarks" className="input" value={remarks} autoFocus
              onChange={(e) => setRemarks(e.target.value)} maxLength={2000}
              placeholder={acting.action === 'resolve' ? 'What was done to fix the repeat defect?' : 'Add a note for the audit trail'} />
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setActing(null)}>Cancel</button>
            <button type="button" className="btn btn-primary"
              disabled={act.isPending || (remarksRequired(acting.action) && !remarks.trim())}
              onClick={() => act.mutate()}>
              {act.isPending ? <span className="spinner" /> : <Icon name="check" size={15} />}
              {ACTION_LABEL[acting.action]}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

/* ================= Machine health ranking + trend ================= */

function HealthTab() {
  const theme = useThemeName();
  const palette = chartPalette(theme);
  const [period, setPeriod] = useState<HealthPeriod>('WEEKLY');
  const [selected, setSelected] = useState<MachineHealth | null>(null);
  const health = useQuery({
    queryKey: ['qi-health', period], queryFn: () => intelligenceApi.machineHealth(period),
  });
  const areas = useQuery({
    queryKey: ['qi-health-areas', period], queryFn: () => intelligenceApi.areaComparison(period),
  });
  const history = useQuery({
    queryKey: ['qi-health-history', selected?.machine_id],
    queryFn: () => intelligenceApi.machineHealthHistory(selected!.machine_id),
    enabled: !!selected,
  });

  if (health.isLoading) return <><SkeletonCards cards={3} /><div className="card"><SkeletonRows rows={6} /></div></>;
  if (health.isError) return <ErrorState error={health.error} onRetry={() => health.refetch()} />;
  const ranking = health.data!.ranking;
  const scored = ranking.filter((r) => !isInsufficient(r));
  const points = trendPoints(history.data ?? []);

  return (
    <div className="stack">
      <div className="toolbar" style={{ marginBottom: 0 }}>
        <div className="chip-row" role="group" aria-label="Health period">
          {(['DAILY', 'WEEKLY', 'MONTHLY'] as HealthPeriod[]).map((p) => (
            <button type="button" key={p} aria-pressed={period === p}
              className={`chip ${period === p ? 'active' : ''}`} onClick={() => { setPeriod(p); setSelected(null); }}>
              {p.charAt(0) + p.slice(1).toLowerCase()}
            </button>
          ))}
        </div>
        <span className="grow" />
        <span className="muted" style={{ fontSize: 13 }}>
          {scored.length} scored · {ranking.length - scored.length} insufficient data
        </span>
      </div>

      <div className="card">
        <div className="card-head">
          <div><h2>Machine Health Ranking — {period.toLowerCase()}</h2>
            <div className="sub">Backend-calculated quality-health indicator — see the configuration note above.</div></div>
        </div>
        {ranking.length === 0
          ? <EmptyState icon="machine" title="No machines to rank" hint="Machines appear here once master data exists." />
          : (
            <div className="table-wrap" style={{ boxShadow: 'none' }}>
              <table style={{ minWidth: 900 }}>
                <thead><tr>
                  <th>#</th><th>Machine</th><th>Area</th><th style={{ minWidth: 190 }}>Score</th>
                  <th>Category</th><th>Inspections</th><th aria-label="Trend" />
                </tr></thead>
                <tbody>
                  {ranking.map((r, i) => (
                    <tr key={r.machine_id} className={selected?.machine_id === r.machine_id ? 'clickable notif-unread' : 'clickable'}
                      onClick={() => setSelected(r)}>
                      <td className="num muted">{i + 1}</td>
                      <td><div className="td-main mono">{r.machine_code ?? '—'}</div>
                        <div className="td-sub">{r.machine_name ?? ''}</div></td>
                      <td>{areaLabel(r.area_name, r.area_code)}</td>
                      <td>
                        {isInsufficient(r)
                          ? <span className="muted">Not scored — needs more inspections</span>
                          : (
                            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                              <div className="bar-track" style={{ flex: 1 }} role="img"
                                aria-label={`Health score ${formatScore(r.score)} of 100`}>
                                <div className="bar-fill"
                                  style={{ width: `${scoreBarWidth(r.score)}%`, background: scoreColor(r.score, theme === 'daylight') }} />
                              </div>
                              <b className="num">{formatScore(r.score)}</b>
                            </div>
                          )}
                      </td>
                      <td><Pill cls={healthCategoryPill(r.category)}>{healthCategoryLabel(r.category)}</Pill></td>
                      <td className="num">{r.inspection_count}</td>
                      <td><button type="button" className="btn btn-sm" onClick={(e) => { e.stopPropagation(); setSelected(r); }}>
                        <Icon name="analytics" size={14} /> Trend</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        <p className="muted" style={{ fontSize: 12.5, marginBottom: 0 }}>
          INSUFFICIENT_DATA machines are never shown as healthy — the backend withholds the score until the
          configured minimum inspection count is met. Bands/weights are proposed configuration, not official standards.
        </p>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-head">
            <div><h2>{selected ? `Score Trend — ${selected.machine_code ?? ''}` : 'Score Trend'}</h2>
              <div className="sub">{selected ? 'Recorded health scores over time (append-only history)' : 'Select a machine above to see its trend'}</div></div>
          </div>
          {!selected
            ? <EmptyState icon="analytics" title="No machine selected" hint="Click any ranking row to load its recorded score history." />
            : history.isLoading ? <SkeletonRows rows={3} />
            : history.isError ? <ErrorState error={history.error} onRetry={() => history.refetch()} />
            : points.length === 0
              ? <EmptyState icon="analytics" title="No scored history yet"
                  hint="History points are recorded when scores are computed; insufficient-data periods have no score to plot." />
              : (
                  <ResponsiveContainer width="100%" height={220}>
                    <LineChart data={points} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 6" stroke={palette.grid} vertical={false} />
                      <XAxis dataKey="label" tick={{ fontSize: 12, fill: palette.axis }} axisLine={false} tickLine={false} />
                      <YAxis domain={[0, 100]} tick={{ fontSize: 12, fill: palette.axis }} axisLine={false} tickLine={false} />
                      <Tooltip contentStyle={palette.tooltip} />
                      <Line type="monotone" dataKey="score" name="Health score" stroke={palette.primary}
                        strokeWidth={2.6} dot={{ r: 3.5, fill: palette.primary, stroke: theme === 'daylight' ? '#FFFFFF' : '#121412' }} />
                    </LineChart>
                  </ResponsiveContainer>
              )}
          {selected && !history.isLoading && !history.isError && selected.explanation.length > 0 && (
            <ul className="muted" style={{ fontSize: 13, margin: '10px 0 0', paddingLeft: 18 }}>
              {selected.explanation.map((x) => <li key={x}>{x}</li>)}
            </ul>
          )}
        </div>

        <div className="card">
          <div className="card-head">
            <div><h2>Area Comparison</h2><div className="sub">Average score of scored machines per area — {period.toLowerCase()}</div></div>
          </div>
          {areas.isLoading ? <SkeletonRows rows={3} />
            : areas.isError ? <ErrorState error={areas.error} onRetry={() => areas.refetch()} />
            : (areas.data?.areas ?? []).length === 0
              ? <EmptyState icon="area" title="No area data" hint="Area comparison appears once machines are scored." />
              : (areas.data!.areas).map((a) => (
                <div key={a.area_code} className="mini-row">
                  <IconTile name={areaIcon({ code: a.area_code, name: a.area_name })} size={36} iconSize={19} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="td-main">{a.area_name ?? a.area_code}</div>
                    <div className="td-sub">{a.machines} machines · {a.insufficient_data} insufficient data ·{' '}
                      {Object.entries(a.categories).map(([c, n]) => `${healthCategoryLabel(c)} ${n}`).join(' · ')}</div>
                  </div>
                  {a.average_score === null
                    ? <Pill cls="pill-muted">Insufficient data</Pill>
                    : <b className="num" style={{ color: scoreColor(a.average_score, theme === 'daylight'), fontSize: 17 }}>
                        {formatScore(a.average_score)}</b>}
                </div>
              ))}
        </div>
      </div>
    </div>
  );
}

/* ================= Shift handover management ================= */

function HandoverTab({ canManage, meId }: { canManage: boolean; meId?: string }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [shiftId, setShiftId] = useState('');
  const [detailId, setDetailId] = useState<string | null>(null);
  const [ack, setAck] = useState<{ handover: Handover; role: 'OUTGOING' | 'INCOMING' } | null>(null);
  const [remarks, setRemarks] = useState('');
  const [pdfBusy, setPdfBusy] = useState<string | null>(null);

  const shifts = useQuery({ queryKey: ['qi-shifts'], queryFn: intelligenceApi.shifts });
  const handovers = useQuery({ queryKey: ['qi-handovers'], queryFn: intelligenceApi.handovers });
  const detail = useQuery({
    queryKey: ['qi-handover', detailId],
    queryFn: () => intelligenceApi.handover(detailId!),
    enabled: !!detailId,
  });
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['qi-handovers'] });
    qc.invalidateQueries({ queryKey: ['qi-handover'] });
  };
  const generate = useMutation({
    mutationFn: () => intelligenceApi.generateHandover(shiftId),
    onSuccess: (h) => {
      toast('success', h.created ? 'Handover generated for the last completed shift' : 'Handover already exists for that shift — opened it');
      setDetailId(h.id); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const generateDue = useMutation({
    mutationFn: intelligenceApi.generateDueHandovers,
    onSuccess: (r) => {
      const created = r.generated.filter((g) => g.created).length;
      toast('success', `Due handovers checked: ${created} generated, ${r.generated.length - created} already present`);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const acknowledge = useMutation({
    mutationFn: () => intelligenceApi.acknowledgeHandover(ack!.handover.id, ack!.role, remarks),
    onSuccess: () => {
      toast('success', `${ack!.role === 'OUTGOING' ? 'Outgoing' : 'Incoming'} acknowledgement recorded`);
      setAck(null); setRemarks(''); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const downloadPdf = async (id: string) => {
    setPdfBusy(id);
    try { await intelligenceApi.downloadHandoverPdf(id); }
    catch (e) { toast('error', errText(e)); }
    finally { setPdfBusy(null); }
  };

  const ackRoles = (h: Handover) => new Set(h.acknowledgements.map((a) => a.ack_role));

  return (
    <div className="stack">
      <div className="card">
        <div className="card-head">
          <div><h2>Generate Handover</h2>
            <div className="sub">Backend-calculated summary for the most recently completed shift instance. Duplicate-proof — regenerating opens the existing record.</div></div>
        </div>
        {shifts.isLoading ? <SkeletonRows rows={2} />
          : shifts.isError ? <ErrorState error={shifts.error} onRetry={() => shifts.refetch()} />
          : (shifts.data ?? []).length === 0
            ? <EmptyState icon="clock" title="No shifts configured" hint="Shift timings must be configured by Quality before handovers can be generated." />
            : (
              <>
                <div className="toolbar" style={{ marginBottom: 0 }}>
                  <select className="input grow" aria-label="Select shift" value={shiftId}
                    onChange={(e) => setShiftId(e.target.value)}>
                    <option value="">Select a shift…</option>
                    {(shifts.data ?? []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.area_name ?? s.area_code ?? 'Area'} — {s.name} ({s.start_time}–{s.end_time} {s.timezone})
                        {s.is_demo ? ' · DEMO timing' : ''}
                      </option>
                    ))}
                  </select>
                  {canManage && (
                    <>
                      <button type="button" className="btn btn-primary"
                        disabled={!shiftId || generate.isPending} onClick={() => generate.mutate()}>
                        {generate.isPending ? <span className="spinner" /> : <Icon name="plus" size={15} />}
                        Generate handover
                      </button>
                      <button type="button" className="btn" disabled={generateDue.isPending}
                        onClick={() => generateDue.mutate()}>
                        {generateDue.isPending ? <span className="spinner" /> : <Icon name="sync" size={15} />}
                        Generate all due
                      </button>
                    </>
                  )}
                </div>
                {(shifts.data ?? []).some((s) => s.is_demo) && (
                  <p className="muted" style={{ fontSize: 12.5, marginBottom: 0 }}>
                    Shifts marked <b>DEMO timing</b> use proposed demo timings — the plant must confirm real
                    shift timings per area before relying on these handovers.
                  </p>
                )}
              </>
            )}
      </div>

      <div className="card">
        <div className="card-head">
          <div><h2>Shift Handovers</h2><div className="sub">Outgoing review, then incoming acknowledgement — both sides recorded with remarks</div></div>
        </div>
        {handovers.isLoading ? <SkeletonRows rows={4} />
          : handovers.isError ? <ErrorState error={handovers.error} onRetry={() => handovers.refetch()} />
          : (handovers.data ?? []).length === 0
            ? <EmptyState icon="clock" title="No handovers yet" hint="Generate one for a completed shift above, or use “Generate all due”." />
            : (
              <div className="table-wrap" style={{ boxShadow: 'none' }}>
                <table style={{ minWidth: 900 }}>
                  <thead><tr>
                    <th>Shift</th><th>Period</th><th>Summary</th><th>Status</th><th>Acknowledged</th>
                    <th aria-label="Actions" />
                  </tr></thead>
                  <tbody>
                    {(handovers.data ?? []).map((h) => {
                      const roles = ackRoles(h);
                      return (
                        <tr key={h.id} className="clickable" onClick={() => setDetailId(h.id)}>
                          <td><div className="td-main">{h.shift_name ?? '—'}
                              {h.shift_is_demo && <> <Pill cls="pill-warn">DEMO</Pill></>}</div>
                            <div className="td-sub">{h.area_name ?? h.area_code ?? '—'} · {h.generation.toLowerCase()}</div></td>
                          <td>{fmtDate(h.period_start)}<div className="td-sub">to {fmtDate(h.period_end)}</div></td>
                          <td className="num">{summaryNumber(h.summary, 'total_inspections')} inspections ·{' '}
                            {summaryNumber(h.summary, 'rejected')} rejected
                            <div className="td-sub">{summaryNumber(h.summary, 'open_escalations')} open escalations ·{' '}
                              {summaryNumber(h.summary, 'pending_quality_reviews')} pending reviews</div></td>
                          <td><Pill cls={handoverStatusPill(h.status)}>{titleCase(h.status)}</Pill></td>
                          <td>
                            <Pill cls={roles.has('OUTGOING') ? 'pill-ok' : 'pill-muted'}>Outgoing</Pill>{' '}
                            <Pill cls={roles.has('INCOMING') ? 'pill-ok' : 'pill-muted'}>Incoming</Pill>
                          </td>
                          <td><div className="row-actions" onClick={(e) => e.stopPropagation()}>
                            {canManage && !roles.has('OUTGOING') && (
                              <button type="button" className="btn btn-sm"
                                onClick={() => { setAck({ handover: h, role: 'OUTGOING' }); setRemarks(''); }}>
                                Outgoing ack</button>)}
                            {canManage && roles.has('OUTGOING') && !roles.has('INCOMING') && (
                              <button type="button" className="btn btn-sm btn-ok"
                                disabled={!canAckHandover(h, 'INCOMING', meId)}
                                title={canAckHandover(h, 'INCOMING', meId) ? undefined
                                  : 'You recorded the outgoing acknowledgement — a different user must acknowledge incoming'}
                                onClick={() => { setAck({ handover: h, role: 'INCOMING' }); setRemarks(''); }}>
                                Incoming ack</button>)}
                            <button type="button" className="btn btn-sm" disabled={pdfBusy === h.id}
                              onClick={() => downloadPdf(h.id)}>
                              {pdfBusy === h.id ? <span className="spinner" /> : <Icon name="download" size={14} />} PDF
                            </button>
                          </div></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
      </div>

      {detailId && (
        <Modal wide title="Shift Handover Detail" onClose={() => setDetailId(null)}>
          {detail.isLoading ? <SkeletonRows rows={5} />
            : detail.isError ? <ErrorState error={detail.error} onRetry={() => detail.refetch()} />
            : detail.data && <HandoverDetail h={detail.data} onPdf={() => downloadPdf(detail.data!.id)} pdfBusy={pdfBusy === detail.data.id} />}
        </Modal>
      )}

      {ack && (
        <Modal title={`${ack.role === 'OUTGOING' ? 'Outgoing' : 'Incoming'} acknowledgement`}
          onClose={() => setAck(null)}>
          <p className="muted" style={{ marginTop: 0 }}>
            {ack.handover.shift_name ?? 'Shift'} · {ack.handover.area_name ?? ''} ·{' '}
            {fmtDate(ack.handover.period_start)} to {fmtDate(ack.handover.period_end)}.
            {ack.role === 'INCOMING' && ' The incoming acknowledgement must come from a different user than the outgoing one.'}
          </p>
          <div className="field">
            <label htmlFor="ack-remarks">Remarks (optional)</label>
            <textarea id="ack-remarks" className="input" value={remarks} autoFocus maxLength={2000}
              onChange={(e) => setRemarks(e.target.value)}
              placeholder="Anything the next shift must watch" />
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setAck(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={acknowledge.isPending}
              onClick={() => acknowledge.mutate()}>
              {acknowledge.isPending ? <span className="spinner" /> : <Icon name="check" size={15} />}
              Acknowledge as {ack.role.toLowerCase()}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function HandoverDetail({ h, onPdf, pdfBusy }: { h: Handover; onPdf: () => void; pdfBusy: boolean }) {
  const s = h.summary;
  const ngSummary = Array.isArray(s.ng_checkpoint_summary)
    ? (s.ng_checkpoint_summary as { checkpoint_code: string; ng_count: number }[]) : [];
  const attention = Array.isArray(s.machines_requiring_attention)
    ? (s.machines_requiring_attention as { machine_code: string | null; score: number | null; category: string }[]) : [];
  return (
    <div className="stack" style={{ gap: 16 }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <b>{h.shift_name ?? 'Shift'}</b>
        {h.shift_is_demo && <Pill cls="pill-warn">DEMO timing</Pill>}
        <Pill cls={handoverStatusPill(h.status)}>{titleCase(h.status)}</Pill>
        <span className="muted">{h.area_name ?? h.area_code ?? ''} · {fmtDate(h.period_start)} <Icon name="arrowRight" size={12} /> {fmtDate(h.period_end)}</span>
        <span style={{ flex: 1 }} />
        <button type="button" className="btn btn-sm" disabled={pdfBusy} onClick={onPdf}>
          {pdfBusy ? <span className="spinner" /> : <Icon name="download" size={14} />} Download PDF
        </button>
      </div>
      <div className="meta-grid">
        {([['Total inspections', 'total_inspections'], ['Approved', 'approved'], ['Rejected', 'rejected'],
           ['Pending', 'pending'], ['Under review', 'under_review'],
           ['Repeat-defect alerts open', 'repeat_defect_alerts_open'],
           ['Open escalations', 'open_escalations'], ['Pending quality reviews', 'pending_quality_reviews'],
          ] as const).map(([label, key]) => (
          <div key={key}><div className="k">{label}</div><div className="v num">{summaryNumber(s, key)}</div></div>
        ))}
      </div>
      {ngSummary.length > 0 && (
        <div>
          <div className="k muted" style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.08em', textTransform: 'uppercase' }}>
            NG checkpoints this shift</div>
          <div style={{ marginTop: 6 }}>
            {ngSummary.map((r) => (
              <span key={r.checkpoint_code} className="tag mono">{r.checkpoint_code} × {r.ng_count}</span>
            ))}
          </div>
        </div>
      )}
      {attention.length > 0 && (
        <div>
          <div className="k muted" style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.08em', textTransform: 'uppercase' }}>
            Machines requiring attention</div>
          {attention.map((m, i) => (
            <div key={`${m.machine_code}-${i}`} className="mini-row">
              <span className="td-main mono">{m.machine_code ?? '—'}</span>
              <span style={{ flex: 1 }} />
              <Pill cls={healthCategoryPill(m.category)}>{healthCategoryLabel(m.category)}</Pill>
              <b className="num">{formatScore(m.score)}</b>
            </div>
          ))}
        </div>
      )}
      <div>
        <div className="k muted" style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.08em', textTransform: 'uppercase' }}>
          Open items ({(h.items ?? []).length})</div>
        {(h.items ?? []).length === 0
          ? <p className="muted" style={{ fontSize: 13.5 }}>No open items carried into this handover.</p>
          : (h.items ?? []).map((item) => (
            <div key={item.id} className="mini-row">
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="td-main">{item.title}</div>
                <div className="td-sub">{titleCase(item.item_type)}</div>
              </div>
              <Pill cls={item.status === 'OPEN' ? 'pill-warn' : 'pill-ok'}>{titleCase(item.status)}</Pill>
            </div>
          ))}
      </div>
      <div>
        <div className="k muted" style={{ fontSize: 11, fontWeight: 700, letterSpacing: '.08em', textTransform: 'uppercase' }}>
          Acknowledgements</div>
        {h.acknowledgements.length === 0
          ? <p className="muted" style={{ fontSize: 13.5 }}>Not acknowledged yet — outgoing review first, then incoming.</p>
          : h.acknowledgements.map((a) => (
            <div key={a.id} className="mini-row">
              <Pill cls="pill-info">{titleCase(a.ack_role)}</Pill>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="td-main">{a.user_name ?? '—'}</div>
                {a.remarks && <div className="td-sub">“{a.remarks}”</div>}
              </div>
              <span className="muted" style={{ fontSize: 12.5 }}>{fmtDate(a.acknowledged_at)}</span>
            </div>
          ))}
      </div>
    </div>
  );
}
