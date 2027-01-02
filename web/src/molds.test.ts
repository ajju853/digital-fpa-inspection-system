import { describe, expect, it } from 'vitest';
import {
  barWidth, fmtShots, pmAlertLabel, pmBand, statusPillClass, totalShotsLabel,
} from './molds';

describe('mold helpers (Module 5)', () => {
  it('null total_shots is UNINITIALIZED / No Data, never 0', () => {
    expect(totalShotsLabel({ total_shots: null, total_shots_state: 'UNINITIALIZED' }))
      .toBe('UNINITIALIZED — No Data');
    expect(fmtShots(null)).toBe('No Data');
    expect(totalShotsLabel({ total_shots: 0, total_shots_state: 'INITIALIZED' }))
      .toBe('0');
  });

  it('formats shots en-IN', () => {
    expect(fmtShots(100000)).toBe('1,00,000');
    expect(fmtShots(1234567)).toBe('12,34,567');
  });

  it('PM bands at 80/95/100 thresholds', () => {
    expect(pmBand(null)).toBe('muted');
    expect(pmBand(79.9)).toBe('ok');
    expect(pmBand(80)).toBe('warn');
    expect(pmBand(100)).toBe('ng');
    expect(pmAlertLabel(80)).toContain('WARN');
    expect(pmAlertLabel(95)).toBe('PLAN PM');
    expect(pmAlertLabel(100)).toBe('PM OVERDUE');
    expect(pmAlertLabel(10)).toBeNull();
  });

  it('bar width clamps and null stays null (No Data bar)', () => {
    expect(barWidth(null)).toBeNull();
    expect(barWidth(140)).toBe(100);
    expect(barWidth(-5)).toBe(0);
    expect(barWidth(42.5)).toBe(42.5);
  });

  it('status pills are semantic', () => {
    expect(statusPillClass('ACTIVE')).toBe('pill-ok');
    expect(statusPillClass('PM_DUE')).toBe('pill-ng');
    expect(statusPillClass('IN_PM')).toBe('pill-warn');
    expect(statusPillClass('RETIRED')).toBe('pill-muted');
  });
});
