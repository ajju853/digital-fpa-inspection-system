import { describe, expect, it } from 'vitest';
import {
  allowedReviewActions, checkpointSaveErrors, cleanReportParams, isPlaceholderLabel,
  ngRemarkMissing, parseSettingValue, referencePhotoError, reviewCommentError,
} from './validation';

const cp = (over: Partial<Parameters<typeof checkpointSaveErrors>[0][number]> = {}) => ({
  code: 'CP-01', label: 'Configured label', is_enabled: true,
  result_type: 'PASS_FAIL', numeric_min: null, numeric_max: null, ...over,
});

describe('placeholder checkpoints', () => {
  it('placeholder is decided by label, not enabled state', () => {
    expect(isPlaceholderLabel('Checkpoint CP-01 [QE TO CONFIGURE]')).toBe(true);
    expect(isPlaceholderLabel('Checkpoint CP-07')).toBe(true);
    expect(isPlaceholderLabel('')).toBe(true);
    expect(isPlaceholderLabel(null)).toBe(true);
    expect(isPlaceholderLabel('Real configured checkpoint')).toBe(false);
  });
  it('enabled placeholder blocks save; disabled placeholder and disabled real checkpoint pass', () => {
    expect(checkpointSaveErrors([cp({ label: 'Checkpoint CP-01 [QE TO CONFIGURE]', is_enabled: true })]))
      .toHaveLength(1);
    expect(checkpointSaveErrors([cp({ label: 'Checkpoint CP-01 [QE TO CONFIGURE]', is_enabled: false })]))
      .toEqual([]);
    // A real checkpoint Quality deliberately disabled is not a placeholder error.
    expect(checkpointSaveErrors([cp({ is_enabled: false })])).toEqual([]);
  });
  it('empty label and inverted numeric limits block save', () => {
    expect(checkpointSaveErrors([cp({ label: '  ' })]).join()).toContain('label is required');
    expect(checkpointSaveErrors([cp({ result_type: 'NUMERIC', numeric_min: 10, numeric_max: 5 })]).join())
      .toContain('must not exceed');
    expect(checkpointSaveErrors([cp({ result_type: 'NUMERIC', numeric_min: 5, numeric_max: 10 })])).toEqual([]);
  });
});

describe('review actions by status and four-eyes', () => {
  const names = (status: string, own = false) => allowedReviewActions(status, own).map((a) => a.action);
  it('UNDER_REVIEW / REJECTED get decision actions, ESCALATE only from REJECTED', () => {
    expect(names('UNDER_REVIEW')).toEqual(['APPROVE', 'REJECT_CONFIRM', 'REQUEST_REVISION', 'COMMENT']);
    expect(names('REJECTED')).toContain('ESCALATE');
    expect(names('REJECTED')).toContain('CLOSE');
  });
  it('APPROVED only Close/Comment; DRAFT/CLOSED never Approve (no dead buttons)', () => {
    expect(names('APPROVED')).toEqual(['CLOSE', 'COMMENT']);
    expect(names('DRAFT')).toEqual(['COMMENT']);
    expect(names('CLOSED')).toEqual(['COMMENT']);
    expect(names('PENDING')).toEqual(['COMMENT']);
  });
  it('own inspection: decision actions withheld, comment allowed', () => {
    expect(names('UNDER_REVIEW', true)).toEqual(['COMMENT']);
    expect(names('REJECTED', true)).toEqual(['COMMENT']);
  });
  it('comment mandatory for every action except Close, whitespace does not count', () => {
    for (const a of ['APPROVE', 'REJECT_CONFIRM', 'REQUEST_REVISION', 'ESCALATE', 'COMMENT']) {
      expect(reviewCommentError(a, '   ')).toContain('mandatory');
      expect(reviewCommentError(a, 'evidence checked')).toBeNull();
    }
    expect(reviewCommentError('CLOSE', '')).toBeNull();
  });
});

describe('NG remark, report params, settings, photos', () => {
  it('NG without remark is flagged, OK is not', () => {
    expect(ngRemarkMissing('NG', null)).toBe(true);
    expect(ngRemarkMissing('NG', '  ')).toBe(true);
    expect(ngRemarkMissing('NG', 'scratch seen')).toBe(false);
    expect(ngRemarkMissing('PASS', null)).toBe(false);
  });
  it('report params are trimmed, blanks dropped, inverted dates rejected', () => {
    expect(cleanReportParams({ part_number: ' PN-1 ', barcode: '  ' }))
      .toEqual({ values: { part_number: 'PN-1' }, error: null });
    expect(cleanReportParams({ date_from: '2026-12-10', date_to: '2026-12-01' }).error)
      .toContain('must not be after');
    expect(cleanReportParams({ date_from: '2026-12-01', date_to: '2026-12-10' }).error).toBeNull();
  });
  it('settings: empty numeric is an error, never silently 0', () => {
    expect(parseSettingValue('INT', '').error).toContain('empty');
    expect(parseSettingValue('FLOAT', ' ').error).toContain('empty');
    expect(parseSettingValue('INT', '3.5').error).toContain('whole number');
    expect(parseSettingValue('INT', '42')).toEqual({ value: 42, error: null });
    expect(parseSettingValue('BOOL', 'true')).toEqual({ value: true, error: null });
    expect(parseSettingValue('JSON', '{bad').error).toContain('not valid JSON');
  });
  it('reference photos limited to JPEG/PNG/WebP, non-empty', () => {
    expect(referencePhotoError({ type: 'image/gif', size: 10 })).toContain('JPEG');
    expect(referencePhotoError({ type: 'image/png', size: 0 })).toContain('empty');
    expect(referencePhotoError({ type: 'image/webp', size: 10 })).toBeNull();
  });
});
