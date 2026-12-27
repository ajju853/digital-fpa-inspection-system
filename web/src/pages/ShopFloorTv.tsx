import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { fmtDateTimeIST, fmtTimeIST } from '../dates';
import {
  areaCountSummary, connectionState, effectiveView, isStale,
  nextPollDelayMs, nextRotationView,
  parseRefreshSeconds, parseRotateSeconds, statusLabel, statusTone,
  visibleAreas, type ShopFloorPayload,
} from '../shopFloor';
import './shopFloorTv.css';

// Read-only full-screen shop-floor TV view (16:9). No navigation, no
// edit controls — only display controls (area filter / rotation).
// Live updates: polling with backoff reconnect (docs/SHOP-FLOOR-TV.md).
// Configure via URL: /tv?refresh=15&rotate=20&area=MOULDING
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
        const payload = await api<ShopFloorPayload>('/dashboard/shop-floor');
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

  // 1s clock so staleness / last-updated age stay truthful between polls.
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
  const pending = (counts.PENDING ?? 0) + (counts.UNDER_REVIEW ?? 0);

  return (
    <div className="tv" data-testid="shop-floor-tv">
      <header className="tv-head">
        <div>
          <h1>Digital FPA · Shop-Floor Wallboard</h1>
          <p className="tv-sub">
            {data ? `All ${data.machine_total} stations · ` + data.areas.map((a) =>
                `${a.area_name.replace(' – Online Inspection', ' Online').replace(' Inspection', '')} (${a.machine_total})`).join(' · ')
              : 'Connecting to live feed…'}
          </p>
        </div>
        <div className="tv-head-right">
          <span className={`tv-conn tv-conn-${state}`} role="status">
            {state === 'live' && '● LIVE'}
            {state === 'connecting' && '● Connecting…'}
            {state === 'reconnecting' && '● Reconnecting…'}
            {state === 'stale' && '● STALE — connection lost'}
          </span>
          <span className="tv-updated">
            {data
              ? `Updated ${fmtTimeIST(data.server_timestamp)} IST`
                + ` · refresh ${refreshSeconds}s`
              : `refresh ${refreshSeconds}s`}
          </span>
        </div>
      </header>

      {!data && failures > 0 && (
        <div className="tv-stale-banner" role="alert">
          ⚠ NO LIVE DATA — cannot reach the shop-floor feed
          ({failures} failed attempt{failures === 1 ? '' : 's'}).
          Retrying automatically…
        </div>
      )}

      {stale && (
        <div className="tv-stale-banner" role="alert">
          ⚠ STALE DATA — last successful update{' '}
          {lastSuccessMs ? `${fmtTimeIST(lastSuccessMs)} IST` : 'never'}
          {lastSuccessMs
            ? ` (${Math.max(0, Math.round((nowMs - lastSuccessMs) / 1000))}s ago)`
            : ''}.
          Retrying automatically…
        </div>
      )}

      {data && (
        <>
          <section className="tv-counts" aria-label="Machine status counts">
            <div className="tv-count ok"><b>{counts.APPROVED ?? 0}</b><span>Approved</span></div>
            <div className="tv-count ng"><b>{counts.REJECTED ?? 0}</b><span>Rejected</span></div>
            <div className="tv-count warn"><b>{pending}</b><span>Pending / Under Review</span></div>
            <div className="tv-count info"><b>{counts.UNDER_INSPECTION ?? 0}</b><span>Under Inspection</span></div>
            <div className="tv-count muted">
              <b>{(counts.NONE ?? 0) + (counts.CLOSED ?? 0) + (counts.INACTIVE ?? 0)}</b>
              <span>No / Closed / Inactive</span>
            </div>
            <div className="tv-count total"><b>{data.machine_total}</b><span>Machines</span></div>
          </section>

          <div className="tv-controls" aria-label="Display controls">
            {['ALL', ...data.areas.map((a) => a.area_code)].map((code) => (
              <button key={code} type="button"
                className={shownView === code ? 'tv-chip active' : 'tv-chip'}
                onClick={() => { setView(code); setRotating(false); }}>
                {code === 'ALL' ? 'All Areas'
                  : data.areas.find((a) => a.area_code === code)?.area_name ?? code}
              </button>
            ))}
            {rotateSeconds > 0 && (
              <button type="button"
                className={rotating ? 'tv-chip active' : 'tv-chip'}
                onClick={() => setRotating((r) => !r)}>
                {rotating ? `Rotating ${rotateSeconds}s` : 'Rotation off'}
              </button>
            )}
          </div>

          <main className="tv-areas">
            {visibleAreas(data, shownView).map((area) => (
              <section key={area.area_code} className="tv-area"
                // Share screen height by grid rows (~10 cards/row):
                // Moulding 29 -> 3 rows, Assembly 7 / Firewall 5 -> 1.
                style={{ flexGrow: Math.max(1, Math.ceil(area.machine_total / 10)) }}
                aria-label={area.area_name}>
                <h2>
                  {area.area_name}
                  <span>
                    {areaCountSummary(area.machine_status_counts,
                      area.machine_total)}
                  </span>
                </h2>
                <div className={visibleAreas(data, shownView).length === 1
                    ? 'tv-grid tv-grid-single' : 'tv-grid'}>
                  {area.machines.map((m) => (
                    <div key={m.machine_code}
                      title={`${m.machine_code} — ${statusLabel(m.display_status)}`}
                      className={`tv-machine tone-${statusTone(m.display_status)}`}>
                      <b>{m.machine_code}</b>
                      <span>{statusLabel(m.display_status)}</span>
                      {m.open_repeat_defect_alerts > 0 && (
                        <em>↻ repeat ×{m.open_repeat_defect_alerts}</em>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            ))}
          </main>

          <footer className="tv-foot">
            <section aria-label="Recent NG checkpoints">
              <h3>Recent NG Checkpoints</h3>
              {data.recent_ng_checkpoints.length === 0
                ? <p className="tv-none">None recorded</p>
                : (
                  <ul>
                    {data.recent_ng_checkpoints.slice(0, 4).map((r, i) => (
                      <li key={`${r.machine_code}-${r.checkpoint_code}-${i}`}>
                        <b>{r.checkpoint_code}</b> · {r.machine_code} · {r.area_code}
                        {r.submitted_at
                          ? ` · ${fmtDateTimeIST(r.submitted_at)}` : ''}
                      </li>
                    ))}
                  </ul>
                )}
            </section>
            <section aria-label="Repeat defect machines">
              <h3>Repeat-Defect Machines</h3>
              {data.repeat_defect_machines.length === 0
                ? <p className="tv-none">No open repeat-defect alerts</p>
                : (
                  <ul>
                    {data.repeat_defect_machines.slice(0, 4).map((r) => (
                      <li key={r.machine_code}>
                        <b>{r.machine_code}</b> · {r.open_alerts} open alert(s)
                        · {r.repeat_ng_count} repeat NG
                      </li>
                    ))}
                  </ul>
                )}
            </section>
            <section aria-label="Gauge and change-trigger alerts">
              <h3>Gauge / Change-Triggered FPA</h3>
              <ul>
                <li>
                  Expired gauges:{' '}
                  {data.expired_gauge_alerts.available
                    ? data.expired_gauge_alerts.count
                    : 'source not available yet'}
                  {data.expired_gauge_alerts.items.slice(0, 3).map((g) => (
                    <span key={g.gauge_code}>
                      {' · '}<b>{g.gauge_code}</b> {g.days_overdue}d overdue
                    </span>
                  ))}
                </li>
                <li>
                  Pending change-triggered FPA:{' '}
                  {data.pending_change_triggered_fpa.available
                    ? data.pending_change_triggered_fpa.count
                    : 'source not available yet'}
                  {data.pending_change_triggered_fpa.items.slice(0, 3).map((r, i) => (
                    <span key={`${r.machine_code}-${i}`}>
                      {' · '}<b>{r.machine_code}</b> {statusLabel(r.status)}
                    </span>
                  ))}
                </li>
              </ul>
            </section>
          </footer>
        </>
      )}
    </div>
  );
}
