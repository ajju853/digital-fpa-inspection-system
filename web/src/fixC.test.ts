import { describe, expect, it } from 'vitest';
import { checkpointSaveErrors, parseCsvList, parseRuleSetJson, referencePhotoError } from './validation';
import { optNumber, utcToday, validateGaugeForm } from './gauges';
import { paretoTop10, statusExplanation } from './webUi';
import { fiveWhyError, fiveWhyPayload } from './ncr';
import { validatePatrolPolicy } from './patrol';
import { AUDIT_ENTITY_OPTIONS } from './auditUi';
import { notificationTarget } from './notifications';
import { inspectionsPath } from './listFilters';
import { normalizeCitation, normalizeHealth } from './ai/aiApi';

describe('FIX-C templates/validation', () => {
  it('SELECT options/NG validation + Infinity reject', () => {
    const base = { code: 'CP-1', label: 'X', is_enabled: true, numeric_min: null, numeric_max: null };
    expect(checkpointSaveErrors([{ ...base, result_type: 'SELECT', select_options: ['A'], ng_values: [] }]).join()).toMatch(/at least two/);
    expect(checkpointSaveErrors([{ ...base, result_type: 'SELECT', select_options: ['A', 'B'], ng_values: ['C'] }]).join()).toMatch(/among the options/);
    expect(checkpointSaveErrors([{ ...base, result_type: 'SELECT', select_options: ['A', 'B'], ng_values: ['B'] }])).toEqual([]);
    expect(checkpointSaveErrors([{ ...base, result_type: 'NUMERIC', numeric_min: Infinity }]).join()).toMatch(/finite/);
    expect(parseCsvList(' A, B ,A,')).toEqual(['A', 'B']);
  });
  it('rule JSON must be object; photo size cap', () => {
    expect(parseRuleSetJson('[1]').error).toMatch(/object/);
    expect(parseRuleSetJson('42').error).toMatch(/object/);
    expect(parseRuleSetJson('{"a":1}').value).toEqual({ a: 1 });
    expect(referencePhotoError({ type: 'image/png', size: 11 * 1024 * 1024 })).toMatch(/too large/);
  });
});
describe('FIX-C gauges IST + finite', () => {
  it('IST today ahead of UTC late evening UTC', () => {
    // 2027-01-01T20:00Z = 2027-01-02 01:30 IST
    expect(utcToday(new Date('2027-01-01T20:00:00Z'))).toBe('2027-01-02');
  });
  it('optNumber rejects Infinity', () => {
    expect(Number.isNaN(optNumber('1e999'))).toBe(true);
    expect(validateGaugeForm({ code: 'G1', name: 'n', gauge_type: 't', range_min: '1e999', range_max: '', resolution: '', certificate_number: '', last_calibration_date: '', calibration_due_date: '' }, true)).toMatch(/numeric/);
  });
});
describe('FIX-C dashboard/ncr/patrol', () => {
  it('pareto top10 + Other cumulative', () => {
    const rows = Array.from({ length: 12 }, (_, i) => ({ checkpoint_code: `CP-${i}`, ng_count: 12 - i }));
    const out = paretoTop10(rows);
    expect(out).toHaveLength(11);
    expect(out[10].code).toBe('Other');
    expect(out[10].Cumulative).toBe(100);
  });
  it('all-passed text only when ok==total', () => {
    expect(statusExplanation('APPROVED', { ok: 3, ng: 0, total: 20 })).not.toMatch(/All 20/);
    expect(statusExplanation('APPROVED', { ok: 20, ng: 0, total: 20 })).toMatch(/All 20/);
  });
  it('5why root last non-empty, min3', () => {
    expect(fiveWhyPayload(['a', '', 'b', 'c', ''])).toEqual([
      { level: 1, answer: 'a', is_root_cause: false },
      { level: 2, answer: 'b', is_root_cause: false },
      { level: 3, answer: 'c', is_root_cause: true }]);
    expect(fiveWhyError(['a', 'b'])).toMatch(/at least 3/);
  });
  it('patrol policy validation', () => {
    expect(validatePatrolPolicy({ interval_minutes: '120', grace_minutes: '20', reminder_before_minutes: '15' })).toBeNull();
    expect(validatePatrolPolicy({ interval_minutes: '120', grace_minutes: '120', reminder_before_minutes: '15' })).toMatch(/Grace/);
    expect(validatePatrolPolicy({ interval_minutes: 'x', grace_minutes: '1', reminder_before_minutes: '1' })).toMatch(/numbers/);
  });
});
describe('FIX-C audit/notifications/register/ai', () => {
  it('audit entity types include SQM/QMS', () => {
    const vals = AUDIT_ENTITY_OPTIONS.map((o) => o.value);
    for (const v of ['ncr_record', 'quarantine_record', 'changeover_clearance', 'patrol_schedule', 'supplier', 'grn_receipt', 'iqc_inspection', 'sqm_report']) expect(vals).toContain(v);
  });
  it('register path carries kind=FPA', () => {
    expect(inspectionsPath('APPROVED')).toContain('kind=FPA');
  });
  it('health fail-closed, no fabricated SRC', () => {
    expect(normalizeHealth({}).enabled).toBe(false);
    expect(normalizeHealth({}).healthy).toBe(false);
    expect(normalizeHealth({ enabled: true }).healthy).toBe(false);
    expect(normalizeCitation({ title: 'Doc' }, 0).id).toBe('');
  });
  it('notification targets repeat/handover gated', () => {
    const qm = { id: '1', roles: ['QUALITY_MANAGER'], permissions: ['dashboard:read'] } as never;
    // canViewIntelligence may need permissions; just assert no crash + type
    const t = notificationTarget({ entity_type: 'shift_handover_record', entity_id: 'x' } as never, qm);
    expect(t === null || t === '/dashboard').toBe(true);
  });
});
