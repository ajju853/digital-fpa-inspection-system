/**
 * Repeat-defect warning panel logic + production-change form logic.
 * Pure helpers only — no RN runtime, no network.
 * The api module is mocked so importing fpaTriggers.ts stays pure.
 */
jest.mock('../src/lib/api', () => ({ api: jest.fn() }));
import {
  FpaRequirement, PreviousNgCheckpoint, RepeatDefectWarning, WarningScope,
  changeOutcomeMessage, isOpenRequirement, primaryScope, repeatBadge,
  requirementStatusLabel, resolutionLabel, sortRequirements,
  summarizeWarning, validateProductionChange,
} from '../src/lib/fpaTriggers';

function checkpoint(overrides: Partial<PreviousNgCheckpoint>): PreviousNgCheckpoint {
  return {
    checkpoint_id: 'cp-1', checkpoint_code: 'CP-01', label: 'Checkpoint CP-01',
    ng_count: 1, is_repeat: false, consecutive_ng: 1, frequency: 0.2,
    last_ng_at: '2026-12-25T10:00:00Z', last_inspector_name: 'Demo Inspector',
    last_remark: 'flash', latest_inspection_status: 'UNDER_REVIEW',
    alert_status: null, resolution_state: 'UNDER_REVIEW', occurrences: [],
    ...overrides,
  };
}

function scope(checkpoints: PreviousNgCheckpoint[]): WarningScope {
  return {
    inspections_considered: 5,
    has_previous_ng: checkpoints.length > 0,
    repeat_checkpoint_count: checkpoints.filter((c) => c.is_repeat).length,
    checkpoints,
    last_inspections: [],
  };
}

function warning(overrides: Partial<RepeatDefectWarning>): RepeatDefectWarning {
  return {
    machine_id: 'm-1', machine_code: 'MLD-01', machine_name: 'Machine 1',
    part_id: null, part_number: null, warning_only: true, blocking: false,
    has_warning: false, window_hours: 168, min_repeat_count: 2,
    lookback_inspections: 5, config_is_demo: true,
    machine_history: scope([]), machine_part_history: null, part_history: null,
    ...overrides,
  };
}

describe('repeat-defect warning panel logic', () => {
  it('empty history is a calm no-warning state', () => {
    const summary = summarizeWarning(warning({}));
    expect(summary.hasWarning).toBe(false);
    expect(summary.rows).toEqual([]);
    expect(summarizeWarning(null).hasWarning).toBe(false);
    expect(summarizeWarning(undefined).hasWarning).toBe(false);
  });

  it('leads with machine+part scope when a part is selected', () => {
    const w = warning({
      part_id: 'p-1',
      machine_history: scope([checkpoint({ checkpoint_code: 'CP-01', ng_count: 4 })]),
      machine_part_history: scope([checkpoint({ checkpoint_code: 'CP-02', ng_count: 2, is_repeat: true })]),
    });
    expect(primaryScope(w)?.checkpoints[0].checkpoint_code).toBe('CP-02');
    const summary = summarizeWarning(w);
    expect(summary.hasWarning).toBe(true);
    expect(summary.headline).toContain('1 checkpoint NG before');
    expect(summary.headline).toContain('1 repeat');
  });

  it('sorts repeats first, then by NG count, and caps rows', () => {
    const w = warning({
      machine_history: scope([
        checkpoint({ checkpoint_id: 'a', checkpoint_code: 'CP-01', ng_count: 5 }),
        checkpoint({ checkpoint_id: 'b', checkpoint_code: 'CP-02', ng_count: 2, is_repeat: true }),
        checkpoint({ checkpoint_id: 'c', checkpoint_code: 'CP-03', ng_count: 3, is_repeat: true }),
      ]),
    });
    expect(summarizeWarning(w).rows.map((r) => r.checkpoint_code))
      .toEqual(['CP-03', 'CP-02', 'CP-01']);
    expect(summarizeWarning(w, 2).rows).toHaveLength(2);
  });

  it('badges and resolution labels are explicit', () => {
    expect(repeatBadge({ ng_count: 3, is_repeat: true, consecutive_ng: 3 }))
      .toBe('3× NG · 3 in a row');
    expect(repeatBadge({ ng_count: 2, is_repeat: true, consecutive_ng: 1 }))
      .toBe('2× NG · repeat');
    expect(repeatBadge({ ng_count: 1, is_repeat: false, consecutive_ng: 1 }))
      .toBe('1× NG');
    expect(resolutionLabel('UNRESOLVED')).toBe('Unresolved alert');
    expect(resolutionLabel('UNDER_REVIEW')).toBe('Under review');
    expect(resolutionLabel('RESOLVED')).toBe('Resolved');
    expect(resolutionLabel(null)).toBe('Recorded');
  });
});

describe('production change form logic', () => {
  const valid = {
    client_event_id: 'evt-1', machine_id: 'm-1',
    change_types: ['MOULD' as const], previous_mould: 'A', new_mould: 'B',
    reason: 'planned change',
  };

  it('accepts a complete mould change', () => {
    expect(validateProductionChange(valid)).toEqual({});
  });

  it('requires machine, a change type, new value and reason', () => {
    const errors = validateProductionChange({ change_types: [] });
    expect(errors.machine_id).toBeTruthy();
    expect(errors.change_types).toBeTruthy();
    expect(errors.reason).toBeTruthy();
    expect(validateProductionChange({ ...valid, new_mould: ' ' }).new_mould)
      .toBeTruthy();
    expect(validateProductionChange({ ...valid, reason: '' }).reason)
      .toBeTruthy();
  });

  it('identical previous/new is not a change (case-insensitive)', () => {
    expect(validateProductionChange({ ...valid, new_mould: 'a' }).new_mould)
      .toContain('same as previous');
  });

  it('validates every selected change type', () => {
    const errors = validateProductionChange({
      ...valid, change_types: ['MOULD', 'MATERIAL', 'SHIFT'],
      new_material: '', new_shift: 'Shift B',
    });
    expect(errors.new_material).toBeTruthy();
    expect(errors.new_shift).toBeUndefined();
  });

  it('outcome copy never claims approval and explains duplicates', () => {
    const base = {
      id: 'e-1', machine_code: 'MLD-01', part_number: 'P-1',
      change_types: ['MOULD'], fpa_required: true, duplicate: false,
      evaluation: {}, requirement: null,
    };
    expect(changeOutcomeMessage({ ...base, duplicate: true }))
      .toContain('already recorded');
    expect(changeOutcomeMessage({
      ...base,
      requirement: { id: 'r-1' } as FpaRequirement,
    })).toContain('pending requirement was created');
    expect(changeOutcomeMessage({
      ...base, fpa_required: false,
      evaluation: { outcome: 'NO_ENABLED_TRIGGER' },
    })).toContain('defaults off');
    expect(changeOutcomeMessage({
      ...base, evaluation: { outcome: 'PENDING_REQUIREMENT_ALREADY_OPEN' },
    })).toContain('already pending');
  });

  it('requirement labels, openness and ordering', () => {
    expect(requirementStatusLabel('PENDING')).toBe('FPA pending');
    expect(requirementStatusLabel('WAIVED')).toBe('Waived by QE');
    expect(isOpenRequirement({ status: 'CONFIRMED' })).toBe(true);
    expect(isOpenRequirement({ status: 'FULFILLED' })).toBe(false);
    const rows = [
      { status: 'FULFILLED', created_at: '2026-12-26T10:00:00Z' },
      { status: 'PENDING', created_at: '2026-12-25T10:00:00Z' },
      { status: 'PENDING', created_at: '2026-12-26T09:00:00Z' },
    ];
    expect(sortRequirements(rows).map((r) => r.created_at)).toEqual([
      '2026-12-26T09:00:00Z', '2026-12-25T10:00:00Z', '2026-12-26T10:00:00Z',
    ]);
  });
});

describe('Phase 1 validity + release gate (mobile)', () => {
  it('PROCESS change type validates new process value', () => {
    const { CHANGE_TYPES, validateProductionChange } =
      require('../src/lib/fpaTriggers');
    expect(CHANGE_TYPES).toContain('PROCESS');
    expect(validateProductionChange({
      machine_id: 'm-1', change_types: ['PROCESS'],
      previous_process: 'P1', new_process: 'p1', reason: 'r',
    }).new_process).toContain('same as previous');
    expect(validateProductionChange({
      machine_id: 'm-1', change_types: ['PROCESS'],
      previous_process: 'P1', new_process: 'P2', reason: 'r',
    })).toEqual({});
  });

  it('release gate badge copy', () => {
    const { releaseGateBadgeText, releaseGateLabel } =
      require('../src/lib/fpaTriggers');
    expect(releaseGateLabel('FPA_REQUIRED')).toBe('FPA required');
    expect(releaseGateBadgeText({
      state: 'VALID', minutes_remaining: 605,
    })).toBe('FPA valid · 10h left');
    expect(releaseGateBadgeText({
      state: 'EXPIRING_SOON', minutes_remaining: 30,
    })).toBe('FPA expiring soon · 30m left');
    expect(releaseGateBadgeText({
      state: 'EXPIRED', minutes_remaining: -5,
    })).toBe('FPA expired');
    expect(releaseGateBadgeText(null)).toBe('');
  });
});
