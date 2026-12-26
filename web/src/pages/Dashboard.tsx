import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { api } from '../api';
import { useAuth } from '../auth';
import {
  EmptyState, ErrorState, Icon, PageHead, SkeletonCards, SkeletonRows, StatusPill,
  ageLabel, fmtDay, pct, timeAgo,
} from '../ui';
import type { AgingRow, DashboardSummary, ParetoRow } from '../types';

const C = { ok: '#10B981', ng: '#F43F5E', warn: '#F59E0B', indigo: '#6366F1', cyan: '#06B6D4', slate: '#94A3B8', violet: '#8B5CF6' };
const tooltipStyle = { borderRadius: 12, border: '1px solid rgba(100,116,139,.2)', boxShadow: '0 16px 36px -14px rgba(15,23,42,.3)', fontSize: 13 };

function Kpi({ icon, label, value, sub, grad, glow, delay }: { icon: string; label: string; value: string; sub: React.ReactNode; grad: string; glow: string; delay: number }) {
  return (
    <div className="kpi" style={{ ['--kpi-grad' as string]: grad, ['--kpi-glow' as string]: glow, animationDelay: `${delay}ms` }}>
      <div className="kpi-icon"><Icon name={icon} size={21} /></div>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-sub">{sub}</div>
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [range, setRange] = useState<'30' | '7' | 'all'>('30');

  const params = useMemo(() => {
    if (range === 'all') return '';
    const from = new Date(Date.now() - Number(range) * 86400_000).toISOString();
    return `?date_from=${encodeURIComponent(from)}`;
  }, [range]);

  const summary = useQuery({ queryKey: ['dashboard', range], queryFn: () => api<DashboardSummary>(`/dashboard/summary${params}`) });
  const pareto = useQuery({ queryKey: ['pareto'], queryFn: () => api<ParetoRow[]>('/dashboard/ng-pareto') });
  const aging = useQuery({ queryKey: ['aging'], queryFn: () => api<AgingRow[]>('/dashboard/aging') });

  if (summary.isLoading) return <><PageHead title="Quality Dashboard" sub="Loading live quality data…" /><SkeletonCards /><div className="card"><SkeletonRows rows={5} /></div></>;
  if (summary.isError) return <ErrorState error={summary.error} onRetry={() => summary.refetch()} />;
  const d = summary.data!;
  const s = d.by_status;
  const pending = (s.UNDER_REVIEW ?? 0) + (s.PENDING ?? 0) + (s.SUBMITTED ?? 0);
  const trend = d.trend.map((t) => ({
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

  return (
    <>
      <PageHead
        title={`Quality Dashboard`}
        sub={`Welcome, ${user?.full_name.split(' ')[0]} — live First Piece Approval performance across all areas.`}
        actions={
          <div className="chip-row" role="group" aria-label="Date range">
            {([['7', 'Last 7 days'], ['30', 'Last 30 days'], ['all', 'All time']] as const).map(([v, l]) => (
              <button key={v} className={`chip ${range === v ? 'active' : ''}`} onClick={() => setRange(v)}>{l}</button>
            ))}
          </div>
        }
      />

      <div className="kpi-grid">
        <Kpi icon="clipboard" label="Total Inspections" value={String(d.total)} delay={0}
          grad="linear-gradient(135deg,#4F46E5,#7C3AED)" glow="rgba(99,102,241,.13)"
          sub={<>{d.by_area.reduce((a, x) => a + x.total, 0)} across {d.by_area.length} production areas</>} />
        <Kpi icon="check" label="Approved" value={String(s.APPROVED ?? 0)} delay={70}
          grad="linear-gradient(135deg,#059669,#10B981)" glow="rgba(16,185,129,.14)"
          sub={<>Approval rate <b>{pct(d.approval_rate)}</b> of decided</>} />
        <Kpi icon="x" label="Rejected" value={String(s.REJECTED ?? 0)} delay={140}
          grad="linear-gradient(135deg,#E11D48,#F43F5E)" glow="rgba(244,63,94,.13)"
          sub={<>{d.ok_vs_ng.NG} NG checkpoint verdicts recorded</>} />
        <Kpi icon="clock" label="Pending / In Review" value={String(pending)} delay={210}
          grad="linear-gradient(135deg,#D97706,#F59E0B)" glow="rgba(245,158,11,.15)"
          sub={<>{s.UNDER_REVIEW ?? 0} under review · {s.DRAFT ?? 0} drafts open</>} />
      </div>

      <div className="grid-main">
        <div className="stack">
          <div className="card">
            <div className="card-head">
              <div><h2>Inspection Trends</h2><div className="sub">Daily volume by outcome (last 30 days)</div></div>
              <div className="right chip-row">
                <span className="pill pill-ok">● Approved</span><span className="pill pill-ng">● Rejected</span><span className="pill pill-warn">● Under Review</span>
              </div>
            </div>
            {trend.length === 0
              ? <EmptyState icon="chart" title="No inspections yet" hint="Trends appear as soon as inspectors submit First Piece Approvals from the mobile app." />
              : (
                <ResponsiveContainer width="100%" height={290}>
                  <AreaChart data={trend} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                    <defs>
                      <linearGradient id="gOk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.ok} stopOpacity={0.35} /><stop offset="1" stopColor={C.ok} stopOpacity={0.02} /></linearGradient>
                      <linearGradient id="gNg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.ng} stopOpacity={0.3} /><stop offset="1" stopColor={C.ng} stopOpacity={0.02} /></linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 6" stroke="rgba(100,116,139,.15)" vertical={false} />
                    <XAxis dataKey="date" tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Area type="monotone" dataKey="Approved" stroke={C.ok} strokeWidth={2.6} fill="url(#gOk)" />
                    <Area type="monotone" dataKey="Rejected" stroke={C.ng} strokeWidth={2.6} fill="url(#gNg)" />
                    <Area type="monotone" dataKey="Under Review" stroke={C.warn} strokeWidth={2.2} fill="rgba(245,158,11,.08)" />
                  </AreaChart>
                </ResponsiveContainer>
              )}
          </div>

          <div className="card">
            <div className="card-head">
              <div><h2>Area Performance</h2><div className="sub">Moulding vs Assembly vs Firewall outcomes</div></div>
            </div>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={areaBars} margin={{ top: 8, right: 12, left: -14, bottom: 0 }} barCategoryGap="32%">
                <CartesianGrid strokeDasharray="3 6" stroke="rgba(100,116,139,.15)" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 12.5, fill: '#64748B' }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'rgba(99,102,241,.06)' }} />
                <Bar dataKey="Approved" stackId="a" fill={C.ok} radius={[0, 0, 0, 0]} />
                <Bar dataKey="Under Review" stackId="a" fill={C.warn} />
                <Bar dataKey="Rejected" stackId="a" fill={C.ng} radius={[7, 7, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
            <div className="meta-grid" style={{ marginTop: 8 }}>
              {d.by_area.map((a) => (
                <div key={a.area_id}><div className="k">{a.name}</div><div className="v num">{a.total} inspections</div></div>
              ))}
            </div>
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
                      <CartesianGrid strokeDasharray="3 6" stroke="rgba(100,116,139,.15)" vertical={false} />
                      <XAxis dataKey="code" tick={{ fontSize: 12, fill: '#64748B' }} axisLine={false} tickLine={false} />
                      <YAxis yAxisId="l" allowDecimals={false} tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                      <YAxis yAxisId="r" orientation="right" domain={[0, 100]} unit="%" tick={{ fontSize: 12, fill: '#94A3B8' }} axisLine={false} tickLine={false} />
                      <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'rgba(99,102,241,.06)' }} />
                      <Bar yAxisId="l" dataKey="NG" radius={[7, 7, 0, 0]}>
                        {paretoData.map((_, i) => <Cell key={i} fill={i === 0 ? C.ng : 'rgba(244,63,94,.55)'} />)}
                      </Bar>
                      <Line yAxisId="r" type="monotone" dataKey="Cumulative" stroke={C.indigo} strokeWidth={2.6} dot={{ r: 3.5, fill: C.indigo }} />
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
                      <div style={{ fontSize: 30, fontWeight: 800, letterSpacing: '-.03em' }}>{pct(d.approval_rate)}</div>
                      <div className="small muted" style={{ fontWeight: 650 }}>APPROVED</div>
                    </div>
                  </div>
                  {donut.map((x) => (
                    <div className="mini-row" key={x.name}>
                      <span style={{ width: 11, height: 11, borderRadius: 4, background: x.color, flex: '0 0 auto' }} />
                      <span style={{ fontWeight: 600 }}>{x.name}</span>
                      <span className="num" style={{ marginLeft: 'auto', fontWeight: 750 }}>{x.value}</span>
                      <span className="muted small num">{d.total ? `${Math.round((x.value / d.total) * 100)}%` : ''}</span>
                    </div>
                  ))}
                </>
              )}
            <div style={{ marginTop: 16 }}>
              <div className="mini-row" style={{ borderBottom: 'none', paddingBottom: 4 }}>
                <span className="small muted" style={{ fontWeight: 700 }}>CHECKPOINT VERDICTS</span>
                <span className="small num" style={{ marginLeft: 'auto' }}><b style={{ color: C.ok }}>{d.ok_vs_ng.OK} OK</b> · <b style={{ color: C.ng }}>{d.ok_vs_ng.NG} NG</b></span>
              </div>
              <div className="bar-track" style={{ display: 'flex' }}>
                {okTotal > 0 && <>
                  <div style={{ width: `${(d.ok_vs_ng.OK / okTotal) * 100}%`, background: 'linear-gradient(90deg,#059669,#10B981)', transition: 'width .7s' }} />
                  <div style={{ flex: 1, background: 'linear-gradient(90deg,#F43F5E,#E11D48)' }} />
                </>}
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <div><h2>Review Aging</h2><div className="sub">Oldest open decisions first</div></div>
              <Link className="right small" to="/reviews" style={{ fontWeight: 700 }}>Open queue →</Link>
            </div>
            {aging.isLoading ? <SkeletonRows rows={3} /> : aging.isError
              ? <ErrorState error={aging.error} onRetry={() => aging.refetch()} />
              : (aging.data ?? []).length === 0
                ? <EmptyState icon="check" title="Queue clear" hint="Nothing is waiting on a quality decision right now." />
                : (aging.data ?? []).slice(0, 6).map((a) => (
                  <div className="feed-item" key={a.id} onClick={() => navigate(`/inspections/${a.id}`)} style={{ cursor: 'pointer' }}>
                    <span className={`feed-dot ${a.status === 'REJECTED' ? 'ng' : 'warn'}`}><Icon name="clock" size={17} /></span>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 650 }} className="mono">{a.inspection_number ?? a.id.slice(0, 8)}</div>
                      <div className="small muted">{a.machine_code ?? '—'} · waiting {ageLabel(a.age_hours)}</div>
                    </div>
                    <span style={{ marginLeft: 'auto' }}><StatusPill status={a.status} /></span>
                  </div>
                ))}
          </div>

          <div className="card">
            <div className="card-head">
              <div><h2>Recent Activity</h2><div className="sub">Latest inspections</div></div>
              <Link className="right small" to="/inspections" style={{ fontWeight: 700 }}>View all →</Link>
            </div>
            {d.recent.length === 0
              ? <EmptyState icon="clipboard" title="No activity yet" hint="New FPA submissions will appear here in real time." />
              : d.recent.slice(0, 7).map((r) => (
                <div className="feed-item" key={r.id} onClick={() => navigate(`/inspections/${r.id}`)} style={{ cursor: 'pointer' }}>
                  <span className={`feed-dot ${r.status === 'APPROVED' ? 'ok' : r.status === 'REJECTED' ? 'ng' : r.status === 'UNDER_REVIEW' ? 'warn' : 'info'}`}>
                    <Icon name={r.status === 'APPROVED' ? 'check' : r.status === 'REJECTED' ? 'x' : 'eye'} size={17} />
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 650 }} className="mono">{r.inspection_number ?? '—'}</div>
                    <div className="small muted">{r.machine_code ?? '—'} · {r.inspector ?? '—'} · {timeAgo(r.created_at)}</div>
                  </div>
                  <span style={{ marginLeft: 'auto' }}><StatusPill status={r.status} /></span>
                </div>
              ))}
          </div>

          <div className="card">
            <div className="card-head"><div><h2>Top Machines</h2><div className="sub">By inspection volume</div></div></div>
            {d.by_machine.length === 0
              ? <p className="muted small" style={{ margin: 0 }}>No machine activity yet.</p>
              : d.by_machine.slice(0, 6).map((m) => (
                <div className="mini-row" key={m.machine_code}>
                  <span className="feed-dot info" style={{ width: 32, height: 32 }}><Icon name="factory" size={15} /></span>
                  <span style={{ fontWeight: 650 }} className="mono">{m.machine_code}</span>
                  <span className="small muted">{m.by_status.APPROVED ?? 0} approved · {m.by_status.REJECTED ?? 0} rejected</span>
                  <b className="num" style={{ marginLeft: 'auto' }}>{m.total}</b>
                </div>
              ))}
            {d.by_inspector.length > 0 && (
              <>
                <div className="card-head" style={{ marginTop: 18 }}><div><h2>Inspectors</h2><div className="sub">Volume &amp; outcomes</div></div></div>
                {d.by_inspector.slice(0, 5).map((i) => (
                  <div className="mini-row" key={i.inspector}>
                    <span className="avatar" style={{ width: 32, height: 32, fontSize: 11 }}>{i.inspector.split(/\s+/).map((w) => w[0]).slice(0, 2).join('')}</span>
                    <span style={{ fontWeight: 650 }}>{i.inspector}</span>
                    <span className="small muted">{i.by_status.APPROVED ?? 0}✓ · {i.by_status.REJECTED ?? 0}✗</span>
                    <b className="num" style={{ marginLeft: 'auto' }}>{i.total}</b>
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
