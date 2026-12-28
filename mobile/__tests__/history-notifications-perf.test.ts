/** History + Notifications list performance guards: memoized rows,
 * stable FlatList callbacks, bounded render window, cheap search,
 * deduped/silent refetch-on-focus. UI/pagination/RBAC unchanged.
 * No getItemLayout on either list: header rows (history) and
 * variable title/body line counts (notifications) make row heights
 * non-uniform, so a fixed layout would misplace scroll offsets. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const history = read('app/(tabs)/history.tsx');
const notifications = read('app/(tabs)/notifications.tsx');

describe.each([
  ['history', history],
  ['notifications', notifications],
])('%s FlatList rendering', (_name, src) => {
  it('bounded render window + clipped subviews', () => {
    expect(src).toContain('initialNumToRender={10}');
    expect(src).toContain('maxToRenderPerBatch={10}');
    expect(src).toContain('windowSize={7}');
    expect(src).toContain('updateCellsBatchingPeriod={50}');
    expect(src).toContain('removeClippedSubviews');
    expect(src).not.toContain('getItemLayout={');
  });
  it('module-level keyExtractor + stable renderItem', () => {
    expect(src).toContain('const keyExtractor =');
    expect(src).toContain('keyExtractor={keyExtractor}');
    expect(src).toContain('const renderItem = useCallback(');
    expect(src).toContain('renderItem={renderItem}');
  });
  it('memoized rows subscribe to theme (C.* is a mutated palette)', () => {
    expect(src).toContain('React.memo(function');
    expect(src).toMatch(/React\.memo\(function \w+Row[\s\S]*?useTheme\(\);/);
  });
  it('refetch-on-focus is deduped, TTL-guarded and silent when loaded', () => {
    expect(src).toContain('inFlightRef');
    expect(src).toContain('FOCUS_REFETCH_TTL_MS = 5000');
    expect(src).toContain('useFocusEffect(useCallback(');
  });
});

describe('history search + grouping cost', () => {
  it('haystacks lowercased once per page, deferred query filters', () => {
    expect(history).toContain('const haystacks = useMemo(');
    expect(history).toContain('useDeferredValue(query)');
    expect(history).toContain("join('\\u0001')");
  });
  it('date grouping is single-pass (label computed once per item)', () => {
    expect(history).toContain('labelCache');
    expect(history).not.toContain('visibleItems[idx - 1]');
    expect(history).not.toContain('visibleItems[idx + 1]');
  });
  it('pagination + guards preserved', () => {
    expect(history).toContain("limit: '30'");
    expect(history).toContain('loadingRef');
    expect(history).toContain('generationRef');
    expect(history).toContain('onEndReachedThreshold={0.4}');
    expect(history).toContain('next_cursor');
  });
  it('filter change always fetches; explicit refresh forces', () => {
    expect(history).toContain('loadedFilterRef.current === f');
    expect(history).toContain('load(filter, null, true)');
  });
});

describe('notifications filter + mark-read cost', () => {
  it('single-pass unread count + filtered subset', () => {
    expect(notifications).toContain('const { unreadCount, filteredItems } = useMemo(');
    expect(notifications).not.toContain("items.filter((n) => !n.is_read)");
  });
  it('mark-all preserves identity of already-read rows', () => {
    expect(notifications).toContain('n.is_read ? n : { ...n, is_read: true }');
  });
  it('mark-read callbacks stable; failure recovery forces refetch', () => {
    expect(notifications).toContain('const markRead = useCallback(');
    expect(notifications).toContain('const markAll = useCallback(');
    expect(notifications).toContain('catch { load(true); }');
  });
  it('header/footer/empty memoized, RBAC queues preserved', () => {
    expect(notifications).toContain('const listHeader = useMemo(');
    expect(notifications).toContain('const relatedQueues = useMemo(');
    expect(notifications).toContain('canViewReviewQueue(user)');
    expect(notifications).toContain('canViewIntelligence(user)');
  });
});
