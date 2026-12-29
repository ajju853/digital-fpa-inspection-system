/**
 * Flow-screen performance regressions (agent 9/10): checklist / detail /
 * summary / grades / part-info / machines / areas must keep memoised
 * rows, stable callbacks and precomputed search indexes so a checkpoint
 * toggle, remark keystroke or search keystroke does not re-render or
 * re-scan the whole list. Source-level guards in the repo's existing
 * style; behaviour logic itself is covered by the logic suites.
 */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

describe('checklist rendering', () => {
  const src = read('app/checklist.tsx');
  it('rows are memoised with stable callbacks', () => {
    expect(src).toContain('const ChecklistRow = memo(');
    expect(src).toContain('const renderItem = useCallback(');
    expect(src).toContain('renderItem={renderItem}');
    expect(src).not.toContain('renderItem={({ item, index })');
  });
  it('photo counts are one pass, not a filter per row', () => {
    expect(src).toContain('photoCounts');
    expect(src).not.toContain('photoUris.filter((p) => p.checkpoint_id');
  });
  it('derived counts memoised; list window tuned; save gate preserved', () => {
    expect(src).toContain('isSaveBlocked(cps, draftResults, gaugeMissing.length)');
    expect(src).toContain('initialNumToRender={8}');
    expect(src).toContain('disabled={saveBlocked}');
  });
});

describe('search screens (machines / part-info)', () => {
  it.each(['app/machines.tsx', 'app/part-info.tsx'])(
    '%s precomputes a lowercase search index and memoises rows',
    (rel) => {
      const src = read(rel);
      expect(src).toContain('searchIndex');
      expect(src).toContain('haystack');
      expect(src).toContain('memo(function');
      expect(src).toContain('renderItem={renderItem}');
      expect(src).toContain('removeClippedSubviews');
    },
  );
  it('machines keeps the RBAC block and part-info keeps draft-ref pickers', () => {
    expect(read('app/machines.tsx')).toContain('if (!canInspect)');
    expect(read('app/part-info.tsx')).toContain('draftRef.current');
  });
});

describe('detail / grades / areas / summary', () => {
  it('detail has no per-row find and memoises derived counts', () => {
    const src = read('app/detail/[id].tsx');
    expect(src).not.toContain('resultOf');
    expect(src).toContain('const CheckpointRow = memo(');
    expect(src).toContain('const derived = useMemo(');
  });
  it('grades looks grades up by code map and memoises photo cells', () => {
    const src = read('app/grades.tsx');
    expect(src).toContain('gradeByCode');
    expect(src).toContain('const ReferencePhotoCell = memo(');
    expect(src).not.toContain("grades.find((x) => x.code?.toUpperCase()");
  });
  it('areas resolves health once into a map; RBAC block preserved', () => {
    const src = read('app/areas.tsx');
    expect(src).toContain('healthByArea');
    expect(src).toContain('const AreaRow = memo(');
    expect(src).toContain('if (!canInspect)');
  });
  it('summary memoises derived state and keeps submit blockers', () => {
    const src = read('app/summary.tsx');
    expect(src).toContain('const derived = useMemo(');
    // Submit gate = hardMissingItems (sync-resolvable items excluded,
    // never-captured photo_required still blocks).
    expect(src).toContain('const submitBlockers = hardMissingItems(draft)');
    expect(src).toContain('disabled={submitBlocked}');
  });
});
