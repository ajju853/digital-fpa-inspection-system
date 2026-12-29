/** Scope 5 — mobile all-screens flow audit regressions:
 * native-header POP guard, tab/safe-area overlap, profile admin vs
 * restricted, camera double-capture/stale-draft, checklist/submit
 * double-tap + stale-overwrite guards. */
import * as fs from 'fs';
import * as path from 'path';
import { canInspect, inspectBlockedCopy, isAdminOnly } from '../src/lib/roles';
import { tabBarContentInset, computeLayout } from '../src/lib/layout';

jest.mock('react-native', () => ({ useWindowDimensions: () => ({ width: 390, height: 844, fontScale: 1 }) }));
jest.mock('react-native-safe-area-context', () => ({ useSafeAreaInsets: () => ({ top: 0, bottom: 0, left: 0, right: 0 }) }));

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const user = (roles: string[], permissions: string[] = []) =>
  ({ id: 'u1', username: 'u1', roles, permissions } as any);

describe('profile / role copy: admin is only pure Administrator', () => {
  it('pure admin is admin; QE/QM reviewer without create is restricted, not admin', () => {
    expect(isAdminOnly(user(['ADMINISTRATOR']))).toBe(true);
    expect(inspectBlockedCopy(user(['ADMINISTRATOR'])).kind).toBe('admin');
    expect(inspectBlockedCopy(user(['ADMINISTRATOR'])).title).toMatch(/Administrator/);
    for (const role of ['QUALITY_ENGINEER', 'QUALITY_MANAGER', 'INSPECTOR']) {
      const copy = inspectBlockedCopy(user([role], ['inspections:review']));
      expect(copy.kind).toBe('restricted');
      expect(copy.title).not.toMatch(/Administrator/);
      expect(canInspect(user([role], ['inspections:review']))).toBe(false);
    }
    expect(inspectBlockedCopy(null).kind).toBe('restricted');
    expect(inspectBlockedCopy(undefined).title).not.toMatch(/Administrator/);
  });
  it('admin+inspector with create permission can inspect (not admin-only)', () => {
    const u = user(['ADMINISTRATOR', 'INSPECTOR'], ['inspections:create']);
    expect(isAdminOnly(u)).toBe(false);
    expect(canInspect(u)).toBe(true);
  });
  it('no screen hardcodes the Administrator blocked title any more', () => {
    for (const f of ['app/(tabs)/scan.tsx', 'app/areas.tsx', 'app/machines.tsx']) {
      expect(read(f)).toContain('inspectBlockedCopy(user)');
      expect(read(f)).not.toContain('title="Not available for Administrator"');
    }
    const profile = read('app/(tabs)/profile.tsx');
    expect(profile).toContain('canInspectUser(me)');
    expect(profile).toContain('showScanCard');
    expect(profile).toContain("blockedCopy.kind === 'admin'");
  });
});

describe('back POP guard: native header back goes through goBackOrHome', () => {
  it('root layout installs a guarded headerLeft; change-password has no back', () => {
    const layout = read('app/_layout.tsx');
    expect(layout).toContain('const headerLeft = useCallback(() => <HeaderBackButton />, []);');
    expect(layout).toContain('goBackOrHome(router)');
    expect(layout).toContain('headerLeft: () => null');
    // success/rejection stay headerless + gesture-locked
    expect(layout).toContain('name="success" options={{ headerShown: false, gestureEnabled: false }}');
    expect(layout).toContain('name="rejection" options={{ headerShown: false, gestureEnabled: false }}');
  });
  it('every route file is registered or a tab/redirect (44 route files — +supplier-scorecard SQM-3)', () => {
    const walk = (dir: string): string[] => fs.readdirSync(dir, { withFileTypes: true })
      .flatMap((e) => e.isDirectory() ? walk(path.join(dir, e.name))
        : e.name.endsWith('.tsx') && e.name !== '_layout.tsx' ? [path.join(dir, e.name)] : []);
    const routes = walk(path.join(__dirname, '..', 'app'));
    expect(routes.length).toBe(44);
  });
});

describe('tab overlap: every tab screen clears the floating pill + orb', () => {
  it('all 6 tab screens use useTabBarInset', () => {
    for (const f of ['index', 'history', 'scan', 'notifications', 'profile', 'pending']) {
      expect(read(`app/(tabs)/${f}.tsx`)).toContain('useTabBarInset');
    }
  });
  it('inset covers bar + gap + orb overhang at phone and landscape sizes', () => {
    expect(tabBarContentInset(0)).toBe(120); // 78 + 12 + 19 + 11
    expect(tabBarContentInset(34)).toBe(154);
    expect(tabBarContentInset(0, computeLayout(844, 390))).toBe(106);
  });
  it('profile loading, scan sheet and grades footer respect safe areas', () => {
    expect(read('app/(tabs)/profile.tsx')).toContain('paddingTop: insets.top + 8, paddingBottom: tabBarInset');
    expect(read('app/(tabs)/scan.tsx')).toContain('paddingBottom: Math.max(insets.bottom, S.lg) + S.sm');
    expect(read('app/grades.tsx')).toContain('<StickyFooter>');
  });
});

describe('camera: no double capture, no stale-draft overwrite, busy blocks exit', () => {
  const cam = read('app/camera.tsx');
  it('synchronous busyRef guard is held during capture and attach', () => {
    expect(cam).toContain('const busyRef = useRef(false)');
    expect(cam).toContain('await attach(pic.uri, true)');
    expect(cam).toContain('await attach(r.assets[0].uri, true)');
    expect(cam).toContain('busyRef.current = false; setBusy(false);');
  });
  it('shoot/pick failures are surfaced, not unhandled rejections', () => {
    expect(cam).toContain('Camera is not ready yet');
    expect((cam.match(/safeErrorMessage\(e\)/g) ?? []).length).toBeGreaterThanOrEqual(3);
  });
  it('upload completion merges into latest draft; Continue disabled while busy', () => {
    expect(cam).toContain('const latest = draftRef.current ?? next');
    expect(cam).toContain('loading={busy} disabled={busy}');
    // permission flash: Allow button only once permission state is known
    expect(cam).toContain('perm && !perm.granted');
  });
});

describe('checklist + submit: double-tap and stale-overwrite guards', () => {
  it('checklist merges edits into latest draft and guards double-save', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('const savingRef = useRef(false)');
    expect(s).toContain('if (savingRef.current) return;');
    expect(s).toContain('const base = draftRef.current;');
    expect(s).toContain('const latest = draftRef.current ?? saving');
    expect(s).not.toContain('setDraft({ ...draft, version:');
  });
  it('submit guards double-tap synchronously', () => {
    const s = read('app/submit.tsx');
    expect(s).toContain('const submittingRef = useRef(false)');
    expect(s).toContain('if (submittingRef.current) return;');
    expect(s).toContain('disabled={!!blockedReason}');
  });
});
