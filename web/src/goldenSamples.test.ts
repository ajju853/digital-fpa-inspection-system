import { describe, expect, it } from 'vitest';
import {
  approveBlockReason, canManageGoldenSamples, defaultRevisionId, goldenStatusLabel,
  groupGoldenHistory, resolveRevisionId, validateGoldenFile, type GoldenSample,
} from './goldenSamples';
import type { User } from './types';

const user = (roles: string[], permissions: string[] = []): User => ({
  id: 'u1', username: 'x', full_name: 'X', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

const sample = (over: Partial<GoldenSample>): GoldenSample => ({
  id: 's1', part_id: 'p1', part_number: 'PN-1', part_revision_id: 'r1',
  part_revision_code: 'A', view_label: 'Front', revision_number: 1,
  reference_description: null, status: 'DRAFT', is_effective: false,
  effective_date: null, content_type: 'image/png', size_bytes: 10,
  sha256: null, content_url: '/api/v1/golden-samples/s1/content',
  created_by: 'uploader-1', created_by_name: null, approved_by_name: null, approved_at: null,
  superseded_by_id: null, superseded_at: null, supersede_reason: null,
  created_at: '2026-12-26T00:00:00Z', visual_aid_only: true, ...over,
});

describe('golden sample management RBAC (UI mirror of backend)', () => {
  it('only QM can manage (matrix); QE/inspector/admin view-only, role alone never grants', () => {
    expect(canManageGoldenSamples(user(['QUALITY_MANAGER'], ['golden_samples:manage']))).toBe(true);
    // Legacy bridge: QM + parts:manage until the granular grant lands.
    expect(canManageGoldenSamples(user(['QUALITY_MANAGER'], ['parts:manage']))).toBe(true);
    expect(canManageGoldenSamples(user(['QUALITY_ENGINEER'], ['golden_samples:read', 'parts:manage']))).toBe(false);
    expect(canManageGoldenSamples(user(['INSPECTOR'], ['golden_samples:read']))).toBe(false);
    expect(canManageGoldenSamples(user(['ADMINISTRATOR'], ['golden_samples:read', 'parts:manage']))).toBe(false);
    expect(canManageGoldenSamples(user(['QUALITY_MANAGER']))).toBe(false); // no permission
    expect(canManageGoldenSamples(null)).toBe(false);
  });
});

describe('status labels', () => {
  it('distinguishes draft / approved-effective / superseded', () => {
    expect(goldenStatusLabel(sample({}))).toBe('Draft');
    expect(goldenStatusLabel(sample({ status: 'APPROVED', is_effective: true })))
      .toBe('Approved · effective');
    expect(goldenStatusLabel(sample({ status: 'SUPERSEDED' }))).toBe('Superseded');
  });
});

describe('revision history grouping', () => {
  it('groups by part revision + view, newest revision first', () => {
    const groups = groupGoldenHistory([
      sample({ id: 'a', revision_number: 1, status: 'SUPERSEDED' }),
      sample({ id: 'b', revision_number: 2, status: 'APPROVED', is_effective: true }),
      sample({ id: 'c', view_label: 'Back', revision_number: 1 }),
    ]);
    expect(groups).toHaveLength(2);
    const front = groups.find((g) => g.label.includes('Front'))!;
    expect(front.rows.map((r) => r.revision_number)).toEqual([2, 1]);
    expect(front.rows[0].is_effective).toBe(true);
  });
});

describe('upload revision default', () => {
  const revs = [
    { id: 'r-old', revision_code: 'A', is_current: false },
    { id: 'r-cur', revision_code: 'B', is_current: true },
  ];
  it('pre-selects the current revision, not revisions[0]', () => {
    expect(defaultRevisionId(revs)).toBe('r-cur');
    expect(defaultRevisionId([])).toBe('');
  });
  it('drops a stale revision id from another part', () => {
    expect(resolveRevisionId(revs, 'r-from-other-part')).toBe('r-cur');
    expect(resolveRevisionId(revs, 'r-old')).toBe('r-old');
  });
});

describe('approval guard', () => {
  it('blocks future-dated drafts, allows today/past/undated', () => {
    expect(approveBlockReason(sample({ effective_date: '2027-01-01' }), '2026-12-27'))
      .toContain('future');
    expect(approveBlockReason(sample({ effective_date: '2026-12-27' }), '2026-12-27')).toBeNull();
    expect(approveBlockReason(sample({ effective_date: null }), '2026-12-27')).toBeNull();
    expect(approveBlockReason(sample({ status: 'APPROVED' }), '2026-12-27')).toContain('draft');
  });
  it('blocks the uploader approving their own draft (four-eyes)', () => {
    expect(approveBlockReason(sample({}), '2026-12-27', 'uploader-1'))
      .toContain('Four-eyes');
    expect(approveBlockReason(sample({}), '2026-12-27', 'other-qm')).toBeNull();
    expect(approveBlockReason(sample({}), '2026-12-27')).toBeNull();
  });
  it('master-photo file rules mirror backend', () => {
    expect(validateGoldenFile({ type: 'image/webp', size: 100 })).toBeNull();
    expect(validateGoldenFile({ type: 'application/pdf', size: 100 })).toContain('JPEG/PNG/WebP');
    expect(validateGoldenFile({ type: 'image/png', size: 0 })).toContain('empty');
    expect(validateGoldenFile({ type: 'image/png', size: 11 * 1024 * 1024 })).toContain('10 MB');
  });
});
