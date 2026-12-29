/**
 * Compact checklist + mobile clean-up regression tests:
 * right-side OK/NG selection states (solid green/red), NG inline
 * remark/photo, Next-pending logic, Save gate, machine FPA status,
 * duplicate-heading removal, home/history clean-up. No bulk marking.
 */
import * as fs from 'fs';
import * as path from 'path';
import {
  canSaveChecklist, isCheckpointPending, nextPendingIndex,
  ngMissingRemarkCount, okNgSelectionStyle, pendingCheckpoints,
  requiredMissingCount,
} from '../src/lib/checklist';
import { latestInspectionByMachine, machineFpaStatus } from '../src/lib/machines';
import { C } from '../src/theme';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
const core = read('src/i18n/fragments/core.ts');
const flow = read('src/i18n/fragments/flow.ts');
const sqm = read('src/i18n/fragments/sqm.ts');

const cp = (id: string, required = true): any => ({
  checkpoint_id: id, code: id.toUpperCase(), label: id,
  is_enabled: true, is_required: required, sort_order: 0,
});
const cps = [cp('c1'), cp('c2'), cp('c3'), cp('c4', false)];

describe('OK/NG selection states', () => {
  it('selected OK is solid green with black AA text; NG side stays tinted', () => {
    const ok = okNgSelectionStyle('OK', 'OK');
    expect(ok).toMatchObject({ selected: true, backgroundColor: C.ok, textColor: '#121412' });
    const ng = okNgSelectionStyle('OK', 'NG');
    expect(ng).toMatchObject({ selected: false, backgroundColor: C.ngBg, textColor: C.ngDark });
  });
  it('selected NG is solid red with black AA text; OK side stays tinted', () => {
    const ng = okNgSelectionStyle('NG', 'NG');
    expect(ng).toMatchObject({ selected: true, backgroundColor: C.ng, textColor: '#121412' });
    const ok = okNgSelectionStyle('NG', 'OK');
    expect(ok).toMatchObject({ selected: false, backgroundColor: C.okBg, textColor: C.okDark });
  });
  it('unmarked: neither side solid', () => {
    expect(okNgSelectionStyle(null, 'OK').selected).toBe(false);
    expect(okNgSelectionStyle(null, 'NG').selected).toBe(false);
  });
  it('checklist uses the compact row variant on the right of each row', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('<OkNg row');
    expect(read('src/components/okng.tsx')).toContain('okNgSelectionStyle');
  });
});

describe('next pending logic', () => {
  it('finds first unmarked, then the next after the cursor, wrapping', () => {
    const results: any = { c1: { result_value: 'OK' }, c3: { result_value: 'OK' } };
    expect(nextPendingIndex(cps, results)).toBe(1); // c2
    expect(nextPendingIndex(cps, results, 1)).toBe(3); // c4 (optional still pending)
    expect(nextPendingIndex(cps, results, 3)).toBe(1); // wraps to c2
  });
  it('NG without remark counts as pending; with remark does not', () => {
    const results: any = {
      c1: { result_value: 'NG', remark: '  ' },
      c2: { result_value: 'NG', remark: 'flash on edge' },
      c3: { result_value: 'OK' }, c4: { result_value: 'OK' },
    };
    expect(isCheckpointPending(cps[0], results)).toBe(true);
    expect(isCheckpointPending(cps[1], results)).toBe(false);
    expect(nextPendingIndex(cps, results)).toBe(0);
    expect(pendingCheckpoints(cps, results).map((c) => c.checkpoint_id)).toEqual(['c1']);
  });
  it('numeric result counts as marked; -1 when nothing pending', () => {
    const results: any = {
      c1: { numeric_value: 12.4 }, c2: { result_value: 'OK' },
      c3: { result_value: 'OK' }, c4: { result_value: 'OK' },
    };
    expect(nextPendingIndex(cps, results)).toBe(-1);
  });
  it('screen wires Next pending to scrollToIndex with highlight', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('jumpToNextPending');
    expect(s).toContain('scrollToIndex');
    expect(s).toContain('onScrollToIndexFailed');
  });
});

describe('save gate (disabled until required marked + NG remarks)', () => {
  it('blocks while a required checkpoint is unmarked', () => {
    const results: any = { c1: { result_value: 'OK' }, c2: { result_value: 'OK' } };
    expect(requiredMissingCount(cps, results)).toBe(1);
    expect(canSaveChecklist(cps, results)).toBe(false);
  });
  it('optional unmarked does not block; NG remark does', () => {
    const base: any = {
      c1: { result_value: 'OK' }, c2: { result_value: 'NG' }, c3: { result_value: 'OK' },
    };
    expect(ngMissingRemarkCount(cps, base)).toBe(1);
    expect(canSaveChecklist(cps, base)).toBe(false);
    const withRemark = { ...base, c2: { result_value: 'NG', remark: 'burr' } };
    expect(canSaveChecklist(cps, withRemark)).toBe(true);
  });
  it('screen disables Save & continue while blocked and explains why', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('disabled={saveBlocked}');
    expect(s).toContain('blockedHint');
  });
});

describe('NG inline remark + photo', () => {
  it('remark input and photo button render inline only for NG rows', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('{isNg ? (');
    expect(s).toContain('ngRemarkInline');
    expect(s).toContain("photoType: 'CHECKPOINT'");
    expect(s).toContain('checkpointId: id'); // stable addPhoto callback
  });
  it('no bulk marking anywhere in the checklist flow', () => {
    expect(read('app/checklist.tsx')).not.toMatch(/mark all/i);
    expect(read('src/components/okng.tsx')).not.toMatch(/mark all/i);
  });
});

describe('machine list FPA status (derived, never fabricated)', () => {
  const now = new Date('2026-12-26T10:00:00');
  const insp = (id: string, mid: string, status: string, created: string): any =>
    ({ id, machine_id: mid, status, created_at: created });
  it('picks the latest inspection per machine regardless of order', () => {
    const map = latestInspectionByMachine([
      insp('i1', 'm1', 'APPROVED', '2026-12-20T09:00:00'),
      insp('i2', 'm1', 'UNDER_REVIEW', '2026-12-26T08:00:00'),
      insp('i3', 'm2', 'REJECTED', '2026-12-24T09:00:00'),
      { id: 'i4', machine: { id: 'm3' }, status: 'DRAFT', created_at: '2026-12-26T07:00:00' } as any,
    ]);
    expect(map.m1.id).toBe('i2');
    expect(machineFpaStatus('m1', map, now)).toEqual(
      { kind: 'today', status: 'UNDER_REVIEW', caption: 'Today' });
    expect(machineFpaStatus('m2', map, now).kind).toBe('latest');
    expect(machineFpaStatus('m2', map, now).caption).toContain('Latest');
    expect(machineFpaStatus('m3', map, now).status).toBe('DRAFT');
    expect(machineFpaStatus('mX', map, now)).toEqual(
      { kind: 'none', status: null, caption: 'No recent FPA' });
  });
  it('machine code is prominent and status pill sits beside it', () => {
    const s = read('app/machines.tsx');
    expect(s).toContain('fontSize: 15');
    expect(s).toContain('<StatusPill status={fpa.status} />');
    expect(s).toContain("t('machines.noRecentFpa') : t('machines.unavailable')");
    expect(flow).toContain('No recent FPA');
    expect(flow).toContain('Unavailable');
  });
});

describe('duplicate headings / home / history clean-up', () => {
  it('"Scan machine QR" appears once (header), not repeated in-page', () => {
    expect(read('app/(tabs)/_layout.tsx')).toContain("scan: 'shared.scanMachineQr'");
    expect(core).toContain('Scan machine QR');
    expect(read('app/(tabs)/scan.tsx')).not.toContain('title="Scan machine QR"');
  });
  it('"Quality intelligence" appears once (header), not repeated in-page', () => {
    const s = read('app/intelligence.tsx');
    // Guard (Inspector lock) + main render are mutually exclusive branches.
    expect(s.match(/t\('intel\.title'\)/g)).toHaveLength(2);
    expect(sqm).toContain('Quality intelligence');
  });
  it('home has area cards and no redundant Browse areas button', () => {
    const s = read('app/(tabs)/index.tsx');
    expect(s).not.toContain('title="Browse areas"');
    expect(s).toContain("t('home.productionAreas')");
    expect(core).toContain('Production areas');
  });
  it('history filter chips are scrollable pills, never squeezed eggs', () => {
    const s = read('app/(tabs)/history.tsx');
    expect(s).toContain('<ScrollView horizontal');
    expect(s).toContain('height: 36');
    expect(s).toContain("hitSlop={{ top: 6, bottom: 6 }}");
    expect(s).not.toContain('flex: 1, minHeight: 48');
    expect(s).not.toContain("flexWrap: 'wrap'");
  });
});

describe('gate hardening (UNSET / disabled / empty / stale cursor)', () => {
  const { hasCheckpointResult, isSaveBlocked } = require('../src/lib/checklist');
  it('UNSET/garbage/NaN never count as marked', () => {
    expect(hasCheckpointResult({ result_value: 'UNSET' })).toBe(false);
    expect(hasCheckpointResult({ result_value: 'PASS' })).toBe(false);
    expect(hasCheckpointResult({ numeric_value: NaN })).toBe(false);
    expect(hasCheckpointResult({ numeric_value: 0 })).toBe(true);
    const results: any = { c1: { result_value: 'UNSET' }, c2: { result_value: 'OK' }, c3: { result_value: 'OK' } };
    expect(requiredMissingCount(cps, results)).toBe(1);
    expect(canSaveChecklist(cps, results)).toBe(false);
    expect(nextPendingIndex(cps, results)).toBe(0);
  });
  it('disabled placeholders are never pending and never block Save', () => {
    const list: any = [cp('c1'), { ...cp('c2'), is_enabled: false }, cp('c3')];
    const results: any = { c1: { result_value: 'OK' }, c2: { result_value: 'NG' }, c3: { result_value: 'OK' } };
    expect(pendingCheckpoints(list, results)).toEqual([]);
    expect(ngMissingRemarkCount(list, results)).toBe(0);
    expect(canSaveChecklist(list, results)).toBe(true);
    // Next pending skips the disabled row, keeping FlatList indices.
    expect(nextPendingIndex(list, { c1: { result_value: 'OK' } } as any)).toBe(2);
  });
  it('empty/all-disabled checklist is not Save-blocked (offline tap-through), gauge still blocks', () => {
    expect(canSaveChecklist([], {})).toBe(false);
    expect(isSaveBlocked([], {})).toBe(false);
    expect(isSaveBlocked([{ ...cp('c1'), is_enabled: false }] as any, {})).toBe(false);
    const done: any = { c1: { result_value: 'OK' }, c2: { result_value: 'OK' }, c3: { result_value: 'OK' } };
    expect(isSaveBlocked(cps, done)).toBe(false);
    expect(isSaveBlocked(cps, done, 1)).toBe(true);
    expect(isSaveBlocked(cps, {})).toBe(true);
    expect(read('app/checklist.tsx')).toContain('isSaveBlocked(cps, draftResults, gaugeMissing.length)');
  });
  it('stale/out-of-range Next-pending cursor never crashes or indexes -1', () => {
    const results: any = { c1: { result_value: 'OK' } };
    expect(nextPendingIndex([], {}, 5)).toBe(-1);
    expect(nextPendingIndex(cps, results, -99)).toBeGreaterThanOrEqual(0);
    expect(nextPendingIndex(cps, results, 999)).toBeGreaterThanOrEqual(0);
    expect(nextPendingIndex(cps, results, NaN)).toBe(1);
  });
  it('compact row label touch target is at least 52px tall', () => {
    expect(read('app/checklist.tsx')).toContain("minHeight: 52, justifyContent: 'center'");
  });
});
