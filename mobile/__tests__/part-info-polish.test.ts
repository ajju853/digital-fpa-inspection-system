/**
 * Part-info polish: "Rev Rev A" dedupe, clean part names, search +
 * sticky lot footer, slim repeat-defect clear strip. Preserve locks:
 * /parts fetchAllPages, partsCache offline fallback, POST /inspections
 * Idempotency-Key, validateBatchLot, multi-revision selection.
 */
import * as fs from 'fs';
import * as path from 'path';
import { cleanPartDisplayName, formatRevisionLabel } from '../src/lib/parts';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

describe('formatRevisionLabel', () => {
  it('never duplicates the Rev prefix', () => {
    expect(formatRevisionLabel('Rev A')).toBe('Rev A');
    expect(formatRevisionLabel('A')).toBe('Rev A');
    expect(formatRevisionLabel('rev B')).toBe('rev B');
    expect(formatRevisionLabel('  Rev C  ')).toBe('Rev C');
    expect(formatRevisionLabel('')).toBe('');
    expect(formatRevisionLabel(null)).toBe('');
    expect(formatRevisionLabel(undefined)).toBe('');
  });
});

describe('cleanPartDisplayName', () => {
  it('strips the unapproved bracket tag into a flag', () => {
    expect(cleanPartDisplayName('DEMO Part 1 [UNAPPROVED - synthetic demo data]'))
      .toEqual({ name: 'DEMO Part 1', isUnapproved: true });
    expect(cleanPartDisplayName('Bracket Assy')).toEqual({ name: 'Bracket Assy', isUnapproved: false });
    expect(cleanPartDisplayName(null)).toEqual({ name: '', isUnapproved: false });
    expect(cleanPartDisplayName('[UNAPPROVED]')).toEqual({ name: '[UNAPPROVED]', isUnapproved: true });
  });
});

describe('part-info screen wiring', () => {
  const s = read('app/part-info.tsx');
  it('uses the helpers on row chip and selected summary', () => {
    expect(s).toContain('formatRevisionLabel(r.revision_code)');
    expect(s).toContain('formatRevisionLabel(draft.revision.revision_code)');
    expect(s).toContain('cleanPartDisplayName(item.name)');
    expect(s).not.toContain('Rev {r.revision_code}');
    expect(s).not.toContain('Rev {draft.revision.revision_code}');
  });
  it('search filters client-side with live count and clear', () => {
    expect(s).toContain("placeholder={t('partInfo.searchPlaceholder')}"); // 'Search part number or name…'
    expect(s).toContain("accessibilityLabel={t('flow.clearSearch')}");
    expect(s).toContain("t('partInfo.activeParts', { count: filtered.length })");
    expect(s).toContain('data={filtered}');
  });
  it('batch/lot + CTA live in StickyFooter, not list footer', () => {
    expect(s).toContain('<StickyFooter>');
    expect(s).not.toContain('ListFooterComponent');
    expect(s).toContain("placeholder={t('partInfo.batchLotPlaceholder')}"); // 'Batch / lot (e.g. LOT-2026-001)'
    expect(s).toContain('keyboardBehavior(Platform.OS)');
  });
  it('preserves API, offline cache, idempotency and validation gates', () => {
    expect(s).toContain('fetchAllPages<Part>');
    expect(s).toContain('KEYS.partsCache');
    expect(s).toContain('idempotencyKey: createIdempotencyKey(prepared)');
    expect(s).toContain('validateBatchLot(draft.batchLot)');
    expect(s).toContain('RepeatDefectWarningPanel');
  });
  it('bottom part stays visible: list flexes above footer and selection scrolls into view', () => {
    // FlatList without flex:1 sized to full content and the last rows
    // hid under the sticky footer; selecting the bottom part also grew
    // the header (warning panel/gate reload) and pushed it out of view.
    expect(s).toContain('style={{ flex: 1 }}');
    expect(s).toContain('ref={listRef}');
    expect(s).toContain('scrollToIndex({ index, animated: true, viewPosition: 0.9 })');
    expect(s).toContain('onScrollToIndexFailed');
    expect(s).toContain('paddingBottom: 24');
  });
  it('hero headline is machine code, one line, no orphan wrap', () => {
    expect(s).toContain('draft.machine.code || cleanMachine.name');
    expect(s).toContain('numberOfLines={1}');
  });
});

describe('repeat-defect clear strip', () => {
  const s = read('src/components/repeat-defect-warning.tsx');
  it('clear state is a slim green strip, warning card unchanged', () => {
    expect(s).toContain("t('warn.noRecentNg', { checked, hours: data.window_hours })"); // 'No recent NG · {checked} checks within {hours}h clear'
    expect(s).toContain('backgroundColor: C.okBg');
    expect(s).toContain("t('warn.title')"); // 'Previous NG — check carefully'
    expect(s).toContain('fetchRepeatDefectWarning(machineId, { partId, partRevisionId })');
  });
});
