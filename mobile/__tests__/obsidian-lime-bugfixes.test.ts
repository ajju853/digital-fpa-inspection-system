import * as fs from 'fs';
import * as path from 'path';
import { C, statusBg, statusColor, statusTextColor } from '../src/theme';
import { GRADE_COLORS, GRADE_COLORS_ON_DARK } from '../src/lib/grades';
import { stripDuplicateFpaPrefix } from '../src/lib/format';

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

describe('cross-cutting colour semantics', () => {
  it('Grade C is red #FF3B30 everywhere', () => {
    expect(GRADE_COLORS.C).toBe('#FF3B30');
    expect(GRADE_COLORS_ON_DARK.C).toBe(C.ngDark);
    expect(read('app/(tabs)/pending.tsx')).toContain('C.ng'); // Grade C border = NG token (obsidian #FF3B30)
    expect(read('app/(tabs)/pending.tsx')).not.toContain('#5925DC');
  });
  it('Draft is neutral grey, never lime', () => {
    expect(statusColor('DRAFT')).toBe(C.slate);
    expect(statusTextColor('DRAFT')).toBe(C.muted);
    expect(statusBg('DRAFT')).toBe(C.slateBg);
    expect(statusColor('DRAFT')).not.toBe(C.primary);
  });
  it('duplicate FPA prefix collapses for display', () => {
    expect(stripDuplicateFpaPrefix('FPA FPA-2026-000001 approved')).toBe('FPA-2026-000001 approved');
    expect(stripDuplicateFpaPrefix('FPA-2026-000001 approved')).toBe('FPA-2026-000001 approved');
    expect(stripDuplicateFpaPrefix(null)).toBe('');
  });
});

describe('tab clearance + headers', () => {
  it('every tab screen keeps derived tab-bar bottom padding (=120 phones)', () => {
    for (const f of ['app/(tabs)/index.tsx', 'app/(tabs)/history.tsx', 'app/(tabs)/notifications.tsx', 'app/(tabs)/pending.tsx']) {
      expect(read(f)).toContain('paddingBottom: tabBarInset');
    }
    expect(read('app/(tabs)/profile.tsx')).toContain('paddingBottom: tabBarInset');
    expect(read('app/(tabs)/scan.tsx')).toContain('paddingBottom: tabBarInset');
  });
  it('checklist/settings/areas/grades/alerts use safe-area back header', () => {
    for (const f of ['app/checklist.tsx', 'app/settings.tsx', 'app/areas.tsx', 'app/alerts.tsx']) {
      expect(read(f)).toContain('<ScreenHeader');
    }
    // grades: unified industrial header (38x38 back + safe-area inset)
    const g = read('app/grades.tsx');
    expect(g).toContain('width: 38, height: 38, borderRadius: 12');
    expect(g).toContain('paddingTop: insets.top + 8');
    expect(g).toContain("accessibilityLabel={t('flow.goBack')}");
    expect(read('src/components/ui.tsx')).toContain('insets.top + 8');
    expect(read('src/components/ui.tsx')).toContain("accessibilityLabel={t('ui.goBack')}");
  });
});

describe('scanner / voice / language', () => {
  it('web scanner: no CameraView, no Use camera toggle, merged pick fallback', () => {
    const s = read('src/components/scanner.tsx');
    expect(s).toContain("Platform.OS !== 'web' && !showManual");
    expect(s).toContain('manualFooter'); // back-compat prop retained
    expect(read('app/(tabs)/scan.tsx')).toContain('onPickFallback=');
  });
  it('language switchers labelled + lime highlight; voice record initial', () => {
    expect(read('src/components/LanguageSelector.tsx')).toContain('भाषा');
    expect(read('src/components/LanguageSelector.tsx')).toContain('backgroundColor: selected ? C.primary');
    expect(read('src/components/VoiceRemarkPanel.tsx')).toContain("t('voice.record')");
    expect(read('src/components/VoiceRemarkPanel.tsx')).not.toContain("selected ? '#fff'");
    expect(read('src/i18n/locales/en.ts')).toContain("'voice.record': 'Record voice remark'");
  });
});

describe('sticky footers + truthful counts', () => {
  it('barcode-photos/checkpoint/submit/settings use StickyFooter', () => {
    for (const f of ['app/barcode-photos.tsx', 'app/checkpoint/[id].tsx', 'app/submit.tsx', 'app/settings.tsx']) {
      expect(read(f)).toContain('<StickyFooter>');
    }
    expect(read('app/submit.tsx')).toContain('blockedReason');
  });
  it('review count uses backend total else shown label; evidence pills present', () => {
    const s = read('app/(tabs)/pending.tsx');
    expect(s).toContain('d?.total');
    expect(s).toContain("t('pending.shownMoreA11y', { count: items.length })");
    expect(s).toContain('EVIDENCE_SLOTS.map');
  });
  it('hub has one filter row + TODAY; offline separates queued/drafts with missing pills', () => {
    const hub = read('app/(tabs)/index.tsx');
    expect(hub).not.toContain('PILLS');
    expect(hub).toContain("{t('home.today')}</Text>");
    const off = read('app/offline-drafts.tsx');
    expect(off).toContain("t('offline.queuedHeader', { count: queuedDrafts.length })");
    expect(off).toContain("t('offline.draftsHeader', { count: plainDrafts.length })");
    expect(off).toContain("t('offline.missingChip', { item: missingText(m, t) })");
  });
  it('barcode verify has visible Edit label + pencil; dev URL consistent', () => {
    const s = read('app/barcode-verify.tsx');
    expect(s).toContain("{t('barcodeVerify.edit')}</Text>");
    expect(s).toContain('name="pencil"');
    // Dev-server help copy (incl. the example LAN IP) lives in the
    // i18n fragment now; settings renders it via t().
    expect(read('app/settings.tsx')).toContain("t('settings.devHelp', { base: DEFAULT_BASE })");
    expect(read('src/i18n/fragments/core.ts')).toContain('192.168.1.20');
    expect(read('src/i18n/fragments/core.ts')).not.toContain('192.168.1.10');
  });
});
