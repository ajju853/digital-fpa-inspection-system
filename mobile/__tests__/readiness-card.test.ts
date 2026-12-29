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
    expect(s).toContain('pendingCount} pending');
    expect(s).toContain("'—'");
    expect(s).toContain('enabled.map((c)'); expect(s).toContain('ngCodes.join');
    expect(s).toContain('100% PASS'); expect(s).toContain('NG · Action req.');
    expect(s).toContain('No checkpoints loaded yet'); expect(s).not.toContain('<Ellipse');
  });
  it('evidence strip + KPI + NG-first tiles, no lime evidence', () => {
    expect(s).toContain('stripTiles'); expect(s).toContain('TOTAL CHECKS');
    expect(s).toContain('EVIDENCE PHOTOS'); expect(s).toContain('NG NOTES · REVIEW');
    expect(s).toContain('No defects flagged'); expect(s).toContain('Fix / Inspect');
    expect(s).not.toContain('backgroundColor: C.primary');
  });
});
describe('inspection detail header', () => {
  it('batch never falls back to part/inspection number', () => {
    expect(s).toContain("insp.batch_lot?.trim() || 'Not entered'");
    expect(s).not.toContain('insp.batch_lot || insp.inspection_number');
    expect(s).toContain('BATCH / LOT');
  });
  it('revision chip dedupes Rev prefix, no Rev Rev', () => {
    expect(s).toContain("/^rev\\b/i.test(revRaw) ? revRaw : `Rev ${revRaw}`");
  });
  it('no orphan meta line, no grey circle, status in header', () => {
    expect(s).not.toContain('Batch Number');
    expect(s).not.toContain('borderRadius: 22');
    expect(s).toContain('right={<StatusPill status={insp.status} />}');
    expect(s).toContain('Draft · Unsubmitted');
  });
  it('hero + spec grid tokens both themes', () => {
    expect(s).toContain("isDaylight ? '#121412' : '#171A17'");
    expect(s).toContain('SURFACE GRADE'); expect(s).toContain('CREATED (IST)');
    expect(s).toContain('• Not selected'); expect(s).toContain('• Grade A');
  });
});
