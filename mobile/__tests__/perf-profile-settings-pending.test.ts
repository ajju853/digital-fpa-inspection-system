import * as fs from 'fs';
import * as path from 'path';

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const pending = read('app/(tabs)/pending.tsx');
const profile = read('app/(tabs)/profile.tsx');
const settings = read('app/settings.tsx');

describe('pending review queue perf', () => {
  it('cards are memoized; typing a comment only re-renders its own card', () => {
    expect(pending).toContain('const QueueCard = memo(function QueueCard');
    expect(pending).toContain('const DecisionButton = memo(function DecisionButton');
    expect(pending).toContain('commentValue={comment[item.id] || \'\'}');
    expect(pending).toContain('onCommentChange = useCallback');
    // theme memo-buster: palette C is mutated in place on theme switch
    expect(pending).toContain('decisionsDisabled={!!busyId} isDaylight={isDaylight}');
  });
  it('list rendering is tuned and header/footer/empty are memoized', () => {
    for (const n of ['initialNumToRender={6}', 'maxToRenderPerBatch={4}', 'windowSize={7}',
      'updateCellsBatchingPeriod={50}', 'keyExtractor={keyExtractor}',
      'const listHeader = useMemo', 'const listFooter = useMemo', 'const listEmpty = useMemo',
      'const visibleItems = useMemo', 'const renderItem = useCallback']) {
      expect(pending).toContain(n);
    }
  });
  it('focus refetch is throttled, deduped, grades cached; refresh/retry force', () => {
    expect(pending).toContain('lastLoadRef');
    expect(pending).toContain('Date.now() - last.at < 30_000');
    expect(pending).toContain('loadInFlightRef');
    expect(pending).toContain('gradesCacheRef');
    expect(pending).toContain('300_000');
    expect(pending).toContain("onRefresh={() => load({ force: true, manual: true })}");
    expect(pending).toContain('onRetry={() => load({ force: true })}');
    // 409 (decided elsewhere) still force-reloads past the throttle
    expect(pending).toContain('void load({ force: true })');
  });
  it('four-eyes, guards and decision payload preserved', () => {
    for (const n of ["t('pending.fourEyesActive')", 'expected_version: item.version', // 'Four-eyes active'
      'inFlightRef', 'decidedRef', 'idemRef', "showAlert(t('pending.commentRequiredTitle')",
      'isReviewer && own', 'isReviewer && !own', 'mergeCursorPage(prev, d.data ?? [])']) {
      expect(pending).toContain(n);
    }
  });
});

describe('profile perf', () => {
  it('/auth/me refetches on focus, throttled + deduped + identity-preserving', () => {
    expect(profile).toContain('useFocusEffect(useCallback(() => {');
    expect(profile).toContain('Date.now() - f.at < 60_000');
    expect(profile).toContain('f.inFlight');
    expect(profile).toContain('? prev : fresh');
    expect(profile).not.toContain("useEffect(() => { api<User>('/auth/me')");
  });
  it('menu/language/stat subtrees are memoized with theme bust', () => {
    for (const n of ['const StatBlock = memo', 'const MenuRow = memo',
      'const LanguageOption = memo', 'onSelect={setLang}', 'onNavigate={onNavigate}']) {
      expect(profile).toContain(n);
    }
  });
  it('RBAC scan card, language and guarded logout preserved', () => {
    for (const n of ['canInspectUser(me)', 'showScanCard', 'confirmLogout',
      "accessibilityLabel={t('shared.logout')}"]) {
      expect(profile).toContain(n);
    }
  });
});

describe('settings perf', () => {
  it('fields/CTAs/sections memoized so typing skips unrelated subtrees', () => {
    for (const n of ['const DarkField = memo', 'const LimeCta = memo',
      'const AppearanceGroup = memo', 'const LanguageGroup = memo',
      'const NavRows = memo', 'const rules = useMemo(() => passwordRules(next, cur)',
      'const saveUrl = useCallback', 'const changePassword = useCallback']) {
      expect(settings).toContain(n);
    }
  });
  it('server-change gate, password flow, language and logout preserved', () => {
    for (const n of ['validateServerUrl', 'pendingSync.hasPending', "t('settings.changeServerQ')", // 'Change server?'
      'confirmLogout', "api('/auth/change-password'", 'onSelect={setLang}',
      "t('settings.logoutClear')"]) { // 'Log out & clear device' 
      expect(settings).toContain(n);
    }
  });
});
