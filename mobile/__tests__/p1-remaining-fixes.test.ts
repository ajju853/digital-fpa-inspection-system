/** Remaining P1 fixes: auto-sync, NG defect photo gate (DEF-002),
 * rejection NG list after draft removal, golden-compare hook order. */
import * as fs from 'fs';
import * as path from 'path';
import { missingItems } from '../src/lib/completeness';
import { shouldAutoSync } from '../src/lib/pendingSync';
import { safeParamLines } from '../src/lib/deeplink';

const read = (p: string) =>
  fs.readFileSync(path.join(__dirname, '..', p), 'utf8');

const base: any = {
  machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' },
  batchLot: 'L1', serverId: 's1', gradeId: 'g1',
  barcodes: [
    { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
    { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
    { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
  ],
  checkpoints: [
    { checkpoint_id: 'c1', code: 'CP-01', is_required: true },
    { checkpoint_id: 'c2', code: 'CP-02', is_required: true },
  ],
  results: { c1: { result_value: 'OK' }, c2: { result_value: 'NG', remark: 'scratch' } },
  photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']
    .map((t, i) => ({ uri: `file://${i}.jpg`, photo_type: t, serverPhotoId: `p${i}` })),
};

describe('NG defect photo gate (DEF-002, mobile side)', () => {
  it('NG without a checkpoint-linked photo is missing, even when photo_required is unset', () => {
    const m = missingItems(base);
    expect(m.some((x) => x.includes('NG defect photo') && x.includes('CP-02'))).toBe(true);
  });
  it('a captured local (not yet uploaded) NG photo satisfies the gate — offline queue stays possible', () => {
    const d = { ...base, photoUris: [...base.photoUris,
      { uri: 'vault://ng.jpg', photo_type: 'CHECKPOINT', checkpoint_id: 'c2' }] };
    expect(missingItems(d)).toEqual([]);
  });
  it('a general photo not linked to the NG checkpoint does not satisfy it', () => {
    const d = { ...base, photoUris: [...base.photoUris,
      { uri: 'vault://g.jpg', photo_type: 'GENERAL' }] };
    expect(missingItems(d).some((x) => x.includes('NG defect photo'))).toBe(true);
  });
});

describe('auto-sync predicate + wiring', () => {
  it('fires only for explicitly queued work, not a merely-edited draft', () => {
    expect(shouldAutoSync({ drafts: [], outbox: [], voiceQueue: [] })).toBe(false);
    expect(shouldAutoSync({
      drafts: [{ queuedSubmit: false } as any], outbox: [], voiceQueue: [],
    })).toBe(false);
    expect(shouldAutoSync({
      drafts: [{ queuedSubmit: true } as any], outbox: [], voiceQueue: [],
    })).toBe(true);
    expect(shouldAutoSync({
      drafts: [], outbox: [{ state: 'queued' } as any], voiceQueue: [],
    })).toBe(true);
    expect(shouldAutoSync({
      drafts: [], outbox: [], voiceQueue: [{} as any],
    })).toBe(true);
  });
  it('store triggers syncNow on foreground, web online, and a retry timer', () => {
    const src = read('src/lib/store.tsx');
    expect(src).toContain("AppState.addEventListener('change'");
    expect(src).toContain("window.addEventListener('online'");
    expect(src).toContain('setInterval(attempt, 30000)');
    expect(src).toContain('shouldAutoSync({');
  });
});

describe('rejection NG list survives draft removal (offline-safe)', () => {
  it('submit passes the NG list in params; rejection reads bounded lines', () => {
    expect(read('app/submit.tsx')).toContain('ng: ngParam');
    const rej = read('app/rejection.tsx');
    expect(rej).toContain('safeParamLines(params.ng, 20)');
    expect(rej).toContain('safeParamLines(params.reasons)');
  });
  it('safeParamLines keeps line breaks, strips controls, caps count/length', () => {
    expect(safeParamLines('CP-01 — Paint: “scratch”\nCP-02 — Dent'))
      .toEqual(['CP-01 — Paint: “scratch”', 'CP-02 — Dent']);
    expect(safeParamLines('a\x07b\n\n c ')).toEqual(['a b', 'c']);
    expect(safeParamLines(Array(30).fill('x').join('\n'), 20)).toHaveLength(20);
    expect(safeParamLines('y'.repeat(500))[0]).toHaveLength(240);
    expect(safeParamLines(undefined)).toEqual([]);
  });
});

describe('golden-compare hook order', () => {
  it('no hook runs after the conditional early returns', () => {
    const src = read('app/golden-compare.tsx');
    const firstReturn = src.indexOf('if (!draft) {');
    const hookAfter = src.slice(firstReturn)
      .search(/\b(useRef|useEffect|useState|useMemo|useCallback|useReducer)\s*\(/);
    expect(firstReturn).toBeGreaterThan(-1);
    expect(hookAfter).toBe(-1);
    // The captured-photo cleanup hook is above the returns.
    expect(src.indexOf('const capturedRef')).toBeLessThan(firstReturn);
  });
});
