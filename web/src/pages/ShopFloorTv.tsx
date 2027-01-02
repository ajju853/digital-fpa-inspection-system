import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { fmtDateTimeIST, fmtTimeIST } from '../dates';
import {
  connectionState, effectiveView, isStale,
  nextPollDelayMs, nextRotationView,
  machineTone, parseRefreshSeconds, parseRotateSeconds, statusLabel,
  visibleAreas, type FirstPass, type ShopFloorPayload, type TvArea,
} from '../shopFloor';
import { Icon, Logo, areaIcon } from '../ui';
import './shopFloorTv.css';

// Read-only full-screen shop-floor TV wallboard (16:9, zero scroll).
// Approved layout: header + legend/clock/LIVE, first-pass KPI strip,
// area filter + plant status mix, balanced zone grids (largest zone on
// its own row, remaining zones side by side, each grid closed by a
// zone first-pass rate tile), bottom telemetry row. Every number is
// computed from the live payload — nothing is hard-coded.
// Live updates: polling with backoff reconnect (docs/SHOP-FLOOR-TV.md).
// Configure via URL: /tv?refresh=15&rotate=20&area=MOULDING
// NO login (Ajju explicit): reads the public, allowlist-sanitized feed
// (machine/area/status/counts only — zero PII, no inspection numbers),
// so a factory TV never needs a session and never redirects to /login.
// Default poll is 15s (parseRefreshSeconds).

const n = (counts: Record<string, number>, key: string) => counts[key] ?? 0;

/** True first-pass from the payload (dashboard formula: approved
 *  without review / submitted inspections). Deriving it from
 *  latest-machine APPROVED/(APPROVED+REJECTED) showed 50% on the
 *  seeded DB while the dashboard first-pass rate was 0/6 = 0%. */
function firstPassView(fp: FirstPass | undefined) {
  const approved = fp?.first_pass_approved ?? 0;
  const submitted = fp?.submitted_count ?? 0;
  return { approved, submitted,
    pct: fp?.first_pass_rate != null ? fp.first_pass_rate * 100 : null };
}

const pct1 = (v: number | null) => (v === null ? '—'
  : `${Number.isInteger(Math.round(v * 10) / 10) ? Math.round(v) : v.toFixed(1)}%`);

/** Zone code prefix (MLD / ASM / FWL) from the AREA, never from the
 *  first machine: one mis-assigned machine (FWL-01 once sat under
 *  Moulding) must not relabel the whole zone "FWL rate". Unknown
 *  areas fall back to the majority machine-code prefix. */
const AREA_PREFIX: Record<string, string> = {
  MOULDING: 'MLD', ASSEMBLY_ONLINE: 'ASM', ASSEMBLY: 'ASM',
  FIREWALL: 'FWL',
};
function zonePrefix(area: TvArea): string {
  const known = AREA_PREFIX[area.area_code];
  if (known) return known;
  const tally = new Map<string, number>();
  for (const m of area.machines) {
    const p = m.machine_code.split('-')[0];
    if (p) tally.set(p, (tally.get(p) ?? 0) + 1);
  }
  return [...tally.entries()].sort((a, b) => b[1] - a[1])[0]?.[0]
    ?? area.area_code.slice(0, 3);
}

/** Balanced grid columns for machines + 1 rate tile, capped by ROWS so
 *  tile height never shrinks below the two-line content: hero zone
 *  max 3 rows (30 cells -> 10x3, 34 cells -> 12x3), side zones max
 *  2 rows (8 -> 4x2, 6 -> 3x2, 12 -> 6x2, 9 -> 5x2). The old fixed
 *  10/4 columns turned a 52-station plant (33/11/8) into 4/3/3 rows
 *  and clipped every tile's status line (Ajju screenshot 2027-01-02).
 *  Column caps keep tiles readable; beyond them the dense grid class
 *  shrinks tile type/padding instead of clipping. */
function colsFor(cells: number, single: boolean, wide: boolean): number {
  if (single) return Math.max(1, Math.min(10, Math.ceil(cells / 3)));
  if (cells <= 4) return Math.max(1, cells);
  const targetRows = wide ? 3 : 2;
  return Math.min(wide ? 14 : 7, Math.ceil(cells / targetRows));
}

function statusIcon(status: string): string {
  switch (status) {
    case 'APPROVED': return 'check';
    case 'REJECTED': return 'alertTriangle';
    case 'PENDING': return 'clock';
    case 'UNDER_REVIEW': return 'eye';
    case 'UNDER_INSPECTION': return 'intelligence';
    default: return 'clock';
  }
}

const tileLabel = (status: string) =>
  status === 'UNDER_INSPECTION' ? 'Inspecting' : statusLabel(status);

export default function ShopFloorTv() {
  const [params] = useSearchParams();
  const refreshSeconds = parseRefreshSeconds(params.get('refresh'));
  const rotateSeconds = parseRotateSeconds(params.get('rotate'));
  const [view, setView] = useState(params.get('area') || 'ALL');
  const [rotating, setRotating] = useState(rotateSeconds > 0);
  const [data, setData] = useState<ShopFloorPayload | null>(null);
  const [failures, setFailures] = useState(0);
  const [lastSuccessMs, setLastSuccessMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const failuresRef = useRef(0);

  // Poll loop: schedule the next fetch only after the previous settles,
  // with exponential backoff on failure (auto-reconnect).
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const payload = await api<ShopFloorPayload>('/dashboard/shop-floor/public');
        if (cancelled) return;
        failuresRef.current = 0;
        setFailures(0);
        setData(payload);
        setLastSuccessMs(Date.now());
      } catch {
        if (cancelled) return;
        failuresRef.current += 1;
        setFailures(failuresRef.current);
      }
      if (!cancelled) {
        timer = setTimeout(poll,
          nextPollDelayMs(refreshSeconds, failuresRef.current));
      }
    };
    void poll();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [refreshSeconds]);

  // 1s clock so the wall clock, staleness and age stay truthful.
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  // Optional rotation between ALL and each area view.
  useEffect(() => {
    if (!rotating || rotateSeconds <= 0 || !data) return undefined;
    const codes = data.areas.map((a) => a.area_code);
    const t = setInterval(
      () => setView((v) => nextRotationView(v, codes)),
      rotateSeconds * 1000);
    return () => clearInterval(t);
  }, [rotating, rotateSeconds, data]);

  const state = connectionState(!!data, failures, lastSuccessMs, nowMs,
    refreshSeconds);
  const stale = !!data && isStale(lastSuccessMs, nowMs, refreshSeconds);
  const counts = data?.machine_status_counts ?? {};
  const shownView = data ? effectiveView(data, view) : view;
  const pending = n(counts, 'PENDING');
  const underReview = n(counts, 'UNDER_REVIEW');
  const inspecting = n(counts, 'UNDER_INSPECTION');
  const inactive = n(counts, 'NONE') + n(counts, 'CLOSED')
    + n(counts, 'INACTIVE');
  const total = data?.machine_total ?? 0;
  const fp = firstPassView(data?.first_pass);
  const approvedMachines = n(counts, 'APPROVED');
  const rejectedMachines = n(counts, 'REJECTED');
  const approvedShare = total > 0 ? (approvedMachines / total) * 100 : 0;

  const mix = [
    { key: 'ok', value: approvedMachines },
    { key: 'ng', value: rejectedMachines },
    { key: 'warn', value: pending + underReview },
    { key: 'live', value: inspecting },
    { key: 'muted', value: inactive },
  ].filter((s) => s.value > 0);

  const areas = data ? visibleAreas(data, shownView) : [];
  const single = areas.length === 1;
  // Largest zone gets its own full-width row; the rest share one row.
  const largest = areas.reduce<TvArea | null>(
    (best, a) => (!best || a.machine_total > best.machine_total ? a : best),
    null);
  const heroArea = !single && largest && total > 0
    && largest.machine_total / total > 0.45 ? largest : null;
  const sideAreas = heroArea
    ? areas.filter((a) => a.area_code !== heroArea.area_code) : areas;

  const areaShort = (code: string) => {
    const area = data?.areas.find((a) => a.area_code === code);
    return (area?.area_name ?? code).split(' – ')[0]
      .replace(/ Inspection$/, '');
  };
  const ngDate = (iso: string | null) => {
    if (!iso) return '';
    const s = fmtDateTimeIST(iso); // DD/MM/YYYY, HH:mm
    const m = s.match(/^(\d{2}\/\d{2})\/\d{4}, (\d{2}:\d{2})$/);
    return m ? `${m[1]} · ${m[2]}` : s;
  };

  const renderArea = (area: TvArea, wide: boolean, growBy: 'rows' | 'cols') => {
    const c = area.machine_status_counts;
    const zoneFp = firstPassView(area.first_pass);
    const cells = area.machines.length + 1; // + rate tile closes the grid
    const cols = colsFor(cells, single, wide);
    const rows = Math.ceil(cells / cols);
    const dense = rows >= 4 || cols >= 12;
    const pills = [
      { key: 'ok', value: n(c, 'APPROVED'),
        label: wide ? 'Approved' : 'OK' },
      { key: 'ng', value: n(c, 'REJECTED'),
        label: wide ? 'Rejected' : 'NG' },
      { key: 'warn', value: n(c, 'PENDING') + n(c, 'UNDER_REVIEW'),
        label: wide ? 'Pending / Review'
          : n(c, 'UNDER_REVIEW') === 0 ? 'P'
          : n(c, 'PENDING') === 0 ? 'UR' : 'P/UR' },
      { key: 'live', value: n(c, 'UNDER_INSPECTION'), label: 'Live' },
      { key: 'muted',
        value: n(c, 'NONE') + n(c, 'CLOSED') + n(c, 'INACTIVE'),
        label: 'Inactive' },
    ].filter((p) => p.value > 0);
    return (
      <section key={area.area_code}
        className={`tv-area ${wide ? 'tv-area-wide' : 'tv-area-side'}`}
        style={{ flexGrow: growBy === 'rows' ? rows : cols }}
        aria-label={area.area_name}>
        <div className="tv-area-head">
          <span className="tv-area-icon" aria-hidden="true">
            <Icon name={areaIcon({ code: area.area_code, name: area.area_name })}
              size={19} />
          </span>
          <h2>{area.area_name}</h2>
          <span className="tv-area-meta">
            {zonePrefix(area)} · {String(area.machine_total).padStart(2, '0')}
            {wide ? ' stations' : ''}
          </span>
          <span className="tv-area-pills">
            {pills.map((p) => (
              <span key={p.key} className={`tv-pill tv-pill-${p.key}`}>
                <i aria-hidden="true" />{p.value} {p.label}
              </span>
            ))}
          </span>
        </div>
        <div className={`tv-grid${single ? ' tv-grid-single' : ''}`
          + `${dense ? ' tv-grid-dense' : ''}`}
          style={{ gridTemplateColumns: `repeat(${cols},minmax(0,1fr))` }}>
          {area.machines.map((m) => (
            <div key={m.machine_code}
              title={`${m.machine_code} — ${statusLabel(m.display_status)}${(m.quarantine_holds_count ?? 0) > 0 ? ` · HOLD ×${m.quarantine_holds_count}` : ''}`}
              className={`tv-machine tone-${machineTone(m)}`}>
              <div className="tv-machine-top">
                <b>{m.machine_code}</b>
                <Icon name={statusIcon(m.display_status)} size={17} />
              </div>
              <span className="tv-machine-status">
                {m.display_status === 'UNDER_INSPECTION'
                  ? <i className="tv-live-dot" aria-hidden="true" />
                  : <Icon name={m.display_status === 'APPROVED' ? 'check'
                      : m.display_status === 'REJECTED' ? 'x'
                      : statusIcon(m.display_status)} size={13} />}
                {tileLabel(m.display_status)}
                {m.open_repeat_defect_alerts > 0 && (
                  <em><Icon name="sync" size={11} />{' ×'}{m.open_repeat_defect_alerts}</em>
                )}
                {(m.quarantine_holds_count ?? 0) > 0 && (
                  <em><Icon name="x" size={11} /> HOLD
                    {' ×'}{m.quarantine_holds_count}</em>
                )}
                {(m.patrol_missed_count ?? 0) > 0 && (
                  <em><Icon name="clock" size={11} /> PATROL
                    {' ×'}{m.patrol_missed_count}</em>
                )}
              </span>
            </div>
          ))}
          <div className="tv-rate" aria-label={
            `${area.area_name} first-pass rate ${pct1(zoneFp.pct)}, `
            + `${zoneFp.approved} of ${zoneFp.submitted} submitted`}>
            <span className="tv-rate-label">{zonePrefix(area)} rate</span>
            <b className={zoneFp.pct !== null && zoneFp.pct >= 90
              ? 'tv-rate-good' : ''}>{pct1(zoneFp.pct)}</b>
            <span className="tv-rate-sub">
              {zoneFp.approved} of {zoneFp.submitted} submitted
            </span>
          </div>
        </div>
      </section>
    );
  };

  return (
    <div className="tv" data-testid="shop-floor-tv">
      <header className="tv-head">
        <Link className="tv-back" to="/dashboard"
          aria-label="Back to dashboard">
          <Icon name="arrowLeft" size={20} />
          <span>Back</span>
        </Link>
        <div className="tv-brand">
          <Logo size={54} />
          <div>
            <h1>Digital FPA <span className="tv-title-sep">/</span>{' '}
              <span className="tv-title-sub">Shop-Floor Wallboard</span></h1>
            <p className="tv-sub">
              {data ? <>All <b>{data.machine_total} stations</b> · {data.areas.map((a) =>
                  `${a.area_name.replace(' – Online Inspection', ' Online')} (${a.machine_total})`).join(' · ')}</>
                : 'Connecting to live feed…'}
            </p>
          </div>
        </div>
        <div className="tv-head-right">
          <div className="tv-legend" aria-label="Status legend">
            <span><i className="dot-ok" />Approved</span>
            <span><i className="dot-ng" />Rejected</span>
            <span><i className="dot-warn" />Under Review</span>
            <span><i className="dot-pend" />Pending</span>
            <span><i className="dot-live" />Under Inspection</span>
          </div>
          <div className="tv-clock" title={data
            ? `Updated ${fmtTimeIST(data.server_timestamp)} IST` : undefined}>
            <b>{fmtTimeIST(nowMs)} IST</b>
            <span>Refresh {refreshSeconds}s</span>
          </div>
          <span className={`tv-conn tv-conn-${state}`} role="status">
            <i className="tv-conn-dot" aria-hidden="true" />
            {state === 'live' && 'LIVE'}
            {state === 'connecting' && 'Connecting…'}
            {state === 'reconnecting' && 'Reconnecting…'}
            {state === 'stale' && 'STALE'}
          </span>
        </div>
      </header>

      {!data && failures > 0 && (
        <div className="tv-stale-banner" role="alert">
          <Icon name="alertTriangle" size={22} /> NO LIVE DATA — cannot reach
          the shop-floor feed ({failures} failed attempt
          {failures === 1 ? '' : 's'}). Retrying automatically…
        </div>
      )}
      {stale && (
        <div className="tv-stale-banner" role="alert">
          <Icon name="alertTriangle" size={22} /> STALE DATA — last successful
          update {lastSuccessMs ? `${fmtTimeIST(lastSuccessMs)} IST` : 'never'}
          {lastSuccessMs
            ? ` (${Math.max(0, Math.round((nowMs - lastSuccessMs) / 1000))}s ago)`
            : ''}. Retrying automatically…
        </div>
      )}

      {data && (
        <>
          <section className="tv-counts" aria-label="Machine status counts">
            <div className="tv-count tv-count-fp">
              <div className="tv-count-top">
                <span className="tv-count-label">First-Pass Rate</span>
                <span className="tv-count-tag">
                  {fp.approved} / {fp.submitted} submitted
                </span>
              </div>
              <div className="tv-count-main">
                <b>{pct1(fp.pct)}</b>
                <span className="tv-count-sub">
                  approved without review
                </span>
              </div>
              <div className="tv-fp-bar" aria-hidden="true">
                <i className="tv-fp-ok"
                  style={{ width: `${fp.pct ?? 0}%` }} />
                <i className="tv-fp-ng"
                  style={{ width: `${fp.pct === null ? 0 : 100 - fp.pct}%` }} />
              </div>
            </div>
            <div className="tv-count ok">
              <div className="tv-count-top"><span className="tv-count-label">Approved</span>
                <Icon name="checkCircle" size={17} /></div>
              <div className="tv-count-main"><b>{approvedMachines}</b>
                <span className="tv-count-sub">{approvedShare.toFixed(1)}%</span></div>
            </div>
            <div className="tv-count ng">
              <div className="tv-count-top"><span className="tv-count-label">Rejected</span>
                <Icon name="xCircle" size={17} /></div>
              <div className="tv-count-main"><b>{rejectedMachines}</b>
                <span className="tv-count-sub tv-count-alert">
                  {rejectedMachines > 0 ? 'Action needed' : 'All clear'}</span></div>
            </div>
            <div className="tv-count warn">
              <div className="tv-count-top"><span className="tv-count-label">Pending / Review</span>
                <Icon name="clock" size={17} /></div>
              <div className="tv-count-main"><b>{pending + underReview}</b>
                <span className="tv-count-sub">{pending} P · {underReview} UR</span></div>
            </div>
            <div className="tv-count info">
              <div className="tv-count-top"><span className="tv-count-label">Under Inspection</span>
                <Icon name="intelligence" size={17} /></div>
              <div className="tv-count-main"><b>{inspecting}</b>
                <span className="tv-count-sub">Live runs</span></div>
            </div>
            <div className="tv-count muted">
              <div className="tv-count-top"><span className="tv-count-label">Inactive</span></div>
              <div className="tv-count-main"><b>{inactive}</b>
                <span className="tv-count-sub">
                  {inactive === 0 ? 'All active' : 'No / closed / inactive'}
                </span></div>
            </div>
            <div className="tv-count total">
              <div className="tv-count-top"><span className="tv-count-label">Total</span></div>
              <div className="tv-count-main"><b>{total}</b>
                <span className="tv-count-sub">Stations</span></div>
            </div>
          </section>

          <div className="tv-controls" aria-label="Display controls">
            {['ALL', ...data.areas.map((a) => a.area_code)].map((code) => (
              <button key={code} type="button" aria-pressed={shownView === code}
                className={shownView === code ? 'tv-chip active' : 'tv-chip'}
                onClick={() => { setView(code); setRotating(false); }}>
                {code === 'ALL' ? 'All Areas'
                  : data.areas.find((a) => a.area_code === code)?.area_name ?? code}
                <span className="tv-chip-count">
                  {code === 'ALL' ? total
                    : data.areas.find((a) => a.area_code === code)?.machine_total}
                </span>
              </button>
            ))}
            {rotateSeconds > 0 && (
              <button type="button" aria-pressed={rotating}
                className={rotating ? 'tv-chip active' : 'tv-chip'}
                onClick={() => setRotating((r) => !r)}>
                {rotating ? `Rotating ${rotateSeconds}s` : 'Rotation off'}
              </button>
            )}
            <div className="tv-mix" aria-label="Plant status mix">
              <span className="tv-mix-label">Plant Status Mix</span>
              <span className="tv-mix-bar" aria-hidden="true">
                {mix.map((s) => (
                  <i key={s.key} className={`tv-mix-${s.key}`}
                    style={{ width: `${total > 0 ? (s.value / total) * 100 : 0}%` }} />
                ))}
              </span>
              <b>{mix.map((s) => s.value).join(' · ')}</b>
            </div>
          </div>

          <main className="tv-areas">
            {heroArea && renderArea(heroArea, true, 'rows')}
            {sideAreas.length > 0 && (
              <div className="tv-areas-row"
                style={{ flexGrow: 1.3 * Math.max(...sideAreas.map((a) =>
                  Math.ceil((a.machines.length + 1)
                    / colsFor(a.machines.length + 1, single, single)))) }}>
                {sideAreas.map((area) => renderArea(area, single, 'cols'))}
              </div>
            )}
          </main>

          <footer className="tv-foot">
            <section className="tv-panel tv-panel-ng"
              aria-label="Recent NG checkpoints">
              <div className="tv-panel-head">
                <span className="tv-panel-icon ng"><Icon name="alertTriangle" size={16} /></span>
                <h3>Recent NG Checkpoints</h3>
                <span className="tv-panel-pill ng">
                  {Math.min(4, data.recent_ng_checkpoints.length)} Latest
                </span>
              </div>
              {data.recent_ng_checkpoints.length === 0
                ? <p className="tv-none">None recorded</p>
                : (
                  <ul className="tv-ng-list">
                    {data.recent_ng_checkpoints.slice(0, 4).map((r, i) => (
                      <li key={`${r.machine_code}-${r.checkpoint_code}-${i}`}>
                        <span className="tv-cp">{r.checkpoint_code}</span>
                        <b>{r.machine_code}</b>
                        <span className="tv-ng-area">{areaShort(r.area_code)}</span>
                        <time>{ngDate(r.submitted_at ?? r.recorded_at)}</time>
                      </li>
                    ))}
                  </ul>
                )}
            </section>

            <section className="tv-panel" aria-label="Repeat defect machines">
              <div className="tv-panel-head">
                <span className="tv-panel-icon ok"><Icon name="review" size={16} /></span>
                <h3>Repeat-Defect Machines</h3>
                <span className={`tv-panel-pill ${data.repeat_defect_machines.length === 0 ? 'ok' : 'ng'}`}>
                  {data.repeat_defect_machines.length === 0 ? 'All Clear'
                    : `${data.repeat_defect_machines.length} Alert${data.repeat_defect_machines.length === 1 ? '' : 's'}`}
                </span>
              </div>
              {data.repeat_defect_machines.length === 0
                ? (
                  <div className="tv-clear">
                    <span className="tv-clear-icon">
                      <Icon name="checkCircle" size={24} />
                    </span>
                    <div>
                      <b>No open repeat-defect alerts</b>
                      <span>All {total} machines within configured threshold</span>
                    </div>
                  </div>
                )
                : (
                  <ul className="tv-ng-list tv-ng-list-1">
                    {data.repeat_defect_machines.slice(0, 4).map((r) => (
                      <li key={r.machine_code}>
                        <b>{r.machine_code}</b>
                        <span className="tv-ng-area">{areaShort(r.area_code)}</span>
                        <time>{r.open_alerts} open · {r.repeat_ng_count} repeat NG</time>
                      </li>
                    ))}
                  </ul>
                )}
            </section>

            <section className="tv-panel"
              aria-label="Gauge and change-trigger alerts">
              <div className="tv-panel-head">
                <span className="tv-panel-icon warn"><Icon name="gauge" size={16} /></span>
                <h3>Gauge / Change-Triggered FPA</h3>
                <span className={`tv-panel-pill ${(data.expired_gauge_alerts.count + data.pending_change_triggered_fpa.count) === 0 ? 'muted' : 'warn'}`}>
                  {(data.expired_gauge_alerts.count
                    + data.pending_change_triggered_fpa.count) === 0
                    ? 'Nominal' : 'Attention'}
                </span>
              </div>
              <div className="tv-gauge-cards">
                <div className="tv-gauge-card">
                  <b className={data.expired_gauge_alerts.count > 0 ? 'tv-gauge-ng' : ''}>
                    <Icon name="gauge" size={20} />
                    {data.expired_gauge_alerts.available
                      ? data.expired_gauge_alerts.count : '—'}
                  </b>
                  <span>Expired gauges
                    {data.expired_gauge_alerts.items.slice(0, 2).map((g) => (
                      <em key={g.gauge_code}> · {g.gauge_code} {g.days_overdue}d</em>
                    ))}
                    {!data.expired_gauge_alerts.available
                      && <em> · source not available yet</em>}
                  </span>
                </div>
                <div className="tv-gauge-card">
                  <b className={data.pending_change_triggered_fpa.count > 0 ? 'tv-gauge-warn' : ''}>
                    <Icon name="change4m" size={20} />
                    {data.pending_change_triggered_fpa.available
                      ? data.pending_change_triggered_fpa.count : '—'}
                  </b>
                  <span>Pending 4M FPA
                    {data.pending_change_triggered_fpa.items.slice(0, 2).map((r, i) => (
                      <em key={`${r.machine_code}-${i}`}> · {r.machine_code}</em>
                    ))}
                    {!data.pending_change_triggered_fpa.available
                      && <em> · source not available yet</em>}
                  </span>
                </div>
              </div>
            </section>
          </footer>
        </>
      )}
    </div>
  );
}
