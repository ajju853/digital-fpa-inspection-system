import * as fs from 'fs'; import * as path from 'path';
const s = fs.readFileSync(path.join(__dirname,'..','app','detail','[id].tsx'),'utf8');
describe('inspection readiness card', () => {
  it('segmented tabs with live counts, theme-correct active', () => {
    expect(s).toContain('tabCounts'); expect(s).toContain("isDaylight ? '#EEF1EC' : '#101210'");
    expect(s).toContain("isDaylight ? '#121412' : '#DCFF00'"); expect(s).toContain('accessibilityState={{ selected: active }}');
  });
  it('gauge: real segments, pass rate guard, NG codes, zero state', () => {
    // Pass-rate denominator is ALL enabled checkpoints (pending
    // named), never just the checked subset.
    expect(s).toContain('okCount / enabled.length');
    expect(s).toContain("t('detail.pendingSuffix', { count: pendingCount })"); // ' · {count} pending'
    expect(s).toContain("'—'");
    expect(s).toContain('enabled.map((c)'); expect(s).toContain('ngCodes.join');
    expect(s).toContain("t('detail.pass100')"); expect(s).toContain("t('detail.ngActionReq')");
    expect(s).toContain("t('detail.noCheckpointsYet')"); expect(s).not.toContain('<Ellipse'); // 'No checkpoints loaded yet'
  });
  it('evidence strip + KPI + NG-first tiles, no lime evidence', () => {
    expect(s).toContain('stripTiles'); expect(s).toContain("t('detail.totalChecks')"); // 'TOTAL CHECKS'
    expect(s).toContain("t('detail.evidencePhotosUpper')"); expect(s).toContain("t('detail.ngNotesUpper')");
    expect(s).toContain("t('detail.noDefectsFlagged')"); expect(s).toContain("t('detail.fixInspect', { code: ngCodes[0] ?? '' })");
    expect(s).not.toContain('backgroundColor: C.primary');
  });
});
describe('inspection detail header', () => {
  it('batch never falls back to part/inspection number', () => {
    expect(s).toContain("insp.batch_lot?.trim() || t('summary.notEntered')");
    expect(s).not.toContain('insp.batch_lot || insp.inspection_number');
    expect(s).toContain("t('detail.batchLotUpper')"); // 'BATCH / LOT'
  });
  it('revision chip dedupes Rev prefix, no Rev Rev', () => {
    expect(s).toContain("/^rev\\b/i.test(revRaw) ? revRaw : t('detail.revLabel', { rev: revRaw })");
  });
  it('no orphan meta line, no grey circle, status in header', () => {
    expect(s).not.toContain('Batch Number');
    expect(s).not.toContain('borderRadius: 22');
    expect(s).toContain('right={<StatusPill status={insp.status} />}');
    expect(s).toContain("t('detail.draftUnsubmitted')"); // 'Draft · Unsubmitted'
  });
  it('hero + spec grid tokens both themes', () => {
    expect(s).toContain("isDaylight ? '#121412' : '#171A17'");
    expect(s).toContain("t('detail.surfaceGradeUpper')"); expect(s).toContain("t('detail.createdIst')");
    expect(s).toContain("t('detail.notSelectedPill')"); expect(s).toContain("t('detail.gradePill', { grade: 'A' })"); // '• Not selected' / '• Grade A'
  });
});
