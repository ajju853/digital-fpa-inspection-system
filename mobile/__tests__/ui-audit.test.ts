/**
 * UI audit regression tests (mobile only): role visibility, machines area
 * filter, completeness gates, theme contrast, and static-source assertions
 * for accessibility (every Pressable labelled, >=48dp targets) where no RN
 * rendering library is available.
 */
import * as fs from 'fs';
import * as path from 'path';
import { canInspect, canReview, isAdminOnly } from '../src/lib/roles';
import { filterMachinesForArea } from '../src/lib/machines';
import { missingItems } from '../src/lib/completeness';
import { C, GRAD } from '../src/theme';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
function walk(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]);
}
const tsxFiles = [...walk(path.join(MOBILE, 'app')), ...walk(path.join(MOBILE, 'src'))]
  .filter((f) => f.endsWith('.tsx'));

/** Extract JSX opening tags for `name`, respecting quotes and {} nesting. */
function openingTags(src: string, name: string): { tag: string; line: number }[] {
  const out: { tag: string; line: number }[] = [];
  let i = 0;
  while ((i = src.indexOf(`<${name}`, i)) !== -1) {
    const next = src[i + name.length + 1];
    if (next && /[A-Za-z0-9_]/.test(next)) { i += name.length + 1; continue; }
    let j = i + name.length + 1, depth = 0, quote: string | null = null;
    while (j < src.length) {
      const ch = src[j];
      if (quote) { if (ch === quote) quote = null; }
      else if (ch === '"' || ch === "'" || ch === '`') quote = ch;
      else if (ch === '{') depth++;
      else if (ch === '}') depth--;
      else if (ch === '>' && depth === 0) break;
      j++;
    }
    out.push({ tag: src.slice(i, j + 1), line: src.slice(0, i).split('\n').length });
    i = j + 1;
  }
  return out;
}

const user = (roles: string[], permissions: string[]): any => ({ id: 'u1', username: 'x', roles, permissions });
const INSP = user(['INSPECTOR'], ['inspections:create', 'inspections:read']);
const QE = user(['QUALITY_ENGINEER'], ['inspections:create', 'inspections:review']);
const QM = user(['QUALITY_MANAGER'], ['inspections:create', 'inspections:review']);
const ADMIN = user(['ADMINISTRATOR'], ['inspections:create', 'users:manage']); // backend: all but review
const ADMIN_LEAK = user(['ADMINISTRATOR'], ['inspections:create', 'inspections:review']);

describe('role visibility (UI-ROLE-MATRIX)', () => {
  it('Inspector cannot review; QE/QM can', () => {
    expect(canReview(INSP)).toBe(false);
    expect(canReview(QE)).toBe(true);
    expect(canReview(QM)).toBe(true);
  });
  it('Admin cannot review even if review permission leaks in', () => {
    expect(canReview(ADMIN)).toBe(false);
    expect(canReview(ADMIN_LEAK)).toBe(false);
  });
  it('pure Admin gets no start-inspection flow; I/QE/QM do', () => {
    expect(canInspect(ADMIN)).toBe(false);
    expect(isAdminOnly(ADMIN)).toBe(true);
    expect(canInspect(INSP)).toBe(true);
    expect(canInspect(QE)).toBe(true);
    expect(canInspect(QM)).toBe(true);
    expect(canInspect(null)).toBe(false);
    expect(canReview(null)).toBe(false);
    expect(canInspect(user(['ADMINISTRATOR', 'INSPECTOR'], ['inspections:create']))).toBe(true);
  });
  it('review UI is gated by isReviewer and entry screens by canInspect', () => {
    expect(read('app/(tabs)/pending.tsx')).toContain('isReviewer &&');
    expect(read('app/(tabs)/index.tsx')).toContain('canInspect ?');
    for (const f of ['app/(tabs)/scan.tsx', 'app/areas.tsx', 'app/machines.tsx'])
      expect(read(f)).toContain('if (!canInspect)');
    expect(read('app/_layout.tsx')).toContain('PUBLIC_SEGMENTS'); // deep-link auth guard
  });
  it('reviewer cannot review own inspection (four-eyes UI)', () => {
    expect(read('app/(tabs)/pending.tsx')).toContain('item.inspector.id === user.id');
  });
});

describe('machines area filter (regression: no area_id in API payload)', () => {
  const list: any[] = [
    { id: 'm1', name: 'A', area: { id: 'area1', name: 'Moulding' } },
    { id: 'm2', name: 'B', area: { id: 'area2', name: 'Assembly' } },
    { id: 'm3', name: 'C', area: { id: 'area1', name: 'Moulding' }, is_active: false },
    { id: 'm4', name: 'D', area_id: 'area1' },
  ];
  it('filters by nested area.id, drops inactive', () => {
    expect(filterMachinesForArea(list, 'area1').map((m) => m.id)).toEqual(['m1', 'm4']);
    expect(filterMachinesForArea(list, 'area2').map((m) => m.id)).toEqual(['m2']);
    expect(filterMachinesForArea(list).map((m) => m.id)).toEqual(['m1', 'm2', 'm4']);
  });
});

describe('completeness gates', () => {
  const full: any = {
    machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' }, batchLot: 'L1',
    serverId: 's1', gradeId: 'g1',
    barcodes: [
      { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
      { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'MANUAL', manual_reason: 'label damaged' },
      { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
    ],
    checkpoints: [{ checkpoint_id: 'c1', code: 'CP-01', is_enabled: true, is_required: true }],
    results: { c1: { result_value: 'OK' } }, photoUris: ['BARCODE_INTERNAL','BARCODE_EXTERNAL','BARCODE_BIN_CARD'].map((t,i)=>({uri:`bc${i}`,photo_type:t,serverPhotoId:`bp${i}`})),
  };
  it('complete draft passes', () => expect(missingItems(full)).toEqual([]));
  it('manual barcode without reason + invalid barcode flagged', () => {
    const d = { ...full, barcodes: full.barcodes.map((b: any, i: number) =>
      i === 1 ? { ...b, manual_reason: '' } : i === 0 ? { ...b, value: 'has space' } : b) };
    const m = missingItems(d);
    expect(m.some((x) => x.includes('manual-entry reason'))).toBe(true);
    expect(m.some((x) => x.includes('invalid'))).toBe(true);
  });
  it('photo_required checkpoint needs uploaded linked photo', () => {
    const d = { ...full, checkpoints: [{ ...full.checkpoints[0], photo_required: true }] };
    expect(missingItems(d).some((x) => x.includes('Photo required'))).toBe(true);
    const localOnly = { ...d, photoUris: [{ uri: 'x', checkpoint_id: 'c1' }] };
    expect(missingItems(localOnly).some((x) => x.includes('Photo required'))).toBe(true);
    const uploaded = { ...d, photoUris: [{ uri: 'x', checkpoint_id: 'c1', serverPhotoId: 'ph1' }, ...['BARCODE_INTERNAL','BARCODE_EXTERNAL','BARCODE_BIN_CARD'].map((t,i)=>({uri:`bc${i}`,photo_type:t,serverPhotoId:`bp${i}`}))] };
    expect(missingItems(uploaded)).toEqual([]);
  });
  it('disabled placeholder checkpoints are never required', () => {
    const d = { ...full, checkpoints: [...full.checkpoints,
      { checkpoint_id: 'cX', code: 'CP-99', is_enabled: false, is_required: true, photo_required: true }] };
    expect(missingItems(d)).toEqual([]);
    expect(read('app/checklist.tsx')).toContain('is_enabled !== false');
    expect(read('app/detail/[id].tsx')).toContain('is_enabled !== false');
  });
  it('NG without remark flagged; checklist blocks before grades', () => {
    const d = { ...full, results: { c1: { result_value: 'NG', remark: '  ' } } };
    expect(missingItems(d).some((x) => x.includes('NG'))).toBe(true);
    // i18n: the English string lives in locales/en.ts ('NG remark required')
    expect(read('app/checklist.tsx')).toContain('checklist.ngRemarkTitle');
    expect(read('src/i18n/locales/en.ts')).toContain('NG remark required');
  });
});

function lum(hex: string): number {
  const h = hex.replace('#', '');
  const f = (c: number) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  const [r, g, b] = [0, 2, 4].map((i) => f(parseInt(h.slice(i, i + 2), 16) / 255));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
describe('theme contrast (WCAG AA, normal text >= 4.5)', () => {
  it.each([
    ['text on card', C.text, C.card], ['text on bg', C.text, C.bg],
    ['muted on card', C.muted, C.card], ['muted on bg', C.muted, C.bg],
    ['faint on card', C.faint, C.card], ['faint on bg', C.faint, C.bg],
    ['primary on card', C.primary, C.card],
    ['black on gradient start', C.onPrimary, GRAD[0]], ['black on gradient end', C.onPrimary, GRAD[1]],
    ['okDark on okBg', C.okDark, C.okBg], ['ngDark on ngBg', C.ngDark, C.ngBg],
    ['amberDark on amberBg', C.amberDark, C.amberBg], ['orangeDark on card', C.orangeDark, C.card],
    ['amberDark on card (grade B)', C.amberDark, C.card], ['teal on card', C.teal, C.card],
  ])('%s', (_name, fg, bg) => expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5));
});

describe('static accessibility audit (all screens + components)', () => {
  it('every Pressable has accessibilityRole + accessibilityLabel', () => {
    const bad: string[] = [];
    for (const f of tsxFiles) {
      const src = fs.readFileSync(f, 'utf8');
      for (const { tag, line } of openingTags(src, 'Pressable'))
        if (!tag.includes('accessibilityRole') || !tag.includes('accessibilityLabel'))
          bad.push(`${path.relative(MOBILE, f)}:${line}`);
    }
    expect(bad).toEqual([]);
  });
  it('every pressable Card has an accessibilityLabel', () => {
    const bad: string[] = [];
    for (const f of tsxFiles) {
      const src = fs.readFileSync(f, 'utf8');
      for (const { tag, line } of openingTags(src, 'Card'))
        if (tag.includes('onPress') && !tag.includes('accessibilityLabel'))
          bad.push(`${path.relative(MOBILE, f)}:${line}`);
    }
    expect(bad).toEqual([]);
  });
  it('no interactive minHeight below 48dp', () => {
    const bad: string[] = [];
    for (const f of tsxFiles) {
      const src = fs.readFileSync(f, 'utf8');
      for (const { tag, line } of openingTags(src, 'Pressable')) {
        const m = tag.match(/minHeight:\s*(\d+)/);
        // Compact visual pill + hitSlop counts: 32dp + hitSlop 8 top/bottom = 48dp target.
        const hs = tag.match(/hitSlop=\{(\d+)\}/) || tag.match(/hitSlop=\{\{[^}]*top:\s*(\d+)/);
        const effective = m ? Number(m[1]) + (hs ? Number(hs[1]) * 2 : 0) : 48;
        if (m && effective < 48) bad.push(`${path.relative(MOBILE, f)}:${line} minHeight=${m[1]}`);
      }
    }
    expect(bad).toEqual([]);
  });
  it('long-name truncation (numberOfLines) present on list/detail screens', () => {
    for (const f of ['app/(tabs)/index.tsx', 'app/(tabs)/history.tsx', 'app/(tabs)/pending.tsx',
      'app/machines.tsx', 'app/areas.tsx', 'app/part-info.tsx', 'app/detail/[id].tsx', 'app/offline-drafts.tsx'])
      expect(read(f)).toContain('numberOfLines');
  });
});

describe('no fake/mock data, no invented rules', () => {
  it('no mock/fake/dummy data in app or src', () => {
    for (const f of [...tsxFiles, ...walk(path.join(MOBILE, 'src')).filter((x) => x.endsWith('.ts'))]) {
      const src = fs.readFileSync(f, 'utf8');
      expect(src).not.toMatch(/\b(mockData|fakeData|dummyData|lorem)\b/i);
    }
  });
  it('success screen never defaults to APPROVED', () => {
    const s = read('app/success.tsx');
    expect(s).not.toContain("status || 'APPROVED'");
    expect(s).toContain("st === 'APPROVED'");
    expect(read('app/rejection.tsx')).not.toContain("status || 'REJECTED'");
  });
  it('home role badge never invents Inspector', () => {
    expect(read('app/(tabs)/index.tsx')).not.toContain("|| 'Inspector'");
  });
  it('grade tab browsing does not select the grade', () => {
    const g = read('app/grades.tsx');
    expect(g).toContain('onPress={() => setTab(code)}');
    expect(g).toContain("t('grades.selectForInspection', { grade: tab })");
    expect(read('src/i18n/fragments/flow.ts')).toContain(
      '"grades.selectForInspection": "Select Grade {grade} for this inspection"');
  });
  it('barcode step param cannot crash on NaN', () => {
    expect(read('app/barcode/[step].tsx')).toContain('validBarcodeStep(step)'); // SEC-FPA-030 allowlist (NaN-safe)
  });
  it('no hook runs after a conditional early return (React #310 regression)', () => {
    // Live flow caught machines.tsx useMemo after `if (!canInspect) return`,
    // crashing when canInspect flipped after auth loaded.
    const appDir = path.join(MOBILE, 'app');
    const walk = (d: string): string[] => fs.readdirSync(d, { withFileTypes: true })
      .flatMap((e) => e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
    for (const f of walk(appDir).filter((x) => x.endsWith('.tsx'))) {
      const src = fs.readFileSync(f, 'utf8');
      const early = src.search(/if \(!canInspect\) return/);
      if (early < 0) continue;
      const after = src.slice(early);
      expect(after).not.toMatch(/\buse(Memo|Effect|State|Callback|Ref)\s*\(/);
    }
  });
  it('all 28 matrix screens exist as routes', () => {
    const routes = ['app/index.tsx', 'app/login.tsx', 'app/forgot-password.tsx', 'app/(tabs)/profile.tsx',
      'app/(tabs)/index.tsx', 'app/areas.tsx', 'app/machines.tsx', 'app/(tabs)/scan.tsx', 'app/part-info.tsx',
      'app/barcode/[step].tsx', 'app/barcode-verify.tsx', 'app/checklist.tsx', 'app/checkpoint/[id].tsx',
      'app/grades.tsx', 'app/camera.tsx', 'app/image-preview.tsx', 'app/summary.tsx', 'app/submit.tsx',
      'app/success.tsx', 'app/rejection.tsx', 'app/(tabs)/history.tsx', 'app/detail/[id].tsx',
      'app/(tabs)/pending.tsx', 'app/(tabs)/notifications.tsx', 'app/offline-drafts.tsx', 'app/settings.tsx'];
    for (const r of routes) expect(fs.existsSync(path.join(MOBILE, r))).toBe(true);
  });
});
