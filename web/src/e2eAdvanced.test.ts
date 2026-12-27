/**
 * E2E area 8/10 (web): shop-floor TV rotation over the 29/7/5 areas,
 * stale/backoff caps, and area count reconciliation.
 */
import { describe, expect, it } from 'vitest';
import {
  areaCountSummary, connectionState, isStale, nextPollDelayMs,
  nextRotationView, parseRefreshSeconds, parseRotateSeconds,
} from './shopFloor';

describe('shop-floor TV rotation (41 machines, 3 areas)', () => {
  it('cycles ALL -> MOULDING -> ASSEMBLY_ONLINE -> FIREWALL -> ALL', () => {
    const areas = ['MOULDING', 'ASSEMBLY_ONLINE', 'FIREWALL'];
    let view = 'ALL';
    const seen: string[] = [];
    for (let i = 0; i < 4; i += 1) {
      view = nextRotationView(view, areas);
      seen.push(view);
    }
    expect(seen).toEqual(
      ['MOULDING', 'ASSEMBLY_ONLINE', 'FIREWALL', 'ALL']);
  });

  it('area summary buckets reconcile to the area total', () => {
    // 29 moulding machines across every display bucket.
    const counts = {
      APPROVED: 10, REJECTED: 2, PENDING: 3, UNDER_REVIEW: 1,
      UNDER_INSPECTION: 4, NONE: 6, CLOSED: 2, INACTIVE: 1,
    };
    expect(Object.values(counts).reduce((a, b) => a + b, 0)).toBe(29);
    const summary = areaCountSummary(counts, 29);
    expect(summary).toContain('10 approved');
    expect(summary).toContain('2 rejected');
    expect(summary).toContain('4 pending'); // PENDING + UNDER_REVIEW
    expect(summary).toContain('4 under inspection');
    expect(summary).toContain('9 no/closed/inactive');
    expect(summary).toContain('29 machines');
  });
});

describe('shop-floor TV polling resilience', () => {
  it('backoff is capped and stale detection has a hard edge', () => {
    expect(nextPollDelayMs(15, 0)).toBe(15_000);
    expect(nextPollDelayMs(15, 1)).toBe(30_000);
    expect(nextPollDelayMs(15, 99)).toBe(120_000); // 8x / 120s cap
    expect(nextPollDelayMs(300, 3)).toBe(120_000);
    const t0 = 1_000_000;
    expect(isStale(t0, t0 + 37_500, 15)).toBe(false); // exactly 2.5x
    expect(isStale(t0, t0 + 37_501, 15)).toBe(true);
    expect(connectionState(true, 0, t0, t0 + 60_000, 15)).toBe('stale');
    expect(connectionState(false, 0, null, t0, 15)).toBe('connecting');
    expect(connectionState(false, 2, null, t0, 15)).toBe('reconnecting');
  });

  it('refresh/rotate query params are clamped, never hammering', () => {
    expect(parseRefreshSeconds('1')).toBe(5);
    expect(parseRefreshSeconds('99999')).toBe(300);
    expect(parseRefreshSeconds('abc')).toBe(15);
    expect(parseRefreshSeconds(null)).toBe(15);
    expect(parseRotateSeconds('0')).toBe(0);
    expect(parseRotateSeconds('2')).toBe(5);
    expect(parseRotateSeconds('99999')).toBe(600);
  });
});
