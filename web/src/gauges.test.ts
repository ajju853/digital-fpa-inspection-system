import { describe, expect, it } from 'vitest';
import {
  dueLabel, expiryPillClass, isDueSoon, optNumber, rangeLabel, statusPillClass,
  validateCertificateFile, validateGaugeForm, validateRenewForm, type Gauge,
} from './gauges';
import { canViewGauges } from './permissions';
import type { User } from './types';

const gauge = (over: Partial<Gauge>): Gauge => ({
  id: 'g1', code: 'MIC-001', name: 'Micrometer', gauge_type: 'Micrometer',
  serial_number: 'SN-1', range_min: 0, range_max: 25, range_unit: 'mm',
  resolution: 0.001, resolution_unit: 'mm', certificate_number: 'CERT-1',
  last_calibration_date: '2026-01-01', calibration_due_date: '2027-01-01',
  calibration_status: 'VALID', days_until_due: 30, is_active: true,
  usable: true, notes: null, version: 1, ...over,
});
const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

describe('gauge helpers', () => {
  it('due label covers overdue / today / future / none', () => {
    expect(dueLabel(gauge({ days_until_due: -5 }))).toContain('5d overdue');
    expect(dueLabel(gauge({ days_until_due: 0 }))).toContain('due today');
    expect(dueLabel(gauge({ days_until_due: 30 }))).toContain('in 30d');
    expect(dueLabel(gauge({ calibration_due_date: null, days_until_due: null }))).toBe('—');
  });
  it('range + status pill mapping', () => {
    expect(rangeLabel(gauge({}))).toBe('0–25 mm');
    expect(statusPillClass('VALID')).toBe('pill-ok');
    expect(statusPillClass('EXPIRED')).toBe('pill-ng');
    expect(statusPillClass('INACTIVE')).toBe('pill-muted');
  });
  it('optNumber parses optional numerics', () => {
    expect(optNumber('')).toBeNull();
    expect(optNumber(' 12.5 ')).toBe(12.5);
    expect(Number.isNaN(optNumber('abc'))).toBe(true);
  });
  it('form validation: required, range, resolution, initial calibration', () => {
    const ok = {
      code: 'MIC-002', name: 'Mic', gauge_type: 'Micrometer',
      range_min: '0', range_max: '25', resolution: '0.001',
      certificate_number: 'C1', last_calibration_date: '2026-01-01',
      calibration_due_date: '2027-01-01',
    };
    expect(validateGaugeForm(ok, true)).toBeNull();
    expect(validateGaugeForm({ ...ok, code: '' }, true)).toContain('code');
    expect(validateGaugeForm({ ...ok, range_min: '30' }, true)).toContain('Range min');
    expect(validateGaugeForm({ ...ok, resolution: '0' }, true)).toContain('Resolution');
    expect(validateGaugeForm({ ...ok, calibration_due_date: '' }, true))
      .toContain('Initial calibration');
    expect(validateGaugeForm({ ...ok, calibration_due_date: '2025-01-01' }, true))
      .toContain('due date');
  });
});

describe('canViewGauges', () => {
  it('QE/QM/Admin see the page; inspector-only does not (mobile instead)', () => {
    expect(canViewGauges(mk(['QUALITY_MANAGER'], ['gauges:read', 'gauges:manage']))).toBe(true);
    expect(canViewGauges(mk(['QUALITY_ENGINEER'], ['gauges:read']))).toBe(true);
    expect(canViewGauges(mk(['ADMINISTRATOR'], []))).toBe(true);
    expect(canViewGauges(mk(['INSPECTOR'], ['gauges:read']))).toBe(false);
    expect(canViewGauges(null)).toBe(false);
  });
});

describe('expiry states', () => {
  it('due-soon only for VALID inside the window', () => {
    expect(isDueSoon(gauge({ days_until_due: 0 }), 30)).toBe(true);
    expect(isDueSoon(gauge({ days_until_due: 30 }), 30)).toBe(true);
    expect(isDueSoon(gauge({ days_until_due: 31 }), 30)).toBe(false);
    expect(isDueSoon(gauge({ calibration_status: 'EXPIRED', days_until_due: -1 }), 30)).toBe(false);
    expect(isDueSoon(gauge({ days_until_due: null }), 30)).toBe(false);
    expect(expiryPillClass(gauge({ days_until_due: 5 }), 30)).toBe('pill-warn');
    expect(expiryPillClass(gauge({ days_until_due: 90 }), 30)).toBe('pill-ok');
    expect(expiryPillClass(gauge({ calibration_status: 'EXPIRED' }), 30)).toBe('pill-ng');
  });
  it('renew validation: required, future calibration, due before calibration', () => {
    const ok = { certificate_number: 'C2', calibration_date: '2026-12-01', due_date: '2027-12-01' };
    expect(validateRenewForm(ok, '2026-12-27')).toBeNull();
    expect(validateRenewForm({ ...ok, certificate_number: ' ' }, '2026-12-27')).toContain('required');
    expect(validateRenewForm({ ...ok, calibration_date: '2026-12-28' }, '2026-12-27')).toContain('future');
    expect(validateRenewForm({ ...ok, due_date: '2026-11-01' }, '2026-12-27')).toContain('on/after');
  });
  it('certificate file rules mirror backend', () => {
    expect(validateCertificateFile({ type: 'application/pdf', size: 100 })).toBeNull();
    expect(validateCertificateFile({ type: 'image/gif', size: 100 })).toContain('PDF/JPEG/PNG');
    expect(validateCertificateFile({ type: 'image/png', size: 0 })).toContain('empty');
    expect(validateCertificateFile({ type: 'image/png', size: 11 * 1024 * 1024 })).toContain('10 MB');
  });
  it('agency without initial calibration and future calibration are rejected', () => {
    const base = {
      code: 'MIC-003', name: 'Mic', gauge_type: 'Micrometer', range_min: '',
      range_max: '', resolution: '', certificate_number: '',
      last_calibration_date: '', calibration_due_date: '', calibrated_by: 'Lab',
    };
    expect(validateGaugeForm(base, true, '2026-12-27')).toContain('Calibrated-by');
    expect(validateGaugeForm({
      ...base, certificate_number: 'C1', last_calibration_date: '2027-01-01',
      calibration_due_date: '2028-01-01',
    }, true, '2026-12-27')).toContain('future');
  });
});
