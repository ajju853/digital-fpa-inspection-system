/** Daylight/safe-area UI audit fixes: status bar, insets, tap targets,
 * grade colours following the live palette, OK/NG daylight contrast. */
import * as fs from 'fs';
import * as path from 'path';
import { C, applyThemeMode } from '../src/theme';
import { GRADE_COLORS, GRADE_COLORS_ON_DARK, GRADE_TINTS } from '../src/lib/grades';
import { okNgSelectionStyle } from '../src/lib/checklist';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');

describe('daylight + safe-area audit fixes', () => {
  afterEach(() => applyThemeMode('obsidian'));

  it('grade colours follow the live palette instead of freezing Obsidian values', () => {
    applyThemeMode('obsidian');
    expect(GRADE_COLORS.A).toBe('#4ADE80');
    applyThemeMode('daylight');
    // Daylight AA variants — the frozen obsidian greens/ambers were ~1.6:1 on white.
    expect(GRADE_COLORS.A).toBe(C.okDark);
    expect(GRADE_COLORS.B).toBe(C.amberDark);
    expect(GRADE_COLORS_ON_DARK.C).toBe(C.ngDark);
    expect(GRADE_TINTS.A).toBe(C.okBg);
    expect(GRADE_COLORS.C).toBe('#FF3B30'); // spec red stays exact
  });

  it('selected NG text is C.onNg (white on daylight #DC2626, black on obsidian #FF3B30)', () => {
    applyThemeMode('daylight');
    expect(okNgSelectionStyle('NG', 'NG').textColor).toBe('#FFFFFF');
    expect(okNgSelectionStyle('OK', 'OK').textColor).toBe('#121412');
    applyThemeMode('obsidian');
    expect(okNgSelectionStyle('NG', 'NG').textColor).toBe('#121412');
    expect(read('src/components/okng.tsx')).toContain('s.textColor');
  });

  it('headerless result/splash screens respect safe-area insets', () => {
    expect(read('app/success.tsx')).toContain('paddingTop: insets.top + S.xl');
    expect(read('app/success.tsx')).toContain('paddingBottom: insets.bottom + S.xl');
    expect(read('app/rejection.tsx')).toContain('paddingTop: insets.top + S.lg');
    expect(read('app/rejection.tsx')).toContain('paddingBottom: insets.bottom + S.xl');
    expect(read('app/image-preview.tsx')).toContain('paddingBottom: Math.max(insets.bottom, S.md)');
    expect(read('app/offline-drafts.tsx')).toContain('paddingBottom: insets.bottom + 40');
  });

  it('login footer server link is a >=44pt tap target; forgot spinner is visible on obsidian CTA', () => {
    expect(read('app/login.tsx')).toContain('gap: 7, flexShrink: 1, minHeight: 44');
    expect(read('app/forgot-password.tsx')).toContain('<ActivityIndicator color={C.white}');
  });

  it('barcode value column keeps >=150pt at 360 wide (badge/Edit wrap instead of squeezing)', () => {
    const s = read('app/barcode-verify.tsx');
    expect(s).toContain('minWidth: 150');
    expect(s).toContain('flexWrap:');
  });
});
