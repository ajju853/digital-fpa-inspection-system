import { describe, expect, it } from 'vitest';
import {
  areaLabel, menuTop, nextPendingReviewId, splitAlertActions, statusBannerClass, statusExplanation,
} from './webUi';

describe('statusBannerClass', () => {
  it('colours the why-status box by status', () => {
    expect(statusBannerClass('APPROVED')).toContain('banner-ok');
    expect(statusBannerClass('REJECTED')).toContain('banner-ng');
    expect(statusBannerClass('UNDER_REVIEW')).toContain('banner-warn');
    expect(statusBannerClass('PENDING')).toContain('banner-warn');
    expect(statusBannerClass('DRAFT')).toContain('banner-muted');
    expect(statusBannerClass('CLOSED')).toContain('banner-info');
  });
});

describe('statusExplanation', () => {
  it('explains rejected via NG count and approved via totals', () => {
    expect(statusExplanation('REJECTED', { ok: 18, ng: 2, total: 20 })).toContain('2 checkpoint');
    expect(statusExplanation('APPROVED', { ok: 20, ng: 0, total: 20 })).toContain('20 checkpoints');
    expect(statusExplanation('UNDER_REVIEW', { ok: 0, ng: 0, total: 0 })).toContain('Quality Engineer');
  });
  it('never contradicts the checkpoint counts', () => {
    // Approved despite NG: must not claim all checkpoints passed.
    const approvedNg = statusExplanation('APPROVED', { ok: 19, ng: 1, total: 20 });
    expect(approvedNg).toContain('despite 1 NG checkpoint');
    expect(approvedNg).not.toContain('All 20 checkpoints passed');
    // Reviewer rejection with zero NG: must not blame a mandatory NG.
    const rejectedNoNg = statusExplanation('REJECTED', { ok: 20, ng: 0, total: 20 });
    expect(rejectedNoNg).toContain('no checkpoint is marked NG');
    expect(rejectedNoNg).not.toContain('0 checkpoint');
    // Singular/plural and empty-checkpoint edge cases.
    expect(statusExplanation('REJECTED', { ok: 19, ng: 1, total: 20 })).toContain('1 checkpoint marked NG');
    expect(statusExplanation('APPROVED', { ok: 0, ng: 0, total: 0 })).not.toContain('All 0');
    expect(statusExplanation('UNDER_REVIEW', { ok: 18, ng: 2, total: 20 })).toContain('2 NG checkpoints');
  });
});

describe('nextPendingReviewId', () => {
  const rows = [
    { id: 'a', inspector_id: 'me' },
    { id: 'b', inspector_id: 'other' },
    { id: 'c', inspector_id: 'me' },
  ];
  it('skips current and own inspections (four-eyes)', () => {
    expect(nextPendingReviewId(rows, 'b', 'me')).toBeNull();
    expect(nextPendingReviewId(rows, 'a', 'me')).toBe('b');
    expect(nextPendingReviewId([], 'a', 'me')).toBeNull();
  });
});

describe('splitAlertActions', () => {
  it('keeps one primary action, rest overflow', () => {
    expect(splitAlertActions(['acknowledge', 'escalate', 'resolve', 'close']))
      .toEqual({ primary: 'resolve', overflow: ['acknowledge', 'escalate', 'close'] });
    expect(splitAlertActions(['acknowledge', 'escalate']))
      .toEqual({ primary: 'acknowledge', overflow: ['escalate'] });
    expect(splitAlertActions([])).toEqual({ primary: null, overflow: [] });
  });
});

describe('areaLabel', () => {
  it('prefers readable name over code', () => {
    expect(areaLabel('Moulding', 'MLD')).toBe('Moulding');
    expect(areaLabel(null, 'MLD')).toBe('MLD');
    expect(areaLabel('', '')).toBe('—');
  });
});

describe('menuTop (⋯ overflow menu placement)', () => {
  it('opens below the button when there is room', () => {
    expect(menuTop(100, 130, 84, 700)).toBe(136);
  });
  it('flips above the button near the viewport bottom', () => {
    // button bottom 670, menu 84 tall: below would end at 760 > 700
    expect(menuTop(641, 670, 84, 700)).toBe(641 - 84 - 6);
  });
  it('never goes above the viewport top', () => {
    expect(menuTop(10, 690, 84, 700)).toBe(8);
  });
});
