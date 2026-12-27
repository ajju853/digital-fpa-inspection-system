import { describe, expect, it } from 'vitest';
import qiSrc from './pages/QualityIntelligence.tsx?raw';
import {
  alertActions, alertStatusPill, canAckHandover, formatScore, handoverStatusPill, healthCategoryLabel,
  healthCategoryPill, isInsufficient, remarksRequired, scoreBarWidth, scoreColor,
  severityPill, summaryNumber, trendPoints,
} from './intelligence';

describe('severity / status mapping', () => {
  it('maps severities to pill classes, unknown → muted', () => {
    expect(severityPill('CRITICAL')).toBe('pill-ng');
    expect(severityPill('HIGH')).toBe('pill-ng');
    expect(severityPill('MEDIUM')).toBe('pill-warn');
    expect(severityPill('LOW')).toBe('pill-info');
    expect(severityPill('WHATEVER')).toBe('pill-muted');
  });
  it('maps alert statuses', () => {
    expect(alertStatusPill('OPEN')).toBe('pill-warn');
    expect(alertStatusPill('ESCALATED')).toBe('pill-ng');
    expect(alertStatusPill('RESOLVED')).toBe('pill-ok');
    expect(alertStatusPill('CLOSED')).toBe('pill-muted');
  });
  it('lifecycle actions mirror backend transitions', () => {
    // Backend TRANSITIONS: CLOSE only from RESOLVED (earlier = 409).
    expect(alertActions('OPEN')).toEqual(['acknowledge', 'escalate', 'resolve']);
    expect(alertActions('ACKNOWLEDGED')).toEqual(['escalate', 'resolve']);
    expect(alertActions('ESCALATED')).toEqual(['acknowledge', 'resolve']);
    expect(alertActions('OPEN')).not.toContain('close');
    expect(alertActions('RESOLVED')).toEqual(['close']);
    expect(alertActions('CLOSED')).toEqual([]);
  });
  it('remarks required only for resolve/close', () => {
    expect(remarksRequired('resolve')).toBe(true);
    expect(remarksRequired('close')).toBe(true);
    expect(remarksRequired('acknowledge')).toBe(false);
    expect(remarksRequired('escalate')).toBe(false);
  });
});

describe('machine health helpers', () => {
  it('category pills + labels, INSUFFICIENT_DATA never healthy', () => {
    expect(healthCategoryPill('EXCELLENT')).toBe('pill-ok');
    expect(healthCategoryPill('NEEDS_ATTENTION')).toBe('pill-warn');
    expect(healthCategoryPill('CRITICAL')).toBe('pill-ng');
    expect(healthCategoryPill('INSUFFICIENT_DATA')).toBe('pill-muted');
    expect(healthCategoryLabel('NEEDS_ATTENTION')).toBe('Needs attention');
    expect(healthCategoryLabel('INSUFFICIENT_DATA')).toBe('Insufficient data');
  });
  it('score formatting / bar width / colour handle null + clamping', () => {
    expect(formatScore(null)).toBe('—');
    expect(formatScore(undefined)).toBe('—');
    expect(formatScore(87.654)).toBe('87.7');
    expect(scoreBarWidth(null)).toBe(0);
    expect(scoreBarWidth(150)).toBe(100);
    expect(scoreBarWidth(-5)).toBe(0);
    expect(scoreColor(null)).toBe('#8A8F8A');
    expect(scoreColor(90)).toBe('#16A34A');
    expect(scoreColor(65)).toBe('#FBBF24');
    expect(scoreColor(30)).toBe('#FF3B30');
  });
  it('isInsufficient from score, category or sufficiency flag', () => {
    expect(isInsufficient({ score: null, category: 'GOOD', data_sufficiency: 'SUFFICIENT' })).toBe(true);
    expect(isInsufficient({ score: 80, category: 'INSUFFICIENT_DATA', data_sufficiency: 'SUFFICIENT' })).toBe(true);
    expect(isInsufficient({ score: 80, category: 'GOOD', data_sufficiency: 'INSUFFICIENT' })).toBe(true);
    expect(isInsufficient({ score: 80, category: 'GOOD', data_sufficiency: 'SUFFICIENT' })).toBe(false);
  });
  it('trendPoints: oldest-first, drops unscored points', () => {
    const pts = trendPoints([
      { period_type: 'WEEKLY', score: 70, category: 'NEEDS_ATTENTION', recorded_at: '2026-12-20T00:00:00Z' },
      { period_type: 'WEEKLY', score: null, category: 'INSUFFICIENT_DATA', recorded_at: '2026-12-13T00:00:00Z' },
      { period_type: 'WEEKLY', score: 82.5, category: 'GOOD', recorded_at: '2026-12-06T00:00:00Z' },
    ]);
    expect(pts.map((p) => p.score)).toEqual([82.5, 70]);
    expect(trendPoints([])).toEqual([]);
  });
});

describe('handover helpers', () => {
  it('status pills', () => {
    expect(handoverStatusPill('GENERATED')).toBe('pill-warn');
    expect(handoverStatusPill('COMPLETED')).toBe('pill-ok');
    expect(handoverStatusPill('ACKNOWLEDGED')).toBe('pill-info');
  });
  it('summaryNumber is defensive about summary shape', () => {
    expect(summaryNumber({ total_inspections: 12 }, 'total_inspections')).toBe(12);
    expect(summaryNumber({}, 'missing')).toBe(0);
    expect(summaryNumber({ x: 'nope' }, 'x')).toBe(0);
  });
});

describe('canAckHandover (outgoing → incoming, four-eyes)', () => {
  const ack = (role: 'OUTGOING' | 'INCOMING', user_id: string) => ({
    id: role, user_id, user_name: 'X', ack_role: role, remarks: null,
    acknowledged_at: '2026-12-27T00:00:00Z',
  });
  it('outgoing first, then incoming by a different user', () => {
    expect(canAckHandover({ acknowledgements: [] }, 'OUTGOING', 'u1')).toBe(true);
    expect(canAckHandover({ acknowledgements: [] }, 'INCOMING', 'u1')).toBe(false);
    const h = { acknowledgements: [ack('OUTGOING', 'u1')] };
    expect(canAckHandover(h, 'OUTGOING', 'u2')).toBe(false);
    expect(canAckHandover(h, 'INCOMING', 'u1')).toBe(false); // same user
    expect(canAckHandover(h, 'INCOMING', 'u2')).toBe(true);
    expect(canAckHandover(h, 'INCOMING', undefined)).toBe(true); // backend enforces
    const done = { acknowledgements: [ack('OUTGOING', 'u1'), ack('INCOMING', 'u2')] };
    expect(canAckHandover(done, 'INCOMING', 'u3')).toBe(false);
  });
});

describe('Quality Intelligence page (static)', () => {
  it('disclaimer is always visible, exactly once (not collapsed)', () => {
    expect(qiSrc).not.toContain('<details className="disclaimer">');
    expect(qiSrc).toContain('Proposed configuration — not official standards');
    expect(qiSrc.match(/HEALTH_DISCLAIMER/g)).toHaveLength(2); // import + render
  });
  it('escalation deadline only promised for OPEN alerts', () => {
    expect(qiSrc).toContain("a.status === 'OPEN' && a.escalation_deadline");
    expect(qiSrc).toContain('if unacknowledged');
  });
});
