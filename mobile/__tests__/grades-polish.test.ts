import * as fs from 'fs';
import * as path from 'path';

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const s = read('app/grades.tsx');

describe('grades segmented track (invisible active tab fix)', () => {
  it('active pill obsidian in Daylight, white in Obsidian — never C.nested on C.card', () => {
    expect(s).toContain("backgroundColor: active ? (isDaylight ? C.obsidian : C.white) : 'transparent'");
    expect(s).toContain('const activeText = isDaylight ? C.white : C.onNested');
    expect(s).not.toContain('tab === code ? C.nested : C.card');
    expect(s).not.toContain('height: 72');
  });
  it('track + touch target + dot contrast per theme', () => {
    expect(s).toContain('backgroundColor: C.card2');
    expect(s).toContain('minHeight: 40');
    expect(s).toContain('hitSlop={4}');
    expect(s).toContain('isDaylight ? GRADE_COLORS_ON_DARK[code] : GRADE_COLORS[code]');
  });
  it('browsing a tab still does not select the grade', () => {
    expect(s).toContain('onPress={() => setTab(code)}');
    expect(s).toContain('Select Grade ${tab} for this inspection');
  });
});

describe('grades hero copy dedupe', () => {
  it('single reference-only line lives in footer only', () => {
    expect(s).toContain('Compare the part surface with official A / B / C reference standards.');
    expect(s.match(/Reference only/g)).toHaveLength(1);
    expect(s).toContain('Reference only — backend decides final inspection status.');
  });
  it('READ-ONLY chip standalone, honest description fallback, lime-on-obsidian orb', () => {
    expect(s).toContain('READ-ONLY');
    expect(s).toContain('No criteria description configured yet — QE adds details on the Web Portal.');
    expect(s).toContain('backgroundColor: C.obsidian');
    expect(s).toContain('color: C.lime');
  });
});

describe('grades gallery + overview (real data only)', () => {
  it('header count pill uses real photos.length', () => {
    expect(s).toContain('REFERENCE PHOTOS');
    expect(s).toContain('{photos.length} uploaded');
  });
  it('empty state is 2 dashed slots + Monitor upload hint, no fake photos', () => {
    expect(s).toContain('[1, 2].map((slot)');
    expect(s).toContain("borderStyle: 'dashed'");
    expect(s).toContain('Awaiting QE upload');
    expect(s).toContain('<IconTile name="tv"');
    expect(s).toContain('Upload via Web Portal');
  });
  it('overview rows show live per-grade counts and switch tabs', () => {
    expect(s).toContain('g?.reference_photos?.length ?? 0');
    expect(s).toContain("{count} photos{viewing ? ' · active view' : ''}");
    expect(s).toContain('Viewing');
    expect(s).toContain('Tap ›');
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
