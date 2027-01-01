/**
 * Obsidian & Acid-Lime outcomes/intelligence screens: composition uses
 * C tokens (lime = C.primary) and every count is derived from real
 * draft/API data — no invented figures, no fake actions.
 */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

describe('outcomes screens', () => {
  it('summary: lime stats hero + white checklist Done/Check from draft state', () => {
    const s = read('app/summary.tsx');
    expect(s).toContain('backgroundColor: C.primary');
    // Check pill became tappable Fix › (2026-12-28 summary polish).
    expect(s).toContain("item.done ? t('common.done') : t('summary.fix')");
    expect(s).toContain('disabled={submitBlocked}');
    expect(s).toContain('<StatusPill');
  });
  it('submit: neutral send squircle, Lock & Submit, real detail counts', () => {
    const s = read('app/submit.tsx');
    expect(s).toContain('bg={C.surfaceMuted}');
    expect(s).toContain("t('submit.lockSubmit')");
    expect(s).toContain("t('submit.checkpointsValue', { ok: okCount, ng: ng.length");
    expect(s).toContain("t('submit.pendingSuffix', { count: pendingCount })");
    expect(s).toContain('queueSubmit(draft)');
  });
  it('success: lime squircle, server status only, never defaults approved', () => {
    const s = read('app/success.tsx');
    expect(s).toContain(
      'backgroundColor: approved ? C.primary : C.amber');
    expect(s).toContain("name={approved ? 'check' : 'clock'}");
    expect(s).toContain("st === 'APPROVED'");
    expect(s).not.toContain("status || 'APPROVED'");
    expect(s).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
  });
  it('rejection: red squircle/title, real reasons + NG list in why card', () => {
    const s = read('app/rejection.tsx');
    expect(s).toContain('backgroundColor: C.ng');
    expect(s).toContain("t('rejection.whyStatus')");
    // NG list arrives via params (draft is removed before navigation).
    expect(s).toContain('ngLines.map');
    expect(s).not.toContain("status || 'REJECTED'");
  });
});

describe('detail + offline', () => {
  it('detail readiness: segmented gauge, tabs, real counts, no orbital', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).not.toContain('<Ellipse');
    expect(s).toContain("t('detail.checkpointVerification')");
    expect(s).toContain('is_enabled !== false');
    expect(s).toContain('evidenceCount');
    expect(s).toContain('ngNotes');
    expect(s).toContain("accessibilityState={{ selected: active }}");
  });
  it('offline: amber pending banner, theme cards, inverted sync/red discard, lime Sync All', () => {
    const s = read('app/offline-drafts.tsx');
    expect(s).toContain("t('offline.heroPending')");
    expect(s).toContain("t('offline.syncAllA11y', { count: pendingSync.total })");
    expect(s).toContain('backgroundColor: C.card');
    expect(s).toContain('confirmDiscard(item.localId');
    expect(s).toContain('retryOutboxOp(op.id)');
  });
});

describe('intelligence screens', () => {
  it('hub: lime Live Plant Signals with real dashboard counts, dark menu rows', () => {
    const s = read('app/intelligence.tsx');
    expect(s).toContain("t('intel.liveSignals')");
    expect(s).toContain('data.active_alerts');
    expect(s).toContain('data.escalated_alerts');
    // Guard (Inspector lock) + main render are mutually exclusive branches.
    expect(s.match(/t\('intel\.title'\)/g)).toHaveLength(2); // Quality intelligence
  });
  it('alerts: white card, black ack, amber escalation state, RBAC gate kept', () => {
    const s = read('app/alerts.tsx');
    expect(s).toContain('canAcknowledgeAlert(item, user?.permissions)');
    expect(s).toContain("accessibilityLabel={t('alerts.acknowledgeA11y')}");
    expect(s).toContain("t('alerts.escalatesBy', { date: formatDateTime(item.escalation_deadline) })");
    // No manual escalate endpoint exists — never render a fake one.
    expect(s).not.toMatch(/title="Escalate"|>Escalate</);
  });
  it('defect history: Pareto aggregated from rows, red bars, NG pills', () => {
    const s = read('app/defect-history.tsx');
    expect(s).toContain("t('defectHistory.topFailing')");
    expect(s).toContain('rows.reduce');
    expect(s).toContain('backgroundColor: C.ng');
    expect(s).toContain("accessibilityLabel={t('defectHistory.resultNgA11y')}");
  });
  it('machine health: pills, score bar only with a real score, insufficient honest', () => {
    const s = read('app/machine-health.tsx');
    expect(s).toContain('!insufficient && item.score != null');
    expect(s).toContain("t('health.insufficientLine',");
    expect(s).toContain('isInsufficientData(item)');
  });
  it('production change: theme form, change-type pills, validation + review kept', () => {
    const s = read('app/production-change.tsx');
    expect(s).toContain('backgroundColor: C.card, borderRadius: 28');
    expect(s).toContain("t('prodChange.changeTypeHeading')");
    expect(s).toContain('validateProductionChange(input)');
    expect(s).toContain("canReview && isOpenRequirement(req)");
  });
  it('shift handover: lime hero, white Open Items, black ack, ack order kept', () => {
    const s = read('app/shift-handover.tsx');
    expect(s).toContain('backgroundColor: C.primary');
    expect(s).toContain("t('handover.openItems', { count: items.length })");
    expect(s).toContain("t('handover.pendingAck')");
    expect(s).toContain('handoverAckState(selected, user?.id)');
    expect(s).toContain('acknowledgeHandover(selected.id, role, remarks)');
  });
});
