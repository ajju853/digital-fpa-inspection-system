/** Checker P1s (2026-12-27): queue cursor load-more, reviewer drafts
 * entry, comment multiline/keyboard, duplicate-decision guard,
 * error-vs-empty, submit direct action, barcode/checklist/settings
 * keyboard, offline per-draft busy, detail grade/part/dates. */
import { readFileSync } from 'fs';
import { join } from 'path';
import { mergeCursorPage } from '../src/lib/pagination';
import { blockerAction } from '../src/lib/submitBlocker';

const root = join(__dirname, '..');
const read = (p: string) => readFileSync(join(root, p), 'utf8');

describe('cursor merge + blocker action (pure logic)', () => {
  it('appends only new ids, preserving order', () => {
    expect(mergeCursorPage([{ id: 'a' }, { id: 'b' }], [{ id: 'b' }, { id: 'c' }]).map((r) => r.id))
      .toEqual(['a', 'b', 'c']);
    expect(mergeCursorPage([], [])).toEqual([]);
  });
  it('maps each blocker to its fix screen, photos first', () => {
    expect(blockerAction(['Internal'], [])?.route).toBe('/barcode-photos');
    expect(blockerAction([], ['Surface grade not selected'])?.route).toBe('/grades');
    expect(blockerAction([], ['2 required checkpoint(s) not marked'])?.route).toBe('/checklist');
    expect(blockerAction([], ['Internal barcode missing'])?.route).toBe('/barcode-verify');
    expect(blockerAction([], ['No evidence photo captured'])?.route).toBe('/camera');
    expect(blockerAction([], [])).toBeNull();
  });
});

describe('review queue pagination / drafts / comment / guard / error', () => {
  const s = read('app/(tabs)/pending.tsx');
  it('cursor load-more for reviewer queue and inspector drafts', () => {
    expect(s).toContain("`/reviews/queue?limit=25${c}`");
    expect(s).toContain("`/inspections?status=DRAFT&limit=25${c}`");
    expect(s).toContain('encodeURIComponent(cursor)');
    expect(s).toContain('mergeCursorPage(prev, d.data ?? [])');
    expect(s).toContain('Load more (${items.length} shown)');
    expect(s).toContain('moreError');
  });
  it('reviewer who can inspect keeps drafts entry', () => {
    expect(s).toContain('const draftsPill = canInspect ? (');
    expect(s).toContain('My drafts & sync queue (${drafts.length})');
    expect(s).not.toContain('{!isReviewer ? <View');
  });
  it('comment is multiline with keyboard handling', () => {
    expect(s).toContain('multiline maxLength={4000}');
    expect(s).toContain('KeyboardAvoidingView');
    expect(s).toContain('automaticallyAdjustKeyboardInsets');
    expect(s).toContain('keyboardShouldPersistTaps="handled"');
  });
  it('duplicate decision guard: ref + decided + version + idempotency', () => {
    expect(s).toContain('inFlightRef.current.size || decidedRef.current.has(id)');
    expect(s).toContain('expected_version: item.version');
    expect(s).toContain('idempotencyKey: idemRef.current[key]');
  });
  it('error is not shown as empty queue', () => {
    expect(s).toContain('error ? null');
    expect(s).toContain('Error != empty');
  });
  it('grade pill resolves surface_grade_id via grade list', () => {
    expect(s).toContain("api<any>('/surface-grades')");
    expect(s).toContain('gradeCodes[item.surface_grade_id]');
  });
});

describe('submit / barcode / checklist / settings / offline / detail', () => {
  it('submit blocked state offers direct fix action', () => {
    const s = read('app/submit.tsx');
    expect(s).toContain('blockerAction(photoMissing.map');
    expect(s).toContain('title={fix.title}');
    expect(s).toContain('disabled={!!blockedReason}');
  });
  it('barcode reason scrolls into view above keyboard', () => {
    const s = read('app/barcode/[step].tsx');
    expect(s).toContain('scrollToReason');
    expect(s).toContain('onFocus={scrollToReason}');
    expect(s).toContain('KeyboardAvoidingView');
    expect(s).toContain('automaticallyAdjustKeyboardInsets');
  });
  it('checklist keyboard + footer safe-area inset', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('KeyboardAvoidingView');
    expect(s).toContain('paddingBottom: Math.max(insets.bottom, 12) + 4');
    expect(s).toContain('automaticallyAdjustKeyboardInsets');
  });
  it('settings keyboard avoids footer/fields', () => {
    const s = read('app/settings.tsx');
    expect(s).toContain('KeyboardAvoidingView');
    expect(s).toContain('automaticallyAdjustKeyboardInsets');
    expect(s).toContain('onSubmitEditing={changePassword}');
  });
  it('offline per-draft busy label + discard disabled while busy', () => {
    const s = read('app/offline-drafts.tsx');
    expect(s).toContain('Syncing this draft…');
    expect(s).toContain('busyId === item.localId');
    expect(s).toContain('discardingId === item.localId');
    expect(s).toContain('disabled={busy || !!discardingId}');
  });
  it('detail shows part, resolved grade and API dates', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).toContain("api<any>('/surface-grades')");
    expect(s).toContain('insp.part?.part_number');
    expect(s).toContain("label: 'SUBMITTED (IST)'");
    expect(s).toContain('formatDateTimeShortIST(insp.created_at)');
    expect(s).toContain('• Selected');
  });
});
