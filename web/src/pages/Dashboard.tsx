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

const C = { ok: '#079455', ng: '#E5484D', warn: '#DC8A03', primary: '#0B5CE6', teal: '#00A88F', slate: '#8496AD' };
/** Indian digit grouping for counts (1,00,000), matching the IST dates. */
const num = (v: number) => v.toLocaleString('en-IN');
const tooltipStyle = { borderRadius: 12, border: '1px solid #D9E2EE', boxShadow: '0 14px 30px -14px rgba(10,27,51,.22)', fontSize: 13, color: '#0A1B33' };

function Kpi({ icon, label, value, sub, tint, color, delay, onClick }: {
  icon: string; label: string; value: string; sub: React.ReactNode; tint: string; color: string; delay: number;
  onClick: () => void;
}) {
  return (
    <button type="button" className="kpi" onClick={onClick} aria-label={`${label}: ${value}. View filtered inspections`}
      style={{ ['--kpi-tint' as string]: tint, ['--kpi-color' as string]: color, animationDelay: `${delay}ms` }}>
      <div className="kpi-icon"><Icon name={icon} size={21} /></div>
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

  if (summary.isLoading) return <><PageHead title="Quality Dashboard" sub="Loading live quality data…" /><SkeletonCards /><div className="card"><SkeletonRows rows={5} /></div></>;
  if (summary.isError) return <ErrorState error={summary.error} onRetry={() => summary.refetch()} />;
  const d = summary.data!;
  const s = d.by_status;
  const pending = (s.UNDER_REVIEW ?? 0) + (s.PENDING ?? 0) + (s.SUBMITTED ?? 0);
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
          <div className="chip-row" role="group" aria-label="Date range">
            {([['7', 'Last 7 days'], ['30', 'Last 30 days'], ['all', 'All time']] as const).map(([v, l]) => (
              <button type="button" key={v} aria-pressed={range === v} className={`chip ${range === v ? 'active' : ''}`} onClick={() => setRange(v)}>{l}</button>
            ))}
          </div>
        }
      />

      <div className="kpi-grid" aria-busy={summary.isPlaceholderData} style={summary.isPlaceholderData ? { opacity: 0.55, transition: 'opacity .2s' } : undefined}>
        <Kpi icon="clipboard" label="Total Inspections" value={num(d.total)} delay={0}
          tint="#E4EEFD" color="#0B5CE6" onClick={() => navigate(inspectionsPath(undefined, kpiCreatedFrom))}
          sub={<>{num(d.by_area.reduce((a, x) => a + x.total, 0))} across {d.by_area.length} production areas</>} />
        <Kpi icon="check" label="Approved" value={num(s.APPROVED ?? 0)} delay={70}
          tint="#E4F4EC" color="#079455" onClick={() => navigate(inspectionsPath('APPROVED', kpiCreatedFrom))}
          sub={<>Approval rate <b>{pct(d.approval_rate)}</b> of decided</>} />
        <Kpi icon="x" label="Rejected" value={num(s.REJECTED ?? 0)} delay={140}
          tint="#FCEBEC" color="#E5484D" onClick={() => navigate(inspectionsPath('REJECTED', kpiCreatedFrom))}
          sub={<>{num(d.ok_vs_ng.NG)} NG checkpoint verdicts recorded</>} />
        <Kpi icon="clock" label="Pending / In Review" value={num(pending)} delay={210}
          tint="#FBF0DA" color="#DC8A03" onClick={() => navigate(inspectionsPath('UNDER_REVIEW,PENDING,SUBMITTED', kpiCreatedFrom))}
          sub={<>{num(s.UNDER_REVIEW ?? 0)} under review · {num(s.DRAFT ?? 0)} drafts open</>} />
      </div>

      <div className="grid-main">
        <div className="stack">
          <div className="card">
            <div className="card-head" style={{ flexWrap: 'wrap' }}>
              <div><h2>Inspection Trends</h2><div className="sub">Daily volume by outcome ({range === 'all' ? 'all time' : `last ${range} days`})</div></div>
              <div className="right chip-row">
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
                    </defs>
                    <CartesianGrid strokeDasharray="3 6" stroke="#E1EAF4" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(0, 5)} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} minTickGap={28} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#8496AD' }} axisLine={false} tickLine={false} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Area type="monotone" dataKey="Approved" stroke={C.ok} strokeWidth={2.6} fill="url(#gOk)" />
                    <Area type="monotone" dataKey="Rejected" stroke={C.ng} strokeWidth={2.6} fill="url(#gNg)" />
                    <Area type="monotone" dataKey="Under Review" stroke={C.warn} strokeWidth={2.2} fill="rgba(220,138,3,.09)" />
                  </AreaChart>
                </ResponsiveContainer>
              )}
          </div>

          <div className="card">
            <div className="card-head">
              <div><h2>Area Performance</h2><div className="sub">Moulding vs Assembly vs Firewall outcomes</div></div>
            </div>
            {!areaHasData
              ? <EmptyState icon="factory" title="No area activity yet" hint="Area outcomes appear once inspections are submitted in Moulding, Assembly or Firewall." />
              : (<>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={areaBars} margin={{ top: 8, right: 12, left: -14, bottom: 0 }} barCategoryGap="32%">
                <CartesianGrid strokeDasharray="3 6" stroke="#E1EAF4" vertical={false} />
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

          <div className="card">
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
                      <CartesianGrid strokeDasharray="3 6" stroke="#E1EAF4" vertical={false} />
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
          <div className="card">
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
                    <div style={{ position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
                      {d.approval_rate === null || d.approval_rate === undefined ? (<>
                        <div style={{ fontSize: 30, fontWeight: 800, letterSpacing: '-.03em' }}>{num(d.total)}</div>
                        <div className="small muted" style={{ fontWeight: 650 }}>TOTAL</div>
                        <div className="small muted">inspections</div>
                      </>) : (<>
                        <div style={{ fontSize: 30, fontWeight: 800, letterSpacing: '-.03em' }}>{pct(d.approval_rate)}</div>
                        <div className="small muted" style={{ fontWeight: 650 }}>APPROVED</div>
                        <div className="small muted">of decided</div>
                      </>)}
                    </div>
                  </div>
                  {donut.map((x) => (
                    <div className="mini-row" key={x.name}>
                      <span style={{ width: 11, height: 11, borderRadius: 4, background: x.color, flex: '0 0 auto' }} />
                      <span style={{ fontWeight: 600, minWidth: 0, overflowWrap: 'anywhere' }}>{x.name}</span>
                      <span className="num" style={{ marginLeft: 'auto', fontWeight: 750, flexShrink: 0 }}>{num(x.value)}</span>
                      <span className="muted small num">{d.total ? `${Math.round((x.value / d.total) * 100)}%` : ''}</span>
                    </div>
                  ))}
                </>
              )}
            <div style={{ marginTop: 16 }}>
              <div className="mini-row" style={{ borderBottom: 'none', paddingBottom: 4 }}>
                <span className="small muted" style={{ fontWeight: 700 }}>CHECKPOINT VERDICTS</span>
                <span className="small num" style={{ marginLeft: 'auto' }}><b style={{ color: C.ok }}>{num(d.ok_vs_ng.OK)} OK</b> · <b style={{ color: C.ng }}>{num(d.ok_vs_ng.NG)} NG</b></span>
              </div>
              <div className="bar-track" style={{ display: 'flex' }}>
                {okTotal > 0 && <>
                  <div style={{ width: `${(d.ok_vs_ng.OK / okTotal) * 100}%`, background: C.ok, transition: 'width .7s' }} />
                  <div style={{ flex: 1, background: C.ng }} />
                </>}
              </div>
            </div>
          </div>

          <div className="card">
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

          <div className="card">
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

          <div className="card">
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
