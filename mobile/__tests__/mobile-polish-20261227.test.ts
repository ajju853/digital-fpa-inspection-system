/** Mobile polish sweep 2026-12-27: alerts naming, home ring label,
 * single scan route (no jsQR/CDN), history chips + review filter,
 * area legend, tab back arrows, error/empty, image placeholder,
 * checkpoint grade loading/error, badge contrast, hi/mr overflow. */
import { existsSync, readFileSync, readdirSync, statSync } from 'fs';
import { join } from 'path';
import { BOTTOM_TABS } from '../src/lib/tabs';

const root = join(__dirname, '..');
const read = (f: string) => readFileSync(join(root, f), 'utf8');
function walk(dir: string): string[] {
  return readdirSync(join(root, dir)).flatMap((n) => {
    const rel = `${dir}/${n}`;
    return statSync(join(root, rel)).isDirectory() ? walk(rel) : [rel];
  });
}

describe('alerts naming not duplicated', () => {
  it('tab label is short Alerts (Notifications truncates at 320-390pt); screen title stays Notifications', () => {
    expect(BOTTOM_TABS.map((t) => t.title)).toContain('Alerts');
    expect(BOTTOM_TABS.map((t) => t.title)).not.toContain('Notifications');
    expect(read('app/(tabs)/notifications.tsx')).toContain("{t('tabs.notifications')}</Text>");
    expect(read('app/alerts.tsx')).toContain("title={t('alerts.title')}");
    // Localized short tab label key (Alerts) in the tab layout.
    expect(read('app/(tabs)/_layout.tsx')).toContain("notifications: 'tabs.alerts'");
  });
});

describe('home ring labelled + area legend', () => {
  const home = read('app/(tabs)/index.tsx');
  it('ring shows done/total with DONE TODAY label', () => {
    expect(home).toContain('{doneToday}/{today.length}');
    expect(home).toContain("{t('home.today')}</Text>"); // TODAY ring label
  });
  it('area counts carry Approved/Pending/Rejected legend', () => {
    expect(home).toContain("['ok', 'status.APPROVED', health.approved]");
    expect(home).toContain("['amber', 'status.PENDING', health.pending]");
    expect(home).toContain("['ng', 'status.REJECTED', health.rejected]");
    expect(read('app/areas.tsx')).toContain("t('status.REJECTED'), health.rejected");
  });
});

describe('single scan route, offline, no jsQR/CDN', () => {
  it('no duplicate stack scan route; pushes go to the tab', () => {
    expect(read('app/scan-qr.tsx')).toContain('<Redirect href="/(tabs)/scan" />');
    expect(existsSync(join(root, 'app/(tabs)/scan.tsx'))).toBe(true);
    for (const f of [...walk('app'), ...walk('src')]) {
      expect(read(f)).not.toContain("'/scan-qr'");
    }
  });
  it('no jsQR or CDN script anywhere in app/src (offline-safe)', () => {
    for (const f of [...walk('app'), ...walk('src')]) {
      const s = read(f);
      expect(s).not.toMatch(/jsQR|cdn\.|unpkg|jsdelivr/i);
    }
    // Manual entry is the offline fallback in the scanner.
    expect(read('src/components/scanner.tsx')).toContain("t('scanner.enterManually')");
    // expo-camera (whose web build loads a QR decoder from a CDN at
    // module load) is imported only by the native camera wrapper;
    // web resolves the stub and never bundles it.
    for (const f of [...walk('app'), ...walk('src')]) {
      if (f === 'src/components/cameraView.tsx') continue;
      expect(read(f)).not.toContain("from 'expo-camera'");
    }
    expect(read('src/components/cameraView.web.tsx')).not.toContain("from 'expo-camera'");
  });
  it('scan tab has no back arrow; hidden pending tab does', () => {
    expect(read('app/(tabs)/scan.tsx')).not.toContain('arrowLeft');
    expect(read('app/(tabs)/pending.tsx')).toContain("accessibilityLabel={t('pending.goBack')}");
  });
});

describe('history chips + review filter', () => {
  const h = read('app/(tabs)/history.tsx');
  it('chips are horizontal scrollable pills with count badge, no eggs', () => {
    expect(h).toContain('<ScrollView horizontal');
    expect(h).toContain('height: 36');
    expect(h).not.toContain('flex: 1, minHeight: 48');
    expect(h).toContain("placeholder={t('history.searchPlaceholder')}");
    expect(h).not.toContain('Draft · ${draftLabel');
  });
  it('Review includes pending + submitted, empty state is filter-aware', () => {
    expect(h).toContain("'UNDER_REVIEW,SUBMITTED,PENDING'");
    expect(h).toContain("actionTitle={t('shared.showAll')}");
  });
});

describe('error and empty never double-render', () => {
  it.each([
    'app/(tabs)/notifications.tsx', 'app/(tabs)/history.tsx',
    'app/(tabs)/pending.tsx', 'app/areas.tsx', 'app/machines.tsx',
    'app/part-info.tsx', 'app/grades.tsx',
  ])('%s guards empty state with error', (f) => {
    // part-info: offline error banner + cached parts still list/search,
    // so its guard is `error && !parts.length ? null`.
    expect(read(f)).toMatch(/error (&& !parts\.length )?\? null/);
  });
});

describe('image placeholder/error + checkpoint grades', () => {
  it('Auth/Vault images render labelled placeholder on failure', () => {
    expect(read('src/components/AuthImage.tsx')).toContain("label={t('img.photoUnavailable')}");
    expect(read('src/components/AuthImage.tsx')).toContain('onError');
    expect(read('src/components/VaultImage.tsx')).toContain('ImagePlaceholder');
    expect(read('app/golden-compare.tsx')).toContain("label={t('golden.photoUnavailable')}");
  });
  it('checkpoint grades show loading/error, not fake not-configured', () => {
    const s = read('app/checkpoint/[id].tsx');
    expect(s).toContain('gradesLoading');
    expect(s).toContain('gradesError');
    expect(s).not.toContain(".catch(() => {})");
  });
});

describe('badge contrast + hi/mr overflow', () => {
  it('tab badge is obsidian text on red (AA), not white', () => {
    // Theme-aware token: obsidian #121412 on #FF3B30, daylight white
    // on #DC2626 (both AA; see src/theme.ts onNg comments).
    expect(read('app/(tabs)/_layout.tsx'))
      .toContain('tabBarBadgeStyle: { backgroundColor: C.ng, color: C.onNg');
    const theme = read('src/theme.ts');
    expect(theme).toContain("onNg: '#121412'");
    expect(theme).toContain("onNg: '#FFFFFF'");
  });
  it('buttons and OK/NG labels wrap to two lines and can shrink', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui.match(/numberOfLines=\{2\}/g)?.length).toBeGreaterThanOrEqual(2);
    const okng = read('src/components/okng.tsx');
    expect(okng).toContain('numberOfLines={2}');
    expect(okng).toContain('minWidth: 0');
    expect(read('app/checkpoint/[id].tsx')).toContain('flex: 1, minWidth: 0');
  });
  it('card/menu titles wrap instead of truncating to one line', () => {
    expect(read('app/(tabs)/profile.tsx')).toContain('numberOfLines={2} ellipsizeMode="tail">{label}');
    // Settings rows carry i18n labelKeys, rendered through t().
    expect(read('app/settings.tsx')).toContain('numberOfLines={2} ellipsizeMode="tail">{t(labelKey)}');
  });
});
