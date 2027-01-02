/**
 * FIX agent D regression tests: mobile UI High/Medium batch.
 * Behavioral tests for pure helpers + source assertions for screen
 * wiring that cannot render without an RN runtime.
 */
jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  refreshAccessToken: jest.fn(async () => false),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { iqcQueue: 'fpa_iqc_queue_v1', ncrQueue: 'fpa_ncr_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  currentWipeEpoch: jest.fn(() => 0),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import * as fs from 'fs';
import * as path from 'path';
import { currentRevision } from '../src/lib/parts';
import { iqcQtysValid } from '../src/lib/sqm';
import { containmentQtyLabel } from '../src/lib/containment';
import {
  pendingSyncMessage, pendingSyncSummary,
} from '../src/lib/pendingSync';
import {
  enqueue, markFailed, resetNetworkFailedOps, OutboxOp,
} from '../src/lib/outbox';
import {
  draftFingerprint, ensureClientIds, mergeSyncProgress,
  serverContentSnapshot,
} from '../src/lib/offlineSync';
import { gaugeBlockMessage, gaugeStatusLabel } from '../src/lib/gauges';
import { validateQrPayload } from '../src/lib/validate';
import { LOCALES, makeTranslator } from '../src/i18n';
import { Draft } from '../src/lib/types';

const root = path.join(__dirname, '..');
const src = (p: string) => fs.readFileSync(path.join(root, p), 'utf8');

describe('current revision (never oldest)', () => {
  const revs: { id: string; revision_code: string;
    is_current?: boolean }[] = [
    { id: 'r1', revision_code: 'A' },
    { id: 'r2', revision_code: 'B', is_current: true },
    { id: 'r3', revision_code: 'C' },
  ];
  it('picks is_current from an oldest-first list', () => {
    expect(currentRevision({ revisions: revs })?.id).toBe('r2');
  });
  it('falls back to newest, not [0], when flag absent', () => {
    expect(currentRevision({
      revisions: revs.map((r) => ({ ...r, is_current: undefined })),
    })?.id).toBe('r3');
  });
  it('handles empty/missing', () => {
    expect(currentRevision({ revisions: [] })).toBeUndefined();
    expect(currentRevision(null)).toBeUndefined();
  });
  it('changeover + GRN use it everywhere', () => {
    const co = src('app/changeover.tsx');
    expect(co).toContain('currentRevision(toPart)');
    expect(co).toContain('currentRevision(fromPart)');
    expect(co).not.toMatch(/revisions\?\.\[0\]/);
    const grn = src('app/grn-receive.tsx');
    expect(grn).toContain('part_revision_id: currentRevision(part)?.id');
    expect(grn).toContain('currentRevision(p)?.revision_code');
  });
});

describe('IQC quantity validation mirrors server', () => {
  const q = (sample: string, inspected: string, rejected = '0') =>
    ({ sample, inspected, rejected });
  it('NORMAL requires sample/inspected > 0', () => {
    expect(iqcQtysValid(q('0', '10'), 100, 'NORMAL')).toBe(false);
    expect(iqcQtysValid(q('10', '0'), 100, 'NORMAL')).toBe(false);
    expect(iqcQtysValid(q('10', '10'), 100, 'NORMAL')).toBe(true);
  });
  it('TIGHTENED requires inspected >= sample', () => {
    expect(iqcQtysValid(q('20', '10'), 100, 'TIGHTENED')).toBe(false);
    expect(iqcQtysValid(q('20', '20'), 100, 'TIGHTENED')).toBe(true);
    expect(iqcQtysValid(q('20', '10'), 100, 'NORMAL')).toBe(true);
  });
  it('SKIP_LOT allows zero sample/inspected', () => {
    expect(iqcQtysValid(q('0', '0'), 100, 'SKIP_LOT')).toBe(true);
  });
  it('rejected/lot caps still apply', () => {
    expect(iqcQtysValid(q('10', '10', '11'), 100, 'NORMAL')).toBe(false);
    expect(iqcQtysValid(q('10', '200'), 100, 'NORMAL')).toBe(false);
  });
  it('screen passes mode and resets qtys per lot', () => {
    const s = src('app/iqc.tsx');
    expect(s).toContain('batch.inspection_mode');
    expect(s).toContain(
      "setQtys({ sample: '10', inspected: '10', rejected: '0' })");
  });
});

describe('role gates run before load/flush', () => {
  it('IQC/GRN/scorecard load() early-return for wrong role', () => {
    expect(src('app/iqc.tsx')).toContain(
      'if (!canInspectIqc(user)) return;');
    expect(src('app/grn-receive.tsx')).toContain(
      'if (!canReceiveGrn(user)) return;');
    expect(src('app/supplier-scorecard.tsx')).toContain(
      'if (!canViewSqmReports(user)) return;');
  });
  it('blocked supplier cannot submit GRN', () => {
    const s = src('app/grn-receive.tsx');
    expect(s).toContain('disabled={!grnFormValid(form) || blocked}');
    expect(s).toContain('if (busy || blocked');
  });
  it('GRN/changeover client_event_id is stable per payload', () => {
    expect(src('app/grn-receive.tsx')).toContain('grnEventRef');
    expect(src('app/changeover.tsx')).toContain('createEventRef');
  });
  it('patrol open-checklist is role gated', () => {
    const s = src('app/patrol.tsx');
    expect(s).toContain('!canRunPatrol(user)) return');
    expect(s).toMatch(/IN_PROGRESS' && slot\.inspection_id\s*\n?\s*&& canRunPatrol\(user\)/);
  });
});

describe('containment KPI mixed units', () => {
  it('single unit sums with unit', () => {
    expect(containmentQtyLabel([
      { qty_remaining: 10, qty_unit: 'PCS' },
      { qty_remaining: 5, qty_unit: 'PCS' },
    ])).toBe('15 PCS');
  });
  it('mixed units break down, never one summed number', () => {
    const label = containmentQtyLabel([
      { qty_remaining: 10, qty_unit: 'PCS' },
      { qty_remaining: 2.5, qty_unit: 'KG' },
    ]);
    expect(label).toBe('10 PCS + 2.5 KG');
    expect(label).not.toContain('12.5');
  });
  it('too many units / loading / empty', () => {
    expect(containmentQtyLabel([
      { qty_remaining: 1, qty_unit: 'PCS' },
      { qty_remaining: 1, qty_unit: 'KG' },
      { qty_remaining: 1, qty_unit: 'BIN' },
    ])).toBe('—');
    expect(containmentQtyLabel(null)).toBe('—');
    expect(containmentQtyLabel([])).toBe('0');
  });
});

describe('cross-record reason reset + load-error states', () => {
  it('patrol skip reason resets on select/cancel', () => {
    const s = src('app/patrol.tsx');
    expect(s).toContain("setSkipReason(''); setSkipFor(slot)");
    expect(s).toContain("setSkipFor(null); setSkipReason('')");
  });
  it('changeover openDetail resets reason/barcode/error', () => {
    const s = src('app/changeover.tsx');
    expect(s).toContain(
      "setBlockReason(''); setManualBarcode(''); setBarcodeError(null);");
    expect(s).not.toContain('setDetail(r)');
  });
  it('NCR/scorecard/changeover keep null on failed first load', () => {
    expect(src('app/ncr.tsx')).not.toContain('setActions([])');
    expect(src('app/ncr.tsx')).toContain('useState<NcrRecord[] | null>(null)');
    expect(src('app/supplier-scorecard.tsx')).not.toContain('setCards([])');
    expect(src('app/supplier-scorecard.tsx'))
      .toContain('useState<Scar[] | null>(null)');
    expect(src('app/changeover.tsx'))
      .not.toContain('if (records === null) setRecords([])');
  });
  it('keyboard: KAV + persist taps + negative decimal fields', () => {
    for (const f of ['app/iqc.tsx', 'app/patrol.tsx',
      'app/changeover.tsx', 'app/checkpoint/[id].tsx']) {
      const s = src(f);
      expect(s).toContain('KeyboardAvoidingView');
      expect(s).toContain('keyboardShouldPersistTaps="handled"');
    }
    expect(src('app/iqc.tsx')
      .match(/numbers-and-punctuation/g)).toHaveLength(3);
    expect(src('app/checkpoint/[id].tsx'))
      .toContain('keyboardType="numbers-and-punctuation"');
  });
});

describe('logout pending summary includes NCR/IQC queues', () => {
  it('counts and message name both queues', () => {
    const s = pendingSyncSummary({
      drafts: [], outbox: [], voiceQueue: [],
      ncrQueue: [{}, {}], iqcQueue: [{}],
    });
    expect(s).toMatchObject({ ncr: 2, iqc: 1, total: 3,
      hasPending: true });
    const msg = pendingSyncMessage(s);
    expect(msg).toContain('2 queued NCR completion(s)');
    expect(msg).toContain('1 queued IQC submission(s)');
  });
  it('store reads queues fresh in logout + tracks counts', () => {
    const s = src('src/lib/store.tsx');
    expect(s).toContain('KEYS.ncrQueue');
    expect(s).toContain('KEYS.iqcQueue');
    expect(s).toContain('refreshQueueCounts');
    expect(s).toContain('ncrQueue: queues.ncr, iqcQueue: queues.iqc');
  });
  it('flush epoch guard prevents resurrection after wipe', () => {
    expect(src('src/lib/storage.ts')).toContain('currentWipeEpoch');
    expect(src('src/lib/ncr.ts')).toContain('currentWipeEpoch() === epoch');
    expect(src('src/lib/sqm.ts')).toContain('currentWipeEpoch() !== epoch');
  });
});

describe('AuthImage 401 refresh retry', () => {
  it('api exports single-flight refreshAccessToken', () => {
    const s = src('src/lib/api.ts');
    expect(s).toContain('export function refreshAccessToken()');
    expect(s).toContain('return tryRefresh();');
  });
  it('AuthImage retries once with the new token', () => {
    const s = src('src/components/AuthImage.tsx');
    expect(s).toContain('refreshAccessToken()');
    expect(s).toContain('if (attempt >= 1)');
    expect(s).toContain('key={attempt}');
    expect(s).toContain('refreshedImageSource(');
    expect(s).toContain('tokens.getAccess()');
  });
});

describe('outbox network failures', () => {
  const op = (id: string) => ({
    id, kind: 'submit_inspection' as const,
    inspectionLocalId: 'd1', idempotencyKey: `k-${id}`, payload: {},
  });
  it('status 0 never burns attempts or parks failed', () => {
    let q: OutboxOp[] = enqueue([], op('a'), 0);
    for (let i = 0; i < 20; i++) {
      q = markFailed(q, 'a', 'Cannot reach server', 0, i * 100000);
    }
    expect(q[0].state).toBe('queued');
    expect(q[0].attempts).toBe(0);
  });
  it('5xx still counts toward MAX_ATTEMPTS', () => {
    let q: OutboxOp[] = enqueue([], op('b'), 0);
    for (let i = 0; i < 8; i++) {
      q = markFailed(q, 'b', 'srv', 503, i * 100000);
    }
    expect(q[0].state).toBe('failed');
  });
  it('resetNetworkFailedOps revives only network-parked ops', () => {
    let q: OutboxOp[] = enqueue([], op('c'), 0);
    q = [{ ...q[0], state: 'failed', attempts: 8,
      lastError: 'Cannot reach server. Check connection.' }];
    const revived = resetNetworkFailedOps(q, 5000);
    expect(revived[0]).toMatchObject({ state: 'queued', attempts: 0 });
    const conflict = resetNetworkFailedOps(
      [{ ...q[0], state: 'conflict' }], 5000);
    expect(conflict[0].state).toBe('conflict');
    const refused = resetNetworkFailedOps(
      [{ ...q[0], lastError: 'validation failed' }], 5000);
    expect(refused[0].state).toBe('failed');
  });
});

function baseDraft(): Draft {
  return ensureClientIds({
    localId: 'd1', batchLot: 'LOT-1',
    machine: { id: 'm1', name: 'M1' },
    part: { id: 'p1', part_number: 'P-1', name: 'Bracket',
      revisions: [{ id: 'r1', revision_code: 'A', is_current: true }] },
    revision: { id: 'r1', revision_code: 'A', is_current: true },
    barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1',
      scan_source: 'SCAN' }],
    checkpoints: [{ checkpoint_id: 'cp1', code: 'CP01',
      label: 'Surface', is_enabled: true, is_required: true,
      sort_order: 1 }],
    results: { cp1: { checkpoint_id: 'cp1', result_value: 'OK' } },
    photoUris: [{ uri: 'file:///a.jpg', photo_type: 'GENERAL',
      clientPhotoId: 'ph1' }],
    idempotencyKey: 'idem1', updatedAt: 1000,
  } as Draft);
}

describe('edits during sync merge', () => {
  it('user edits survive a sync-progress snapshot', () => {
    const snapshot = baseDraft();
    const edited: Draft = {
      ...baseDraft(), batchLot: 'LOT-2',
      results: { cp1: { checkpoint_id: 'cp1', result_value: 'NG',
        remark: 'flash' } },
      updatedAt: 2000,
    };
    const progress: Draft = {
      ...snapshot, serverId: 'srv1', version: 3,
      lastSyncedFingerprint: draftFingerprint(snapshot),
      photoUris: snapshot.photoUris.map((p) => (
        { ...p, serverPhotoId: 'srv-photo-1' })),
    };
    const merged = mergeSyncProgress(edited, progress);
    expect(merged.batchLot).toBe('LOT-2');
    expect(merged.results.cp1.result_value).toBe('NG');
    expect(merged.serverId).toBe('srv1');
    expect(merged.version).toBe(3);
    expect(merged.photoUris[0].serverPhotoId).toBe('srv-photo-1');
    // Edited content still reads as unsynced vs pushed fingerprint.
    expect(draftFingerprint(merged))
      .not.toBe(merged.lastSyncedFingerprint);
  });
  it('identical content passes progress through', () => {
    const d = baseDraft();
    const progress = { ...d, serverId: 'srv1' };
    expect(mergeSyncProgress(d, progress)).toBe(progress);
  });
});

describe('conflict snapshot barcode/photo/gauge fields', () => {
  const insp = (patch: any = {}): any => ({
    id: 'i1', status: 'DRAFT',
    checkpoints: [{ checkpoint_id: 'cp1', result_value: 'OK',
      numeric_value: 1, remark: null,
      gauge: { gauge_id: 'g1', gauge_code: 'G-1',
        measurement_unit: 'mm' } }],
    barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1',
      scan_source: 'SCAN', manual_reason: null }],
    photos: [{ id: 'ph1', upload_status: 'READY',
      photo_type: 'GENERAL', checkpoint_id: null }],
    ...patch,
  });
  it('differs on barcode source/reason only', () => {
    const a = serverContentSnapshot(insp());
    const b = serverContentSnapshot(insp({
      barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1',
        scan_source: 'MANUAL', manual_reason: 'torn' }],
    }));
    expect(JSON.stringify(a)).not.toBe(JSON.stringify(b));
  });
  it('differs on photo type/checkpoint only', () => {
    const a = serverContentSnapshot(insp());
    const b = serverContentSnapshot(insp({
      photos: [{ id: 'ph1', upload_status: 'READY',
        photo_type: 'CHECKPOINT', checkpoint_id: 'cp1' }],
    }));
    expect(JSON.stringify(a)).not.toBe(JSON.stringify(b));
  });
  it('differs on gauge code/unit only', () => {
    const a = serverContentSnapshot(insp());
    const b = serverContentSnapshot(insp({
      checkpoints: [{ checkpoint_id: 'cp1', result_value: 'OK',
        numeric_value: 1, remark: null,
        gauge: { gauge_id: 'g1', gauge_code: 'G-2',
          measurement_unit: 'inch' } }],
    }));
    expect(JSON.stringify(a)).not.toBe(JSON.stringify(b));
  });
});

describe('group 4/5/6 screen wiring', () => {
  it('Grade C is red in detail; stale record clears; enums localize', () => {
    const s = src('app/detail/[id].tsx');
    expect(s).toMatch(/startsWith\('C'\)[\s\S]{0,160}C\.ngBg/);
    expect(s).toContain('loadedIdRef');
    expect(s).toContain("enumLabel(t, 'flow.barcodeType'");
    expect(s).toContain("enumLabel(t, 'flow.scanSource'");
    expect(s).toContain("enumLabel(t, 'flow.photoType'");
    expect(s).toContain("enumLabel(t, 'flow.reviewAction'");
  });
  it('offline-drafts empty card only when no pending', () => {
    const s = src('app/offline-drafts.tsx');
    expect(s).toContain('offline.emptyPendingTitle');
    expect(s).toContain('pendingSync.ncr');
    expect(s).toContain('pendingSync.iqc');
  });
  it('alerts ack refilters + seq guards exist', () => {
    const s = src('app/alerts.tsx');
    expect(s).toContain('filter.statuses.includes(a.status)');
    for (const f of ['app/alerts.tsx', 'app/machine-health.tsx',
      'app/defect-history.tsx', 'app/shift-handover.tsx']) {
      expect(src(f)).toContain('loadSeqRef');
    }
  });
  it('golden busy disables retake; shoot/pick try/catch', () => {
    const s = src('app/golden-compare.tsx');
    expect(s).toContain('disabled={busy}');
    expect(s).toMatch(/const shoot[\s\S]{0,200}try \{/);
    expect(s).toMatch(/const pick[\s\S]{0,200}try \{/);
  });
  it('settings busy guards', () => {
    const s = src('app/settings.tsx');
    expect(s).toContain('busyRef.current');
    expect(s).toContain('urlBusyRef.current');
    expect(s).toContain('loading={urlBusy}');
  });
  it('defect-history params sync + Pareto count/share', () => {
    const s = src('app/defect-history.tsx');
    expect(s).toContain('appliedParamsRef');
    expect(s).toContain('Math.round((n / rows.length) * 100)');
    expect(s).not.toContain('width: 64');
  });
  it('grades theme memo + login wrap + machines summary wrap', () => {
    expect(src('app/grades.tsx')).toContain('isDaylight={isDaylight}');
    expect(src('app/login.tsx')).toContain(
      'accessibilityRole="header" numberOfLines={2}');
    const m = src('app/machines.tsx');
    expect(m).toContain('keyboardShouldPersistTaps="handled"');
    expect(m).toMatch(/textAlign: 'right' \}\} numberOfLines=\{2\}/);
    expect(src('app/(tabs)/scan.tsx'))
      .toContain('keyboardShouldPersistTaps="handled"');
  });
  it('tap targets >= 48 effective', () => {
    const pi = src('app/part-info.tsx');
    expect(pi).toContain('minHeight: 36'); // + hitSlop 6 = 48
    expect(pi).toContain('minHeight: 48, minWidth: 48');
    expect(src('app/summary.tsx')).toContain('minHeight: 48');
    const sc = src('src/components/scanner.tsx');
    expect(sc).toContain('minHeight: 48');
    expect(sc).toContain('width: 48, height: 48');
  });
  it('checklist NG pill onNg; success UNDER_REVIEW amber clock', () => {
    expect(src('app/checklist.tsx')).toContain('color={C.onNg}');
    const s = src('app/success.tsx');
    expect(s).toContain('approved ? C.primary : C.amber');
    expect(s).toContain("approved ? 'check' : 'clock'");
  });
  it('Copilot title/banner wrap', () => {
    const s = src('src/ai/CopilotSheet.tsx');
    expect(s).toContain("numberOfLines={2}>{t('ai.title')}");
    expect(s).toMatch(/numberOfLines=\{2\} style=\{\{\s*\n?\s*color: '#B0B5B0'/);
  });
});

describe('i18n: EN leaks + copilot wording', () => {
  it('new enum/gauge/QR keys exist in hi/mr, not English copies', () => {
    const keys = [
      'flow.scanSource.MANUAL', 'flow.barcodeValidation.VALID',
      'flow.photoType.GENERAL', 'flow.reviewAction.APPROVED',
      'flow.gauge.statusExpired', 'flow.gauge.blockExpired',
      'flow.validation.qrEmpty', 'offline.emptyPendingTitle',
    ] as const;
    for (const k of keys) {
      expect(LOCALES.en[k]).toBeTruthy();
      expect(LOCALES.hi[k]).toBeTruthy();
      expect(LOCALES.mr[k]).toBeTruthy();
      expect(LOCALES.hi[k]).not.toBe(LOCALES.en[k]);
      expect(LOCALES.mr[k]).not.toBe(LOCALES.en[k]);
    }
  });
  it('gauge labels localize via translator', () => {
    const g: any = { code: 'G-1', calibration_status: 'EXPIRED',
      calibration_due_date: '2026-01-01', is_active: true };
    expect(gaugeStatusLabel(g)).toContain('Expired');
    expect(gaugeStatusLabel(g, makeTranslator('hi') as any))
      .toContain('समाप्त');
    expect(gaugeBlockMessage(g, makeTranslator('mr') as any))
      .toContain('कालबाह्य');
  });
  it('QR validation carries an i18n errorKey', () => {
    expect(validateQrPayload('').errorKey)
      .toBe('flow.validation.qrEmpty');
    expect(src('app/(tabs)/scan.tsx')).toContain('v.errorKey');
  });
  it('intelligence NG stat says Top; copilot title shortened', () => {
    expect(LOCALES.en['intel.statNgCheckpoints'])
      .toBe('Top NG checkpoints');
    expect(LOCALES.hi['intel.statNgCheckpoints'])
      .toContain('शीर्ष');
    expect(LOCALES.hi['ai.title']).toBe('AI सहायक');
    expect(LOCALES.mr['ai.title']).toBe('AI सहायक');
  });
  it('voiceStopped transcript is kept ABOVE in all locales', () => {
    expect(LOCALES.en['ai.voiceStopped']).toContain('kept above');
    expect(LOCALES.hi['ai.voiceStopped']).toContain('ऊपर');
    expect(LOCALES.mr['ai.voiceStopped']).toContain('वर जपला');
    for (const loc of ['en', 'hi', 'mr'] as const) {
      expect(LOCALES[loc]['ai.voiceStopped'])
        .not.toMatch(/below|नीचे|खाली/);
    }
  });
});
