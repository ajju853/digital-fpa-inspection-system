import { describe, expect, it } from 'vitest';
import {
  RepeatDefectWarning, WarningScope, changeOutcomeMessage, primaryScope,
  requirementPill, requirementStatusLabel, resolutionLabel,
  validateProductionChange, warningHeadline,
} from './fpaTriggers';

function scope(ngCount: number, isRepeat = false): WarningScope {
  return {
    inspections_considered: 5,
    has_previous_ng: ngCount > 0,
    repeat_checkpoint_count: isRepeat ? 1 : 0,
    checkpoints: ngCount ? [{
      checkpoint_id: 'cp-1', checkpoint_code: 'CP-01', label: 'Checkpoint CP-01',
      ng_count: ngCount, is_repeat: isRepeat, consecutive_ng: ngCount,
      frequency: 0.6, last_ng_at: '2026-12-25T10:00:00Z',
      last_inspector_name: 'Demo Inspector', last_remark: 'flash',
      latest_inspection_status: 'UNDER_REVIEW', alert_status: null,
      resolution_state: 'UNDER_REVIEW',
    }] : [],
    last_inspections: [],
  };
}

function warning(overrides: Partial<RepeatDefectWarning>): RepeatDefectWarning {
  return {
    machine_id: 'm-1', machine_code: 'MLD-01', part_number: null,
    warning_only: true, blocking: false, has_warning: false,
    window_hours: 168, min_repeat_count: 2, lookback_inspections: 5,
    config_is_demo: true, machine_history: scope(0),
    machine_part_history: null, part_history: null,
    ...overrides,
  };
}

describe('repeat-defect warning helpers', () => {
  it('empty history headline is a calm no-warning state', () => {
    expect(warningHeadline(warning({}))).toBe('No previous NG in the warning window');
    expect(warningHeadline(null)).toBe('No previous NG in the warning window');
  });

  it('machine+part scope leads when a part is selected', () => {
    const w = warning({
      machine_history: scope(4),
      machine_part_history: scope(2, true),
    });
    expect(primaryScope(w)?.checkpoints[0].ng_count).toBe(2);
    expect(warningHeadline(w)).toContain('1 repeat');
  });

  it('resolution labels', () => {
    expect(resolutionLabel('UNRESOLVED')).toBe('Unresolved alert');
    expect(resolutionLabel('RESOLVED')).toBe('Resolved');
    expect(resolutionLabel(undefined)).toBe('Recorded');
  });
});

describe('production change helpers', () => {
  const valid = {
    client_event_id: 'evt-1', machine_id: 'm-1',
    change_types: ['MOULD' as const], previous_mould: 'A', new_mould: 'B',
    reason: 'planned change',
  };

  it('validates completeness and identical values', () => {
    expect(validateProductionChange(valid)).toEqual({});
    expect(validateProductionChange({ change_types: [] }).machine_id).toBeTruthy();
    expect(validateProductionChange({ ...valid, new_mould: 'a' }).new_mould)
      .toContain('same as previous');
    expect(validateProductionChange({ ...valid, reason: ' ' }).reason).toBeTruthy();
  });

  it('requirement pill + label', () => {
    expect(requirementPill('PENDING')).toBe('pill-warn');
    expect(requirementPill('FULFILLED')).toBe('pill-ok');
    expect(requirementStatusLabel('WAIVED')).toBe('Waived by QE');
  });

  it('outcome copy explains duplicate / disabled trigger without claiming approval', () => {
    const base = {
      id: 'e-1', machine_code: 'MLD-01', part_number: null,
      change_types: ['SHIFT'], fpa_required: false, duplicate: false,
      evaluation: { outcome: 'NO_ENABLED_TRIGGER' }, requirement: null,
    };
    expect(changeOutcomeMessage(base)).toContain('defaults off');
    expect(changeOutcomeMessage({ ...base, duplicate: true }))
      .toContain('already recorded');
  });
});

describe('Phase 1 validity + release gate helpers', () => {
  it('PROCESS is a change type requiring a new process value', async () => {
    const { CHANGE_TYPES, validateProductionChange: validate } =
      await import('./fpaTriggers');
    expect(CHANGE_TYPES).toContain('PROCESS');
    expect(validate({
      machine_id: 'm-1', change_types: ['PROCESS'],
      previous_process: 'P1', new_process: 'p1', reason: 'r',
    }).new_process).toContain('same as previous');
    expect(validate({
      machine_id: 'm-1', change_types: ['PROCESS'],
      previous_process: 'P1', new_process: 'P2', reason: 'r',
    })).toEqual({});
  });

  it('release gate labels and pills', async () => {
    const { releaseGateLabel, releaseGatePill } = await import('./fpaTriggers');
    expect(releaseGateLabel('VALID')).toBe('FPA valid');
    expect(releaseGateLabel('EXPIRING_SOON')).toBe('FPA expiring soon');
    expect(releaseGateLabel('EXPIRED')).toBe('FPA expired');
    expect(releaseGateLabel('FPA_REQUIRED')).toBe('FPA required');
    expect(releaseGateLabel('QUARANTINED')).toBe('Quarantined');
    expect(releaseGateLabel('CHANGEOVER_OPEN')).toBe('Changeover open');
    expect(releaseGatePill('VALID')).toBe('pill-ok');
    expect(releaseGatePill('EXPIRED')).toBe('pill-ng');
    expect(releaseGatePill('EXPIRING_SOON')).toBe('pill-warn');
  });
});
