import { describe, expect, it } from 'vitest';
import {
  canManageGoldenSamples, goldenStatusLabel, groupGoldenHistory,
  type GoldenSample,
} from './goldenSamples';
import type { User } from './types';

const user = (roles: string[]): User => ({
  id: 'u1', username: 'x', full_name: 'X', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions: [],
});

const sample = (over: Partial<GoldenSample>): GoldenSample => ({
  id: 's1', part_id: 'p1', part_number: 'PN-1', part_revision_id: 'r1',
  part_revision_code: 'A', view_label: 'Front', revision_number: 1,
  reference_description: null, status: 'DRAFT', is_effective: false,
  effective_date: null, content_type: 'image/png', size_bytes: 10,
  sha256: null, content_url: '/api/v1/golden-samples/s1/content',
  created_by_name: null, approved_by_name: null, approved_at: null,
  superseded_by_id: null, superseded_at: null, supersede_reason: null,
  created_at: '2026-12-26T00:00:00Z', visual_aid_only: true, ...over,
});

describe('golden sample management RBAC (UI mirror of backend)', () => {
  it('QE and QM can manage; inspector and admin cannot', () => {
    expect(canManageGoldenSamples(user(['QUALITY_ENGINEER']))).toBe(true);
    expect(canManageGoldenSamples(user(['QUALITY_MANAGER']))).toBe(true);
    expect(canManageGoldenSamples(user(['INSPECTOR']))).toBe(false);
    expect(canManageGoldenSamples(user(['ADMINISTRATOR']))).toBe(false);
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
