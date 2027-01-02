import { describe, expect, it } from 'vitest';
import {
  areaCountSummary, connectionState, effectiveView, isStale, machineTone,
  nextPollDelayMs, nextRotationView,
  parseRefreshSeconds, parseRotateSeconds, statusLabel, statusTone,
  visibleAreas, type ShopFloorPayload,
} from './shopFloor';
import tvSrc from './pages/ShopFloorTv.tsx?raw';
import appSrc from './App.tsx?raw';

describe('colour mapping', () => {
  it('green approved, red rejected, amber pending/review/inspection, grey rest', () => {
    expect(statusTone('APPROVED')).toBe('ok');
    expect(statusTone('REJECTED')).toBe('ng');
    expect(statusTone('PENDING')).toBe('warn');
    expect(statusTone('UNDER_REVIEW')).toBe('warn');
    expect(statusTone('UNDER_INSPECTION')).toBe('info'); // distinct from Under Review amber
    expect(statusTone('NONE')).toBe('muted');
    expect(statusTone('INACTIVE')).toBe('muted');
    expect(statusTone('CLOSED')).toBe('muted');
    expect(statusTone('WHATEVER')).toBe('muted');
  });
  it('quarantine HOLD overrides tile tone to red, even when latest is APPROVED', () => {
    expect(machineTone({ display_status: 'APPROVED', quarantine_holds_count: 1 })).toBe('ng');
    expect(machineTone({ display_status: 'APPROVED', quarantine_holds_count: 3 })).toBe('ng');
    expect(machineTone({ display_status: 'UNDER_REVIEW', quarantine_holds_count: 1 })).toBe('ng');
    expect(machineTone({ display_status: 'NONE', quarantine_holds_count: 1 })).toBe('ng');
    expect(machineTone({ display_status: 'APPROVED', quarantine_holds_count: 0 })).toBe('ok');
    expect(machineTone({ display_status: 'APPROVED' })).toBe('ok');
    expect(machineTone({ display_status: 'REJECTED', quarantine_holds_count: 0 })).toBe('ng');
    // Tile uses machineTone and keeps the HOLD badge.
    expect(tvSrc).toContain('tone-${machineTone(m)}');
    expect(tvSrc).not.toContain('tone-${statusTone(m.display_status)}');
    expect(tvSrc).toContain('HOLD');
  });
  it('labels are human-readable', () => {
    expect(statusLabel('UNDER_REVIEW')).toBe('Under Review');
    expect(statusLabel('NONE')).toBe('No Inspection');
  });
});

describe('refresh configuration', () => {
  it('defaults and clamps refresh seconds', () => {
    expect(parseRefreshSeconds(null)).toBe(15);
    expect(parseRefreshSeconds('abc')).toBe(15);
    expect(parseRefreshSeconds('1')).toBe(5);
    expect(parseRefreshSeconds('30')).toBe(30);
    expect(parseRefreshSeconds('9999')).toBe(300);
  });
  it('rotation off unless a sane interval is given', () => {
    expect(parseRotateSeconds(null)).toBe(0);
    expect(parseRotateSeconds('0')).toBe(0);
    expect(parseRotateSeconds('20')).toBe(20);
  });
});

describe('reconnect backoff', () => {
  it('polls at refresh interval on success, backs off exponentially on failure', () => {
    expect(nextPollDelayMs(15, 0)).toBe(15_000);
    expect(nextPollDelayMs(15, 1)).toBe(30_000);
    expect(nextPollDelayMs(15, 2)).toBe(60_000);
    expect(nextPollDelayMs(15, 3)).toBe(120_000);
    expect(nextPollDelayMs(15, 10)).toBe(120_000); // capped, keeps retrying
  });
});

describe('stale indication + connection state', () => {
  const t0 = 1_000_000;
  it('fresh within 2.5 intervals, stale beyond, stale if never updated', () => {
    expect(isStale(t0, t0 + 30_000, 15)).toBe(false);
    expect(isStale(t0, t0 + 40_000, 15)).toBe(true);
    expect(isStale(null, t0, 15)).toBe(true);
  });
  it('connection state transitions', () => {
    expect(connectionState(false, 0, null, t0, 15)).toBe('connecting');
    expect(connectionState(false, 2, null, t0, 15)).toBe('reconnecting');
    expect(connectionState(true, 0, t0, t0 + 1000, 15)).toBe('live');
    expect(connectionState(true, 1, t0, t0 + 1000, 15)).toBe('reconnecting');
    expect(connectionState(true, 3, t0, t0 + 90_000, 15)).toBe('stale');
  });
});

describe('area filter + rotation', () => {
  const payload = {
    areas: [
      { area_code: 'MOULDING', area_name: 'Moulding', machine_total: 29, machine_status_counts: {}, machines: [] },
      { area_code: 'FIREWALL', area_name: 'Firewall', machine_total: 5, machine_status_counts: {}, machines: [] },
    ],
  } as unknown as ShopFloorPayload;
  it('filters to one area, ALL/unknown shows everything', () => {
    expect(visibleAreas(payload, 'ALL')).toHaveLength(2);
    expect(visibleAreas(payload, 'MOULDING')).toHaveLength(1);
    expect(visibleAreas(payload, 'NOPE')).toHaveLength(2);
  });
  it('rotation cycles ALL → areas → ALL', () => {
    const codes = ['MOULDING', 'ASSEMBLY_ONLINE', 'FIREWALL'];
    expect(nextRotationView('ALL', codes)).toBe('MOULDING');
    expect(nextRotationView('FIREWALL', codes)).toBe('ALL');
    expect(nextRotationView('NOPE', codes)).toBe('ALL');
  });
});

describe('TV view is read-only', () => {
  it('no edit/navigation controls, no mutating API calls', () => {
    expect(tvSrc).not.toMatch(/method:\s*'(POST|PUT|PATCH|DELETE)'/);
    expect(tvSrc).not.toContain('<NavLink');
    // Explicit header Back button is the only way out to the portal.
    expect(tvSrc).toContain('aria-label="Back to dashboard"');
    expect(tvSrc).not.toContain('<input');
    expect(tvSrc).not.toContain('<form');
    expect(tvSrc).not.toContain('navigate(');
    // Only the public read endpoint is fetched (no-login wallboard).
    expect(tvSrc).toContain("'/dashboard/shop-floor/public'");
    expect(tvSrc).not.toContain("'/dashboard/shop-floor'");
  });
  it('route exists outside the portal shell (full-screen, no sidebar)', () => {
    expect(appSrc).toContain('path="/tv"');
    expect(appSrc).not.toContain('<Shell><Guard allow={() => true}><ShopFloorTv');
  });
  it('factory TV needs NO login: /tv has no Guard, so no /login redirect', () => {
    // Guard bounces unauthenticated users to /login — /tv must not use
    // it at all (Ajju explicit: wallboard bina login).
    expect(appSrc).toContain(
      '<Route path="/tv" element={<ShopFloorTv />} />');
    expect(appSrc).not.toMatch(/path="\/tv"[^>]*Guard/);
    // Default poll stays 15s.
    expect(parseRefreshSeconds(null)).toBe(15);
  });
  it('shows stale banner and connection status', () => {
    expect(tvSrc).toContain('STALE DATA');
    expect(tvSrc).toContain('Reconnecting');
  });
});

describe('area counts reconcile + view fallback', () => {
  it('areaCountSummary names every bucket so figures sum to total', () => {
    const counts = { APPROVED: 10, REJECTED: 2, PENDING: 1, UNDER_REVIEW: 3,
      UNDER_INSPECTION: 4, NONE: 5, CLOSED: 1, INACTIVE: 2 };
    expect(areaCountSummary(counts, 28)).toBe(
      '10 approved · 2 rejected · 4 pending/under review · 4 under inspection · '
      + '8 no/closed/inactive · 28 machines');
    expect(areaCountSummary({}, 0)).toContain('0 machines');
  });
  it('effectiveView falls back to ALL for unknown ?area= codes', () => {
    const payload = { areas: [{ area_code: 'MOULDING' }] } as unknown as ShopFloorPayload;
    expect(effectiveView(payload, 'MOULDING')).toBe('MOULDING');
    expect(effectiveView(payload, 'NOPE')).toBe('ALL');
    expect(effectiveView(payload, 'ALL')).toBe('ALL');
  });
  it('TV explains a feed that never connected', () => {
    expect(tvSrc).toContain('NO LIVE DATA');
  });
});
