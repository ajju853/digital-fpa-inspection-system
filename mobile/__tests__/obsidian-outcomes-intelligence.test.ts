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
    expect(s).toContain("item.done ? 'Done' : 'Fix ›'");
    expect(s).toContain('disabled={submitBlocked}');
    expect(s).toContain('<StatusPill');
  });
  it('submit: neutral send squircle, Lock & Submit, real detail counts', () => {
    const s = read('app/submit.tsx');
    expect(s).toContain('bg={C.surfaceMuted}');
    expect(s).toContain('Lock &amp; Submit?');
    expect(s).toContain("${okCount} OK"); expect(s).toContain("${pendingCount} pending");
    expect(s).toContain('queueSubmit(draft)');
  });
  it('success: lime squircle, server status only, never defaults approved', () => {
    const s = read('app/success.tsx');
    expect(s).toContain('backgroundColor: C.primary');
    expect(s).toContain("st === 'APPROVED'");
    expect(s).not.toContain("status || 'APPROVED'");
    expect(s).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
  });
  it('rejection: red squircle/title, real reasons + NG list in why card', () => {
    const s = read('app/rejection.tsx');
    expect(s).toContain('backgroundColor: C.ng');
    expect(s).toContain('Why this status');
    // NG list arrives via params (draft is removed before navigation).
    expect(s).toContain('ngLines.map');
    expect(s).not.toContain("status || 'REJECTED'");
  });
});

describe('detail + offline', () => {
  it('detail readiness: segmented gauge, tabs, real counts, no orbital', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).not.toContain('<Ellipse');
    expect(s).toContain('CHECKPOINT VERIFICATION');
    expect(s).toContain('is_enabled !== false');
    expect(s).toContain('evidenceCount');
    expect(s).toContain('ngNotes');
    expect(s).toContain("accessibilityState={{ selected: active }}");
  });
  it('offline: amber pending banner, theme cards, inverted sync/red discard, lime Sync All', () => {
    const s = read('app/offline-drafts.tsx');
    expect(s).toContain('PENDING SYNC — NOT APPROVED');
    expect(s).toContain('Sync All Now (${pendingSync.total} pending)');
    expect(s).toContain('backgroundColor: C.card');
    expect(s).toContain('confirmDiscard(item.localId');
    expect(s).toContain('retryOutboxOp(op.id)');
  });
});

describe('intelligence screens', () => {
  it('hub: lime Live Plant Signals with real dashboard counts, dark menu rows', () => {
    const s = read('app/intelligence.tsx');
    expect(s).toContain('Live Plant Signals');
    expect(s).toContain('data.active_alerts');
    expect(s).toContain('data.escalated_alerts');
    // Guard (Inspector lock) + main render are mutually exclusive branches.
    expect(s.match(/Quality intelligence/g)).toHaveLength(2);
  });
  it('alerts: white card, black ack, amber escalation state, RBAC gate kept', () => {
    const s = read('app/alerts.tsx');
    expect(s).toContain('canAcknowledgeAlert(item, user?.permissions)');
    expect(s).toContain('accessibilityLabel="Acknowledge alert"');
    expect(s).toContain('Escalates if unacknowledged by');
    // No manual escalate endpoint exists — never render a fake one.
    expect(s).not.toMatch(/title="Escalate"|>Escalate</);
  });
  it('defect history: Pareto aggregated from rows, red bars, NG pills', () => {
    const s = read('app/defect-history.tsx');
    expect(s).toContain('TOP FAILING CHECKPOINTS');
    expect(s).toContain('rows.reduce');
    expect(s).toContain('backgroundColor: C.ng');
    expect(s).toContain('accessibilityLabel="Result NG"');
  });
  it('machine health: pills, score bar only with a real score, insufficient honest', () => {
    const s = read('app/machine-health.tsx');
    expect(s).toContain('!insufficient && item.score != null');
    expect(s).toContain('insufficient data, not classified as healthy');
    expect(s).toContain('isInsufficientData(item)');
  });
  it('production change: theme form, change-type pills, validation + review kept', () => {
    const s = read('app/production-change.tsx');
    expect(s).toContain('backgroundColor: C.card, borderRadius: 28');
    expect(s).toContain('CHANGE TYPE *');
    expect(s).toContain('validateProductionChange(input)');
    expect(s).toContain("canReview && isOpenRequirement(req)");
  });
  it('shift handover: lime hero, white Open Items, black ack, ack order kept', () => {
    const s = read('app/shift-handover.tsx');
    expect(s).toContain('backgroundColor: C.primary');
    expect(s).toContain('Open Items ({items.length})');
    expect(s).toContain('Pending Ack');
    expect(s).toContain('handoverAckState(selected, user?.id)');
    expect(s).toContain('acknowledgeHandover(selected.id, role, remarks)');
  });
});
