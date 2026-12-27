import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { api } from '../api';
import { can } from '../permissions';
import { useAuth } from '../auth';
import {
  EmptyState, ErrorState, Icon, PageHead, SkeletonCards, SkeletonRows, StatusPill,
  ageLabel, fmtDate, fmtDay, inspectionRefLabel, pct,
} from '../ui';
import { fillTrendDays, istWindowStartISO } from '../dates';
import { inspectionsPath } from '../listFilters';
import type { AgingRow, DashboardSummary, ParetoRow } from '../types';
import './dashboard.css';

const C = { ok: '#079455', ng: '#E5484D', warn: '#DC8A03', primary: '#0B5CE6', teal: '#00A88F', slate: '#8496AD' };
/** Indian digit grouping for counts (1,00,000), matching the IST dates. */
const num = (v: number) => v.toLocaleString('en-IN');
const tooltipStyle = { borderRadius: 12, border: '1px solid #D9E2EE', boxShadow: '0 14px 30px -14px rgba(10,27,51,.22)', fontSize: 13, color: '#0A1B33' };

/** Tiny spline sparkline. Callers pass a series built only from the real
 *  d.trend rows and omit it entirely when there are fewer than 2 points —
 *  never zero-filled or invented data. */
function Sparkline({ points, color }: { points: number[]; color: string }) {
  const w = 96, h = 34, pad = 3;
  const max = Math.max(...points, 1);
  const xy = points.map((v, i) => [
    pad + (i / (points.length - 1)) * (w - pad * 2),
    h - pad - (v / max) * (h - pad * 2),
  ] as const);
  // Catmull-Rom -> cubic Bezier for a smooth spline through every point.
  const line = xy.map(([x, y], i) => {
    if (i === 0) return `M${x.toFixed(1)},${y.toFixed(1)}`;
    const [px, py] = xy[i - 1];
    const [nx, ny] = xy[Math.min(i + 1, xy.length - 1)];
    const [qx, qy] = xy[Math.max(i - 2, 0)];
    return `C${(px + (x - qx) / 6).toFixed(1)},${(py + (y - qy) / 6).toFixed(1)} ${(x - (nx - px) / 6).toFixed(1)},${(y - (ny - py) / 6).toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  const [lx, ly] = xy[xy.length - 1];
  return (
    <svg className="dash-spark" viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
      <path d={`${line} L${lx.toFixed(1)},${h} L${xy[0][0].toFixed(1)},${h} Z`} fill={color} opacity={0.12} stroke="none" />
      <path d={line} fill="none" stroke={color} strokeWidth={2} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
      <circle cx={lx} cy={ly} r={2.6} fill={color} />
    </svg>
  );
}

function Kpi({ icon, label, value, sub, tint, color, delay, spark, onClick }: {
  icon: string; label: string; value: string; sub: React.ReactNode; tint: string; color: string; delay: number;
  spark?: number[]; onClick: () => void;
}) {
  return (
    <button type="button" className="kpi dash-kpi" onClick={onClick} aria-label={`${label}: ${value}. View filtered inspections`}
      style={{ ['--kpi-tint' as string]: tint, ['--kpi-color' as string]: color, animationDelay: `${delay}ms` }}>
      <div className="kpi-top">
        <div className="kpi-icon"><Icon name={icon} size={21} /></div>
        {spark && spark.length >= 2 && <Sparkline points={spark} color={color} />}
      </div>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value" style={value.length > 7 ? { fontSize: 24, overflowWrap: 'anywhere' } : undefined}>{value}</div>
      <div className="kpi-sub">{sub}</div>
      <span className="kpi-link-hint">View inspections <Icon name="chevR" size={13} /></span>
    </button>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [range, setRange] = useState<'30' | '7' | 'all'>('30');

  const params = useMemo(() => {
    // Explicit epoch start: with no date_from the backend defaults the
    // trend window to the last 30 days, so "All time" KPIs sat over a
    // 30-day chart. An epoch window filters nothing out of the totals
    // while making the trend cover the same span as the KPIs.
    if (range === 'all') return '?date_from=1970-01-01T00%3A00%3A00.000Z';
    // Window = last N Asia/Kolkata calendar days including today, so the
    // trend axis and the KPI totals cover exactly the labelled range.
    return `?date_from=${encodeURIComponent(istWindowStartISO(Number(range)))}`;
  }, [range]);

  const summary = useQuery({ queryKey: ['dashboard', range], queryFn: () => api<DashboardSummary>(`/dashboard/summary${params}`), placeholderData: keepPreviousData });
  const pareto = useQuery({ queryKey: ['pareto', range], queryFn: () => api<ParetoRow[]>(`/dashboard/ng-pareto${params}`), placeholderData: keepPreviousData });
  const aging = useQuery({ queryKey: ['aging'], queryFn: () => api<AgingRow[]>('/dashboard/aging') });

  if (summary.isLoading) return <><PageHead title="Quality Dashboard" sub="Loading live quality data…" /><SkeletonCards /><div className="card dash-card"><SkeletonRows rows={5} /></div></>;
  if (summary.isError) return <ErrorState error={summary.error} onRetry={() => summary.refetch()} />;
  const d = summary.data!;
  const s = d.by_status;
  const pending = (s.UNDER_REVIEW ?? 0) + (s.PENDING ?? 0) + (s.SUBMITTED ?? 0);
  const decided = (s.APPROVED ?? 0) + (s.REJECTED ?? 0);
  // Sparklines come only from the real trend rows the API returned; with
  // fewer than 2 points they are omitted rather than padded/invented.
  const spark = d.trend.length >= 2 ? {
    total: d.trend.map((t) => t.total),
    approved: d.trend.map((t) => t.by_status.APPROVED ?? 0),
    rejected: d.trend.map((t) => t.by_status.REJECTED ?? 0),
    pending: d.trend.map((t) => (t.by_status.UNDER_REVIEW ?? 0) + (t.by_status.PENDING ?? 0) + (t.by_status.SUBMITTED ?? 0)),
  } : null;
  // Zero-fill days with no inspections so the axis spans the full window
  // through today instead of ending at the last day that has data.
  const trend = fillTrendDays(d.trend, range === 'all' ? null : Number(range)).map((t) => ({
    date: fmtDay(t.date), Approved: t.by_status.APPROVED ?? 0, Rejected: t.by_status.REJECTED ?? 0,
    'Under Review': t.by_status.UNDER_REVIEW ?? 0, Total: t.total,
  }));
  const donut = [
    { name: 'Approved', value: s.APPROVED ?? 0, color: C.ok },
    { name: 'Rejected', value: s.REJECTED ?? 0, color: C.ng },
    { name: 'Under Review', value: s.UNDER_REVIEW ?? 0, color: C.warn },
    { name: 'Other', value: (s.DRAFT ?? 0) + (s.PENDING ?? 0) + (s.SUBMITTED ?? 0) + (s.CLOSED ?? 0), color: C.slate },
  ].filter((x) => x.value > 0);
  const areaBars = d.by_area.map((a) => ({
    name: a.name.replace(' – Online Inspection', '').replace(' Inspection', ''),
    Approved: a.by_status.APPROVED ?? 0, Rejected: a.by_status.REJECTED ?? 0, 'Under Review': a.by_status.UNDER_REVIEW ?? 0,
  }));
  const paretoData = (pareto.data ?? []).map((p) => ({ code: p.checkpoint_code, NG: p.ng_count, Cumulative: Math.round(p.cumulative_share * 100) }));
  const okTotal = d.ok_vs_ng.OK + d.ok_vs_ng.NG;
  // Zero-filled trend always has rows in a ranged window, so emptiness is
  // "every day is zero", not length 0 — otherwise the empty state never shows.
  const trendHasData = trend.some((t) => t.Total > 0);
  const areaHasData = d.by_area.some((a) => a.total > 0);
  const kpiCreatedFrom = range === 'all' ? undefined : istWindowStartISO(Number(range));

  return (
    <>
      <PageHead
        title={`Quality Dashboard`}
        sub={`Welcome, ${user?.full_name?.split(' ')[0] ?? 'there'} — live First Piece Approval performance across all areas.`}
        actions={
          <div className="dash-segmented" role="group" aria-label="Date range">
            {([['7', '7 days', 'Last 7 days'], ['30', '30 days', 'Last 30 days'], ['all', 'All', 'All time']] as const).map(([v, l, aria]) => (
              <button type="button" key={v} aria-label={aria} aria-pressed={range === v} className={range === v ? 'active' : ''} onClick={() => setRange(v)}>{l}</button>
            ))}
          </div>
        }
      />

      <div className="kpi-grid dash-kpi-grid" aria-busy={summary.isPlaceholderData} style={summary.isPlaceholderData ? { opacity: 0.55, transition: 'opacity .2s' } : undefined}>
        <Kpi icon="clipboard" label="Total Inspections" value={num(d.total)} delay={0} spark={spark?.total}
          tint="#E4EEFD" color="#0B5CE6" onClick={() => navigate(inspectionsPath(undefined, kpiCreatedFrom))}
          sub={<>{range === 'all' ? 'All time' : `Last ${range} days`} · {d.by_area.length} production areas</>} />
        <Kpi icon="check" label="Approved" value={num(s.APPROVED ?? 0)} delay={70} spark={spark?.approved}
          tint="#E4F4EC" color="#079455" onClick={() => navigate(inspectionsPath('APPROVED', kpiCreatedFrom))}
          sub={decided > 0
            ? <><b className="dash-rate">{pct((s.APPROVED ?? 0) / decided)} rate</b> of {num(decided)} decided</>
            : <>No decided inspections yet</>} />
        <Kpi icon="x" label="Rejected" value={num(s.REJECTED ?? 0)} delay={140} spark={spark?.rejected}
          tint="#FCEBEC" color="#E5484D" onClick={() => navigate(inspectionsPath('REJECTED', kpiCreatedFrom))}
          sub={<>{num(d.ok_vs_ng.NG)} NG checkpoint verdicts recorded</>} />
        <Kpi icon="clock" label="Pending / In Review" value={num(pending)} delay={210} spark={spark?.pending}
          tint="#FBF0DA" color="#DC8A03" onClick={() => navigate(inspectionsPath('UNDER_REVIEW,PENDING,SUBMITTED', kpiCreatedFrom))}
          sub={<>{num(s.PENDING ?? 0)} pending · {num(s.UNDER_REVIEW ?? 0)} under review · {num(s.SUBMITTED ?? 0)} submitted</>} />
      </div>

      <div className="grid-main dash-bento">
        <div className="stack">
          <div className="card dash-card">
            <div className="card-head" style={{ flexWrap: 'wrap' }}>
              <div><h2>Inspection Trends</h2><div className="sub">Daily volume by outcome ({range === 'all' ? 'all time' : `last ${range} days`})</div></div>
              <div className="right dash-legend">
                <span className="pill pill-ok"><i className="pill-dot" />Approved</span><span className="pill pill-ng"><i className="pill-dot" />Rejected</span><span className="pill pill-warn"><i className="pill-dot" />Under Review</span>
              </div>
            </div>
            {!trendHasData
              ? <EmptyState icon="chart" title="No inspections yet" hint="Trends appear as soon as inspectors submit First Piece Approvals from the mobile app." />
              : (
                <ResponsiveContainer width="100%" height={290}>
                  <AreaChart data={trend} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                    <defs>
                      <linearGradient id="gOk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.ok} stopOpacity={0.35} /><stop offset="1" stopColor={C.ok} stopOpacity={0.02} /></linearGradient>
                      <linearGradient id="gNg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.ng} stopOpacity={0.3} /><stop offset="1" stopColor={C.ng} stopOpacity={0.02} /></linearGradient>
                      <linearGradient id="gWarn" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.warn} stopOpacity={0.28} /><stop offset="1" stopColor={C.warn} stopOpacity={0.02} /></linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="2 6" stroke="#DCE6F2" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(0, 5)} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} minTickGap={28} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Area type="monotone" dataKey="Approved" stroke={C.ok} strokeWidth={2.6} fill="url(#gOk)" dot={false} activeDot={{ r: 4 }} />
                    <Area type="monotone" dataKey="Rejected" stroke={C.ng} strokeWidth={2.6} fill="url(#gNg)" dot={false} activeDot={{ r: 4 }} />
                    <Area type="monotone" dataKey="Under Review" stroke={C.warn} strokeWidth={2.2} fill="url(#gWarn)" dot={false} activeDot={{ r: 4 }} />
                  </AreaChart>
                </ResponsiveContainer>
              )}
          </div>

          <div className="card dash-card">
            <div className="card-head">
              <div><h2>Area Performance</h2><div className="sub">Moulding vs Assembly vs Firewall outcomes</div></div>
              <div className="right dash-legend">
                <span className="pill pill-ok"><i className="pill-dot" />Approved</span><span className="pill pill-warn"><i className="pill-dot" />Under Review</span><span className="pill pill-ng"><i className="pill-dot" />Rejected</span>
              </div>
            </div>
            {!areaHasData
              ? <EmptyState icon="factory" title="No area activity yet" hint="Area outcomes appear once inspections are submitted in Moulding, Assembly or Firewall." />
              : (<>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={areaBars} margin={{ top: 8, right: 12, left: -14, bottom: 0 }} barCategoryGap="32%">
                <CartesianGrid strokeDasharray="2 6" stroke="#DCE6F2" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 12.5, fill: '#54677F' }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} />
                <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'rgba(11,92,230,.055)' }} />
                <Bar dataKey="Approved" stackId="a" fill={C.ok} radius={[0, 0, 0, 0]} />
                <Bar dataKey="Under Review" stackId="a" fill={C.warn} />
                <Bar dataKey="Rejected" stackId="a" fill={C.ng} radius={[7, 7, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
            <div className="meta-grid" style={{ marginTop: 8 }}>
              {d.by_area.map((a) => (
                <div key={a.area_id} style={{ minWidth: 0 }}><div className="k" style={{ overflowWrap: 'anywhere' }}>{a.name}</div><div className="v num">{num(a.total)} inspections</div></div>
              ))}
            </div>
            </>)}
          </div>

          <div className="card dash-card">
            <div className="card-head">
              <div><h2>NG Pareto — Top Failing Checkpoints</h2><div className="sub">Where defects concentrate; cumulative share line</div></div>
            </div>
            {pareto.isLoading ? <SkeletonRows rows={3} /> : pareto.isError
              ? <ErrorState error={pareto.error} onRetry={() => pareto.refetch()} />
              : paretoData.length === 0
                ? <EmptyState icon="award" title="Zero NG verdicts" hint="No checkpoint has failed yet. When NGs occur, the Pareto shows exactly where to act first." />
                : (
                  <ResponsiveContainer width="100%" height={250}>
                    <ComposedChart data={paretoData} margin={{ top: 8, right: 8, left: -14, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="2 6" stroke="#DCE6F2" vertical={false} />
                      <XAxis dataKey="code" tick={{ fontSize: 12, fill: '#54677F' }} axisLine={false} tickLine={false} minTickGap={4} />
                      <YAxis yAxisId="l" allowDecimals={false} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} />
                      <YAxis yAxisId="r" orientation="right" domain={[0, 100]} unit="%" tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} />
                      <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'rgba(11,92,230,.055)' }} />
                      <Bar yAxisId="l" dataKey="NG" radius={[7, 7, 0, 0]}>
                        {paretoData.map((_, i) => <Cell key={i} fill={i === 0 ? C.ng : 'rgba(229,72,77,.5)'} />)}
                      </Bar>
                      <Line yAxisId="r" type="monotone" dataKey="Cumulative" stroke={C.primary} strokeWidth={2.6} dot={{ r: 3.5, fill: C.primary }} />
                    </ComposedChart>
                  </ResponsiveContainer>
                )}
          </div>
        </div>

        <div className="stack">
          <div className="card dash-card">
            <div className="card-head"><div><h2>Outcome Mix</h2><div className="sub">Approval at a glance</div></div></div>
            {donut.length === 0
              ? <EmptyState icon="chart" title="No data yet" hint="Submit the first inspection to light up this chart." />
              : (
                <>
                  <div style={{ position: 'relative' }}>
                    <ResponsiveContainer width="100%" height={215}>
                      <PieChart>
                        <Pie data={donut} dataKey="value" nameKey="name" innerRadius={68} outerRadius={92} paddingAngle={3} cornerRadius={7} stroke="none" isAnimationActive={false}>
                          {donut.map((x) => <Cell key={x.name} fill={x.color} />)}
                        </Pie>
                        <Tooltip contentStyle={tooltipStyle} />
                      </PieChart>
                    </ResponsiveContainer>
                    <div className="dash-donut-center">
                      {d.approval_rate === null || d.approval_rate === undefined ? (<>
                        <div className="dash-donut-value">{num(d.total)}</div>
                        <div className="dash-donut-label">TOTAL</div>
                        <div className="small muted">inspections</div>
                      </>) : (<>
                        <div className="dash-donut-value">{pct(d.approval_rate)}</div>
                        <div className="dash-donut-label">APPROVED</div>
                        <div className="small muted">of decided</div>
                      </>)}
                    </div>
                  </div>
                  {donut.map((x) => (
                    <div className="mini-row" key={x.name}>
                      <span style={{ width: 11, height: 11, borderRadius: 4, background: x.color, flex: '0 0 auto' }} />
                      <span style={{ fontWeight: 600, minWidth: 0, overflowWrap: 'anywhere' }}>{x.name}</span>
                      <span className="num" style={{ marginLeft: 'auto', fontWeight: 750, flexShrink: 0 }}>{num(x.value)}</span>
                      <span className="muted small num dash-breakdown-pct">{d.total ? `${((x.value / d.total) * 100).toFixed(1)}%` : ''}</span>
                    </div>
                  ))}
                </>
              )}
            <div style={{ marginTop: 16 }}>
              <div className="mini-row" style={{ borderBottom: 'none', paddingBottom: 4 }}>
                <span className="small muted" style={{ fontWeight: 700 }}>Checkpoint Verdicts</span>
                <span className="small num" style={{ marginLeft: 'auto' }}><b style={{ color: C.ok }}>{num(d.ok_vs_ng.OK)} OK{okTotal > 0 ? ` (${pct(d.ok_vs_ng.OK / okTotal)})` : ''}</b> · <b style={{ color: C.ng }}>{num(d.ok_vs_ng.NG)} NG{okTotal > 0 ? ` (${pct(d.ok_vs_ng.NG / okTotal)})` : ''}</b></span>
              </div>
              <div className="dash-okng" role="img" aria-label={okTotal > 0 ? `${num(d.ok_vs_ng.OK)} OK and ${num(d.ok_vs_ng.NG)} NG checkpoint verdicts` : 'No checkpoint verdicts yet'}>
                {okTotal > 0 && <>
                  <div style={{ width: `${(d.ok_vs_ng.OK / okTotal) * 100}%`, background: C.ok }} />
                  <div style={{ flex: 1, background: C.ng }} />
                </>}
              </div>
            </div>
          </div>

          <div className="card dash-card">
            <div className="card-head">
              <div><h2>Review Aging</h2><div className="sub">Oldest open decisions first</div></div>
              {can(user, 'inspections:review') && <Link className="right small" to="/reviews" style={{ fontWeight: 700 }}>Open queue →</Link>}
            </div>
            {aging.isLoading ? <SkeletonRows rows={3} /> : aging.isError
              ? <ErrorState error={aging.error} onRetry={() => aging.refetch()} />
              : (aging.data ?? []).length === 0
                ? <EmptyState icon="check" title="Queue clear" hint="Nothing is waiting on a quality decision right now." />
                : (aging.data ?? []).slice(0, 6).map((a) => (
                  <button type="button" className="feed-item feed-btn" key={a.id} onClick={() => navigate(`/inspections/${a.id}`)}
                    aria-label={`Open inspection ${inspectionRefLabel(a)}`}>
                    <span className={`feed-dot ${a.status === 'REJECTED' ? 'ng' : 'warn'}`}><Icon name="clock" size={17} /></span>
                    <span style={{ minWidth: 0, textAlign: 'left' }}>
                      <span style={{ fontWeight: 650, display: 'block', overflowWrap: 'anywhere' }} className="mono">{inspectionRefLabel(a)}</span>
                      <span className="small muted">{a.machine_code ?? '—'} · waiting {ageLabel(a.age_hours === null ? null : Math.max(0, a.age_hours))}</span>
                    </span>
                    <span style={{ marginLeft: 'auto', flexShrink: 0 }}><StatusPill status={a.status} /></span>
                  </button>
                ))}
          </div>

          <div className="card dash-card">
            <div className="card-head">
              <div><h2>Recent Activity</h2><div className="sub">Latest inspections</div></div>
              <Link className="right small section-link" to="/inspections" style={{ fontWeight: 700 }}>View all →</Link>
            </div>
            {d.recent.length === 0
              ? <EmptyState icon="clipboard" title="No activity yet" hint="New FPA submissions will appear here in real time." />
              : d.recent.slice(0, 7).map((r) => (
                <button type="button" className="feed-item feed-btn" key={r.id} onClick={() => navigate(`/inspections/${r.id}`)}
                  aria-label={`Open inspection ${inspectionRefLabel(r)}`}>
                  <span className={`feed-dot ${r.status === 'APPROVED' ? 'ok' : r.status === 'REJECTED' ? 'ng' : r.status === 'UNDER_REVIEW' ? 'warn' : 'info'}`}>
                    <Icon name={r.status === 'APPROVED' ? 'check' : r.status === 'REJECTED' ? 'x' : 'eye'} size={17} />
                  </span>
                  <span style={{ minWidth: 0, textAlign: 'left' }}>
                    <span style={{ fontWeight: 650, display: 'block', overflowWrap: 'anywhere' }} className="mono">{inspectionRefLabel(r)}</span>
                    <span className="small muted">{r.machine_code ?? '—'} · {r.inspector ?? '—'} · {fmtDate(r.created_at)}</span>
                  </span>
                  <span style={{ marginLeft: 'auto', flexShrink: 0 }}><StatusPill status={r.status} /></span>
                </button>
              ))}
          </div>

          <div className="card dash-card">
            <div className="card-head"><div><h2>Top Machines</h2><div className="sub">By inspection volume</div></div></div>
            {d.by_machine.length === 0
              ? <p className="muted small" style={{ margin: 0 }}>No machine activity yet.</p>
              : d.by_machine.slice(0, 6).map((m) => (
                <div className="mini-row" key={m.machine_code}>
                  <span className="feed-dot info" style={{ width: 32, height: 32 }}><Icon name="factory" size={15} /></span>
                  <span style={{ fontWeight: 650, minWidth: 0, overflowWrap: 'anywhere' }} className="mono">{m.machine_code}</span>
                  <span className="small muted" style={{ minWidth: 0 }}>{num(m.by_status.APPROVED ?? 0)} approved · {num(m.by_status.REJECTED ?? 0)} rejected</span>
                  <b className="num" style={{ marginLeft: 'auto', flexShrink: 0 }}>{num(m.total)}</b>
                </div>
              ))}
            {d.by_inspector.length > 0 && (
              <>
                <div className="card-head" style={{ marginTop: 18 }}><div><h2>Inspectors</h2><div className="sub">Volume &amp; outcomes</div></div></div>
                {d.by_inspector.slice(0, 5).map((i) => (
                  <div className="mini-row" key={i.inspector}>
                    <span className="avatar" style={{ width: 32, height: 32, fontSize: 11 }}>{i.inspector.split(/\s+/).map((w) => w[0]).slice(0, 2).join('')}</span>
                    <span style={{ fontWeight: 650, minWidth: 0, overflowWrap: 'anywhere' }}>{i.inspector}</span>
                    <span className="small muted" style={{ minWidth: 0 }}>{num(i.by_status.APPROVED ?? 0)} approved · {num(i.by_status.REJECTED ?? 0)} rejected</span>
                    <b className="num" style={{ marginLeft: 'auto', flexShrink: 0 }}>{num(i.total)}</b>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
