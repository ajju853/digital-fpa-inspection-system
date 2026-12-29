import * as fs from 'fs';
import * as path from 'path';

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const s = read('app/grades.tsx');
const flow = read('src/i18n/fragments/flow.ts');

describe('grades header (unified industrial chrome)', () => {
  it('38x38 rounded-square back, tight title + subtitle, VIEW pill read-only', () => {
    expect(s).toContain('width: 38, height: 38, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain("t('grades.title')");
    expect(flow).toContain('Surface grades');
    expect(s).toContain("t('grades.subtitle')");
    expect(flow).toContain('Official A / B / C reference standards');
    expect(s).toContain("t('grades.viewBadge')");
    expect(flow).toContain('"grades.viewBadge": "VIEW"');
    expect(s).not.toContain('Surface grade references');
  });
});

describe('grades machined segmented track (PR #57 language)', () => {
  it('sharp 12px recessed track, obsidian active Daylight / lime active Obsidian', () => {
    expect(s).toContain("backgroundColor: isDaylight ? '#E7EBE3' : '#101210'");
    expect(s).toContain('borderRadius: 12, padding: 3');
    expect(s).toContain("backgroundColor: active ? (isDaylight ? '#121412' : '#DCFF00') : 'transparent'");
    expect(s).toContain("const activeText = isDaylight ? '#FFFFFF' : '#121412'");
    expect(s).not.toContain('borderRadius: 999, padding: 4');
    expect(s).not.toContain('height: 72');
  });
  it('segment size + semantic dots per theme, check when selected', () => {
    expect(s).toContain('minHeight: 36, borderRadius: 9');
    expect(s).toContain('isDaylight ? GRADE_COLORS_ON_DARK[code] : GRADE_DOT_ON_LIME[code]');
    expect(s).toContain('GRADE_COLORS[code]');
    expect(s).toContain("selected ? <Icon name=\"check\"");
  });
  it('browsing a tab still does not select the grade', () => {
    expect(s).toContain('onPress={() => setTab(code)}');
    expect(s).toContain("t('grades.selectForInspection', { grade: tab })");
    expect(flow).toContain('Select Grade {grade} for this inspection');
  });
});

describe('grades obsidian semantic hero + QM RBAC copy', () => {
  it('obsidian hero, no loud lime empty card, semantic A/B/C badge', () => {
    expect(s).toContain("backgroundColor: isDaylight ? '#121412' : '#171A17'");
    expect(s).toContain("borderColor: isDaylight ? '#121412' : '#262B26'");
    expect(s).not.toContain('backgroundColor: C.primary, borderRadius: R.hero');
    expect(s).toContain("A: { fg: '#4ADE80'");
    expect(s).toContain("B: { fg: '#FBBF24'");
    expect(s).toContain("C: { fg: '#F87171'");
    expect(s).toContain('width: 46, height: 46, borderRadius: 13');
    expect(s).toContain("t('grades.referenceStandard')");
    expect(flow).toContain('REFERENCE STANDARD');
    expect(s).toContain("t('grades.readOnlyBadge')");
    expect(flow).toContain('READ-ONLY');
  });
  it('live metadata line: real photo count + criteria state', () => {
    expect(s).toContain("t('grades.photosCriteria', { count: photos.length, criteria: current.description ? t('grades.criteriaConfigured') : t('grades.criteriaPending') })");
    expect(flow).toContain('{count} reference photos · {criteria}');
    expect(flow).toContain('Criteria configured');
    expect(flow).toContain('Criteria pending');
  });
  it('QM owns grades setup — zero QE copy remains', () => {
    expect(s).toContain("t('grades.qmSetupLabel')");
    expect(flow).toContain('QM setup pending:');
    expect(s).toContain("t('grades.qmSetupBody')");
    expect(flow).toContain('Quality Manager adds criteria & photos on Web → Grades.');
    expect(s).toContain("t('grades.notConfigured', { grade: tab })");
    expect(flow).toContain('QM setup pending.');
    expect(s).toContain("t('grades.awaitingQm')");
    expect(flow).toContain('Awaiting QM upload');
    expect(s).toContain("t('grades.photoSlotA11y', { slot })");
    expect(flow).toContain('awaiting QM upload');
    expect(s).toContain("t('grades.uploadWebHint')");
    expect(flow).toContain('QM adds golden Grade A/B/C reference photos from Web → Grades.');
    expect(s).not.toContain('QE adds');
    expect(s).not.toContain('Awaiting QE');
    expect(s).not.toContain('awaiting QE');
    expect(s).not.toContain('QE setup pending');
    expect(s).not.toContain('FIXED');
  });
  it('draft CTA is lime with black text; selected state confirmed', () => {
    expect(s).toContain('backgroundColor: C.primary,');
    expect(s).toContain('color: C.onPrimary');
    expect(s).toContain("t('grades.selectedForInspection')");
    expect(flow).toContain('Selected for this inspection');
    expect(flow.match(/Reference only/g)).toHaveLength(1);
    expect(s).toContain("t('grades.referenceOnlyNote')");
    expect(flow).toContain('Reference only — backend decides final inspection status.');
  });
});

describe('grades gallery + overview (real data only)', () => {
  it('header count pill uses real photos.length', () => {
    expect(s).toContain("t('grades.referencePhotos')");
    expect(flow).toContain('REFERENCE PHOTOS');
    expect(s).toContain("t('grades.uploadedCount', { count: photos.length })");
    expect(flow).toContain('{count} uploaded');
  });
  it('empty state is 2 dashed slots + Monitor upload hint, no fake photos', () => {
    expect(s).toContain('[1, 2].map((slot)');
    expect(s).toContain("borderStyle: 'dashed'");
    expect(s).toContain('<IconTile name="tv"');
    expect(s).toContain("t('grades.uploadWebTitle')");
    expect(flow).toContain('Upload via Web Portal');
  });
  it('overview rows show live per-grade counts and switch tabs', () => {
    expect(s).toContain('g?.reference_photos?.length ?? 0');
    expect(s).toContain("t('grades.photosCount', { count, active: viewing ? t('grades.activeViewSuffix') : '' })");
    expect(flow).toContain('{count} photos{active}');
    expect(flow).toContain(' · active view');
    expect(s).toContain("t('grades.viewing')");
    expect(flow).toContain('Viewing');
    expect(s).toContain("t('grades.tap')");
    expect(flow).toContain('Tap ›');
  });
  it('preserve fetch/cache/PATCH/sticky footer/photo preview wiring', () => {
    expect(s).toContain("api<any>('/surface-grades')");
    expect(s).toContain('KEYS.gradesCache');
    expect(s).toContain('`/inspections/${draft.serverId}`');
    expect(s).toContain("method: 'PATCH'");
    expect(s).toContain('<StickyFooter>');
    expect(s).toContain("pathname: '/image-preview'");
    expect(s).toContain('<AuthImage');
  });
});
