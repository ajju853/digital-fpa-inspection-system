/** Gauge Calibration Tracker mobile logic: expired blocking message,
 * usability, checkpoint gauge requirement, approved-type ordering. */
import {
  CALIBRATION_EXPIRED_MESSAGE, Gauge, checkpointNeedsGauge,
  gaugeBlockMessage, gaugeStatusLabel, gaugesForCheckpoint, isGaugeUsable,
} from '../src/lib/gauges';
import { missingItems } from '../src/lib/completeness';

const gauge = (over: Partial<Gauge>): Gauge => ({
  id: 'g1', code: 'G-001', name: 'Micrometer', gauge_type: 'Micrometer',
  calibration_status: 'VALID', is_active: true, usable: true,
  calibration_due_date: '2027-01-01', ...over,
});

describe('gauge usability + blocking messages', () => {
  it('valid gauge is usable with no block message', () => {
    expect(isGaugeUsable(gauge({}))).toBe(true);
    expect(gaugeBlockMessage(gauge({}))).toBeNull();
  });
  it('expired gauge blocks with the exact server message', () => {
    const g = gauge({ calibration_status: 'EXPIRED', usable: false });
    expect(isGaugeUsable(g)).toBe(false);
    expect(gaugeBlockMessage(g)).toBe(
      'Calibration Expired — This gauge cannot be used for this inspection.');
    expect(CALIBRATION_EXPIRED_MESSAGE).toBe(gaugeBlockMessage(g));
  });
  it('inactive and uncalibrated gauges block', () => {
    expect(gaugeBlockMessage(gauge({ calibration_status: 'INACTIVE', is_active: false })))
      .toContain('inactive');
    expect(gaugeBlockMessage(gauge({ calibration_status: 'NO_CALIBRATION' })))
      .toContain('no calibration record');
    expect(isGaugeUsable(null)).toBe(false);
  });
  it('status label carries the due date', () => {
    expect(gaugeStatusLabel(gauge({}))).toContain('2027-01-01');
    expect(gaugeStatusLabel(gauge({ calibration_status: 'EXPIRED' }))).toContain('Expired');
  });
});

describe('checkpoint gauge requirement', () => {
  const cp = { snapshot: { config: { gauge_required: true, gauge_types: ['Micrometer'] } } };
  it('reads gauge_required from the frozen snapshot config', () => {
    expect(checkpointNeedsGauge(cp)).toBe(true);
    expect(checkpointNeedsGauge({ snapshot: { config: {} } })).toBe(false);
    expect(checkpointNeedsGauge({})).toBe(false);
  });
  it('orders approved usable gauges before blocked / unapproved ones', () => {
    const expired = gauge({ id: 'g2', code: 'G-002', calibration_status: 'EXPIRED', usable: false });
    const caliper = gauge({ id: 'g3', code: 'G-003', gauge_type: 'Vernier Caliper' });
    const valid = gauge({ id: 'g4', code: 'G-004' });
    const ordered = gaugesForCheckpoint([caliper, expired, valid], cp);
    expect(ordered.map((g) => g.id)).toEqual(['g4', 'g2', 'g3']);
  });
  it('completeness flags a gauge-required result without a gauge', () => {
    const draft: any = {
      machine: {}, part: {}, revision: {}, batchLot: 'L1',
      barcodes: [
        { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
        { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
        { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
      ],
      checkpoints: [{ checkpoint_id: 'c1', code: 'CP-01', is_enabled: true,
                      is_required: true, snapshot: { config: { gauge_required: true } } }],
      results: { c1: { checkpoint_id: 'c1', result_value: null, numeric_value: 12.5 } },
      gradeId: 'grade-a', photoUris: [{ uri: 'x' }], serverId: 'insp1',
    };
    expect(missingItems(draft).join(' ')).toContain('Calibrated gauge required');
    draft.results.c1.gauge_id = 'g1';
    expect(missingItems(draft).join(' ')).not.toContain('Calibrated gauge required');
  });
});
