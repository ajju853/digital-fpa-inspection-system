/** Remaining mobile bugs (2026-12-27): grade-save blocker, submit
 * truthfulness, barcode Required contrast, hub UUID/double-lime,
 * review duplicate pills, detail check contrast, offline pills,
 * profile pending, checkpoint padding, DEF-014. */
import { existsSync, readFileSync } from 'fs';
import { join } from 'path';

const root = join(__dirname, '..');
const read = (p: string) => readFileSync(join(root, p), 'utf8');

describe('grade save blocker + summary capture', () => {
  it('Save grade disabled until a grade is selected, with reason', () => {
    const s = read('app/grades.tsx');
    expect(s).toContain('disabled={!draft.gradeId}');
    expect(s).toContain("t('grades.selectAboveNote')"); // '...viewing a tab does not select it.'
  });
  it('summary lists surface grade and offers select/capture actions', () => {
    const s = read('app/summary.tsx');
    expect(s).toContain("label: t('summary.surfaceGrade')");
    // Stacked fallback buttons replaced by tappable Fix › rows (2026-12-28).
    expect(s).toContain("href: '/grades'");
    expect(s).toContain("href: '/barcode-photos'");
  });
});

describe('submit truthfulness', () => {
  const s = read('app/submit.tsx');
  it('pending checkpoints never read as All OK', () => {
    expect(s).toContain('pendingCount');
    expect(s).toContain("t('submit.notMarked', { count: pendingCount })"); // '{count} checkpoint(s) not marked yet'
    expect(s).toContain("pendingCount ? 'clock' : 'checkCircle'");
  });
  it('submit disabled while blocked; no duplicate "barcode barcode"', () => {
    expect(s).toContain('disabled={!!blockedReason}');
    expect(s).not.toContain('barcode photo(s) first');
  });
  it('back falls back to summary with no history', () => {
    expect(s).toContain("goBackOrHome(router, '/summary')");
  });
});

describe('barcode Required contrast/padding', () => {
  it('Required pill is bright amber + black text, padded', () => {
    const s = read('app/barcode-photos.tsx');
    expect(s).toContain('s.present ? C.amberBg : C.amber');
    expect(s).toContain('paddingHorizontal: 12, paddingVertical: 6');
  });
});

describe('hub UUID + double lime', () => {
  const s = read('app/(tabs)/index.tsx');
  it('no UUID fragments in hub labels', () => {
    expect(s).not.toContain('id.slice(0, 8)');
    expect(s).toContain('draftLabel');
  });
  it('Scan CTA is nested-white under the lime hero (bordered for Daylight)', () => {
    expect(s).toContain('backgroundColor: C.nested, borderWidth: 1, borderColor: C.border, flexDirection');
    expect(s).not.toContain("fontSize: 16.5, fontWeight: '800' }}>Scan Machine QR</Text>\n              <Text style={{ color: C.onPrimary");
  });
});

describe('review duplicate pills + tab clearance', () => {
  it('evidence tiles only, no duplicate INT/EXT/BIN pill row', () => {
    const s = read('app/(tabs)/pending.tsx');
    expect(s).toContain('EVIDENCE_SLOTS.map');
    expect(s).not.toContain('· detail');
    expect(s).toContain("hasOpen ? C.amberBg");
  });
  it.each(['app/(tabs)/index.tsx', 'app/(tabs)/history.tsx', 'app/(tabs)/pending.tsx'])(
    '%s clears the floating tab bar incl. raised orb', (f) => {
      expect(read(f)).toContain('paddingBottom: tabBarInset');
    });
});

describe('detail green check + padding', () => {
  it('OK/NG icons use AA dark variants on their tints', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).toContain("color={isOk ? C.okDark : isNg ? C.ngDark : C.faint}");
    expect(s).not.toContain('id.slice(0, 8)');
  });
  it('settings + checkpoint use tight top padding', () => {
    expect(read('app/settings.tsx')).toContain('paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.md');
    expect(read('app/checkpoint/[id].tsx')).toContain('paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.md');
  });
});

describe('offline sync + profile pending + scan back + DEF-014', () => {
  it('sync muted/disabled at 0, back header, missing pills capped', () => {
    const s = read('app/offline-drafts.tsx');
    expect(s).toContain('disabled={!pending || busy}');
    expect(s).toContain("t('offline.title')"); // 'Offline drafts'
    expect(s).toContain('slice(0, 3)');
    expect(s).toContain("t('offline.moreMissing', { count: missingItems(item).length - 3 })"); // '+{count} more missing'
  });
  it('profile pending stat is amber, not alarm-white', () => {
    const s = read('app/(tabs)/profile.tsx');
    expect(s).toContain("backgroundColor: highlight ? C.amberBg : 'transparent'"); // grouped KPI card
  });
  it('scan is a tab with no back arrow; no root profile shadow (DEF-014)', () => {
    expect(read('app/(tabs)/scan.tsx')).not.toContain('ScreenHeader');
    expect(read('app/scan-qr.tsx')).toContain('<Redirect href="/(tabs)/scan" />');
    expect(read('app/profile.tsx')).toContain('<Redirect href="/(tabs)/profile" />');
    expect(existsSync(join(root, 'app/(tabs)/profile.tsx'))).toBe(true);
  });
});
