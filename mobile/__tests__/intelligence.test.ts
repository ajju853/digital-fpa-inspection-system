/** Pure-logic tests for Quality Intelligence helpers (no RN runtime).
 * The api module is mocked so importing intelligence.ts stays pure. */
jest.mock('../src/lib/api', () => ({ api: jest.fn() }));

import {
  alertStatusLabel, canAcknowledgeAlert, categoryMeta, componentLabel,
  handoverAckState, isAlertOverdue, isInsufficientData, scoreLabel,
  severityMeta, severityRank, sortAlertsByUrgency,
} from '../src/lib/intelligence';
import { C } from '../src/theme';

describe('severity mapping', () => {
  it('maps each severity to a distinct colour + label', () => {
    expect(severityMeta('CRITICAL')).toMatchObject({ label: 'Critical', color: C.ng, textColor: C.ngDark });
    expect(severityMeta('HIGH')).toMatchObject({ label: 'High', color: C.orange });
    expect(severityMeta('MEDIUM')).toMatchObject({ label: 'Medium', color: C.amber });
    expect(severityMeta('LOW')).toMatchObject({ label: 'Low', color: C.sky });
  });
  it('is case-insensitive and falls back for unknown/missing severity', () => {
    expect(severityMeta('high').label).toBe('High');
    expect(severityMeta('WHATEVER').label).toBe('Whatever');
    expect(severityMeta(null).label).toBe('Unknown');
    expect(severityMeta(undefined).color).toBe(C.slate);
  });
  it('ranks urgency CRITICAL > HIGH > MEDIUM > LOW > unknown', () => {
    expect(severityRank('CRITICAL')).toBeGreaterThan(severityRank('HIGH'));
    expect(severityRank('HIGH')).toBeGreaterThan(severityRank('MEDIUM'));
    expect(severityRank('MEDIUM')).toBeGreaterThan(severityRank('LOW'));
    expect(severityRank('LOW')).toBeGreaterThan(severityRank('???'));
  });
  it('sorts alerts by severity, newest first within a severity', () => {
    const rows = [
      { severity: 'LOW', created_at: '2026-12-26T10:00:00Z' },
      { severity: 'CRITICAL', created_at: '2026-12-26T08:00:00Z' },
      { severity: 'HIGH', created_at: '2026-12-26T09:00:00Z' },
      { severity: 'CRITICAL', created_at: '2026-12-26T11:00:00Z' },
    ];
    expect(sortAlertsByUrgency(rows).map((r) => r.created_at)).toEqual([
      '2026-12-26T11:00:00Z', '2026-12-26T08:00:00Z',
      '2026-12-26T09:00:00Z', '2026-12-26T10:00:00Z',
    ]);
    expect(rows[0].severity).toBe('LOW'); // input not mutated
  });
});

describe('machine-health category mapping', () => {
  it('labels every backend category', () => {
    expect(categoryMeta('EXCELLENT')).toMatchObject({ label: 'Excellent', color: C.ok });
    expect(categoryMeta('GOOD').label).toBe('Good');
    expect(categoryMeta('NEEDS_ATTENTION')).toMatchObject({ label: 'Needs attention', color: C.amber });
    expect(categoryMeta('POOR').label).toBe('Poor');
    expect(categoryMeta('CRITICAL')).toMatchObject({ label: 'Critical', color: C.ng });
    expect(categoryMeta('INSUFFICIENT_DATA')).toMatchObject({ label: 'Insufficient data', color: C.slate });
  });
  it('never presents insufficient data as a score', () => {
    expect(isInsufficientData({ score: null, category: 'INSUFFICIENT_DATA', data_sufficiency: 'INSUFFICIENT' })).toBe(true);
    expect(isInsufficientData({ score: null, category: 'GOOD', data_sufficiency: 'SUFFICIENT' })).toBe(true);
    expect(isInsufficientData({ score: 82, category: 'GOOD', data_sufficiency: 'SUFFICIENT' })).toBe(false);
    expect(scoreLabel(null)).toBe('—');
    expect(scoreLabel(undefined)).toBe('—');
    expect(scoreLabel(82.4)).toBe('82');
    expect(scoreLabel(0)).toBe('0');
  });
  it('labels known score components, prettifies unknown keys', () => {
    expect(componentLabel('rejection_rate')).toBe('Rejection rate');
    expect(componentLabel('unresolved_alerts')).toBe('Unresolved alerts');
    expect(componentLabel('some_new_metric')).toBe('Some new metric');
  });
});

describe('alert acknowledgement state', () => {
  const manage = ['quality_alerts:read', 'quality_alerts:manage'];
  const readOnly = ['quality_alerts:read'];
  it('QE/QM (manage) can ack OPEN and ESCALATED alerts only', () => {
    expect(canAcknowledgeAlert({ status: 'OPEN' }, manage)).toBe(true);
    expect(canAcknowledgeAlert({ status: 'ESCALATED' }, manage)).toBe(true);
    expect(canAcknowledgeAlert({ status: 'ACKNOWLEDGED' }, manage)).toBe(false);
    expect(canAcknowledgeAlert({ status: 'RESOLVED' }, manage)).toBe(false);
    expect(canAcknowledgeAlert({ status: 'CLOSED' }, manage)).toBe(false);
  });
  it('inspector (read-only) can never ack', () => {
    expect(canAcknowledgeAlert({ status: 'OPEN' }, readOnly)).toBe(false);
    expect(canAcknowledgeAlert({ status: 'OPEN' }, [])).toBe(false);
    expect(canAcknowledgeAlert({ status: 'OPEN' }, null)).toBe(false);
    expect(canAcknowledgeAlert({ status: 'OPEN' }, undefined)).toBe(false);
  });
  it('labels statuses and detects overdue open alerts', () => {
    expect(alertStatusLabel('ACKNOWLEDGED')).toBe('Acknowledged');
    expect(alertStatusLabel(null)).toBe('Unknown');
    const now = new Date('2026-12-26T12:00:00Z');
    expect(isAlertOverdue({ status: 'OPEN', escalation_deadline: '2026-12-26T11:00:00Z' }, now)).toBe(true);
    expect(isAlertOverdue({ status: 'OPEN', escalation_deadline: '2026-12-26T13:00:00Z' }, now)).toBe(false);
    expect(isAlertOverdue({ status: 'ACKNOWLEDGED', escalation_deadline: '2026-12-26T11:00:00Z' }, now)).toBe(false);
    expect(isAlertOverdue({ status: 'OPEN', escalation_deadline: null }, now)).toBe(false);
  });
});

describe('handover acknowledgement state', () => {
  const outAck = { ack_role: 'OUTGOING', user_id: 'u1', user_name: 'Asha', acknowledged_at: '2026-12-26T14:05:00Z' };
  const incAck = { ack_role: 'INCOMING', user_id: 'u2', user_name: 'Ravi', acknowledged_at: '2026-12-26T14:20:00Z' };

  it('fresh handover: outgoing can ack, incoming blocked until outgoing', () => {
    const s = handoverAckState({ acknowledgements: [] }, 'u1');
    expect(s.outgoing).toMatchObject({ done: false, canAck: true, blockedReason: null });
    expect(s.incoming.done).toBe(false);
    expect(s.incoming.canAck).toBe(false);
    expect(s.incoming.blockedReason).toMatch(/outgoing/i);
    expect(s.complete).toBe(false);
  });
  it('after outgoing: a different user can ack incoming', () => {
    const s = handoverAckState({ acknowledgements: [outAck] }, 'u2');
    expect(s.outgoing).toMatchObject({ done: true, canAck: false, by: 'Asha' });
    expect(s.incoming).toMatchObject({ done: false, canAck: true, blockedReason: null });
  });
  it('after outgoing: same user cannot ack incoming (separation of duties)', () => {
    const s = handoverAckState({ acknowledgements: [outAck] }, 'u1');
    expect(s.incoming.canAck).toBe(false);
    expect(s.incoming.blockedReason).toMatch(/different user/i);
  });
  it('both acknowledged: complete, no button enabled', () => {
    const s = handoverAckState({ acknowledgements: [outAck, incAck] }, 'u3');
    expect(s.complete).toBe(true);
    expect(s.outgoing.canAck).toBe(false);
    expect(s.incoming).toMatchObject({ done: true, canAck: false, by: 'Ravi' });
  });
  it('tolerates missing acknowledgements / unknown current user', () => {
    expect(handoverAckState({ acknowledgements: undefined as any }).outgoing.canAck).toBe(true);
    const s = handoverAckState({ acknowledgements: [outAck] }, null);
    expect(s.incoming.canAck).toBe(true); // backend still enforces same-user rule
  });
});
