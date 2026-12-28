/** Screen 25 — Pending: inspector drafts / QE-QM review queue with approve/reject.
 * Reference layout: in-page title + real open-count pill, evidence chips
 * (INT/EXT/BIN) + Detail on one row, compact comment, Approve + Revision|Reject.
 * Truthfulness: the queue payload is detail=false (photos/checkpoints are
 * empty arrays, grade is only surface_grade_id), so evidence slots fall
 * back to placeholders and Grade/NG pills render ONLY when real grade/NG
 * fields are present in the payload — never invented. */
import React, { memo, useCallback, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, KeyboardAvoidingView, Platform, Pressable, RefreshControl, Text, TextInput, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useFocusEffect, useNavigation, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { AuthImage } from '../../src/components/AuthImage';
import { C, FONT, R, S } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeShortIST } from '../../src/lib/dates';
import { useTheme } from '../../src/lib/themeContext';
import { draftLabel } from '../../src/lib/draftLabel';
import { mergeCursorPage } from '../../src/lib/pagination';
import { goBackOrHome } from '../../src/lib/navigation';
import { keyboardBehavior } from '../../src/lib/layout';
import { canViewReviewQueue, isAdminOnly } from '../../src/lib/roles';

/* Approve is white on #15803D (AA 5.1:1). Revision/rejection text
   uses darker AA variants on their tints; borders carry amber/red. */
const EVIDENCE_SLOTS = [
  { key: 'INT', label: 'Internal barcode evidence', types: ['BARCODE_INTERNAL', 'INTERNAL'] },
  { key: 'EXT', label: 'External barcode evidence', types: ['BARCODE_EXTERNAL', 'EXTERNAL'] },
  { key: 'BIN', label: 'Bin card evidence', types: ['BARCODE_BIN_CARD', 'BIN_CARD'] },
] as const;

const DecisionButton = memo(function DecisionButton({ title, accessibilityLabel, icon, bg, border, color, busy, disabled, flex, onPress }: {
  title: string; accessibilityLabel?: string; icon: IconName; bg: string; border: string; color: string;
  busy?: boolean; disabled?: boolean; flex?: number; onPress: () => void;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel || title}
      accessibilityState={{ disabled: !!disabled, busy: !!busy }}
      disabled={disabled} onPress={onPress} hitSlop={2}
      style={({ pressed }) => ({
        minHeight: 44, flex, borderRadius: R.pill, borderWidth: 1.5, borderColor: border,
        backgroundColor: bg, flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
        gap: 8, paddingHorizontal: S.md, opacity: disabled ? 0.5 : pressed ? 0.85 : 1,
      })}>
      {busy ? <ActivityIndicator color={color} /> : <Icon name={icon} size={19} color={color} />}
      <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color, fontSize: 15.5, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>{title}</Text>
    </Pressable>
  );
});


/** One queue/draft card, memoized: typing a decision comment (or a
 * focus refetch that returns the same rows) re-renders ONLY the card
 * whose props changed, not every visible card + TextInput.
 * `isDaylight` is a deliberate memo-buster: the palette `C` is mutated
 * in place on theme switch, so a memo child that reads C.* but gets no
 * theme prop would keep stale colours. */
const QueueCard = memo(function QueueCard({ item, own, isReviewer, base, gradeCode,
  commentValue, busy, decisionsDisabled, isDaylight,
  onCommentChange, onReview, onOpenDetail, onOpenPhoto }: {
  item: Inspection; own: boolean; isReviewer: boolean; base: string;
  gradeCode?: string; commentValue: string; busy: boolean;
  decisionsDisabled: boolean; isDaylight: boolean;
  onCommentChange: (id: string, text: string) => void;
  onReview: (item: Inspection, action: string, comment: string) => void;
  onOpenDetail: (id: string) => void;
  onOpenPhoto: (uri: string, title: string) => void;
}) {
  void isDaylight; // memo-buster only (see above)
          // own/isReviewer/gradeCode arrive as props (see QueueCard).
          const machine = item.machine?.code || item.machine?.name || item.machine_name || '';
          const rawInspector = item.inspector?.full_name || item.inspector_name || '';
          const isDemoInspector = /\(DEMO\)\s*$/i.test(rawInspector);
          const inspector = rawInspector.replace(/\s*\(DEMO\)\s*$/i, '');
          const meta = [machine, inspector, item.created_at ? formatDateTimeShortIST(item.created_at) : ''].filter(Boolean).join(' · ');
          // Grade/NG pills only from real payload fields. Today's queue
          // payload carries neither a grade code nor checkpoint results,
          // so these stay hidden rather than showing invented values.
          // gradeCode resolved by parent from the cached grade list.
          const resultRows: any[] = [...(item.checkpoints ?? []), ...(item.results ?? [])];
          const ngCount = resultRows.length
            ? resultRows.filter((r) => (r?.result_value || r?.verdict) === 'NG').length : null;
          return (
          <View style={{ marginBottom: S.md }}>
          <Card style={{ backgroundColor: C.card, borderColor: C.border, borderRadius: 20, padding: 14 }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
              {/* Draft labels carry the full machine name — wrap to two
                  lines instead of ellipsizing it away at 390pt. */}
              <Text style={{ color: C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3, lineHeight: 25, fontVariant: ['tabular-nums'], flex: 1 }} numberOfLines={2} ellipsizeMode="tail">{item.inspection_number || draftLabel(item as any)}</Text>
              <StatusPill status={item.status} />
            </View>
            {meta ? <Text style={{ color: C.muted, marginTop: 5, lineHeight: 20, fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{meta}</Text> : null}
            {gradeCode || ngCount !== null || isDemoInspector ? (
              <View style={{ flexDirection: 'row', gap: 6, marginTop: S.sm, flexWrap: 'wrap' }}>
                {gradeCode ? (
                  <View accessible accessibilityLabel={`Surface grade ${gradeCode}`}
                    style={{ backgroundColor: gradeCode.toUpperCase() === 'C' ? C.ngBg : gradeCode.toUpperCase() === 'A' ? C.okBg : C.amberBg, borderWidth: 1, borderColor: gradeCode.toUpperCase() === 'C' ? C.ng : gradeCode.toUpperCase() === 'A' ? C.ok : C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: gradeCode.toUpperCase() === 'C' ? C.ngDark : gradeCode.toUpperCase() === 'A' ? C.okDark : C.amberDark, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4 }}>Grade {gradeCode}</Text>
                  </View>) : null}
                {isDemoInspector ? (
                  <View accessible accessibilityLabel="Demo inspector"
                    style={{ backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4 }}>DEMO</Text>
                  </View>) : null}
                {ngCount !== null ? (
                  <View accessible accessibilityLabel={`${ngCount} NG checkpoint${ngCount === 1 ? '' : 's'}`}
                    style={{ backgroundColor: ngCount ? C.ngBg : C.okBg, borderWidth: 1, borderColor: ngCount ? C.ng : C.ok, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: ngCount ? C.ngDark : C.okDark, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.4 }}>{ngCount} NG</Text>
                  </View>) : null}
              </View>) : null}
            {/* Evidence strip: real barcode photos when the payload carries
                them (AuthImage, same URI shape as detail), else labelled
                placeholder slots — open detail for the full evidence. */}
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: S.md }} accessibilityLabel="Barcode evidence: internal, external, bin card">
              {EVIDENCE_SLOTS.map((slot) => {
                const photo = (item.photos ?? []).find((p) => (slot.types as readonly string[]).includes(p.photo_type));
                const uri = photo ? (photo.url ? (photo.url.startsWith('http') ? photo.url : `${base}${photo.url}`) : base ? `${base}/photos/${photo.id}/content` : '') : '';
                return uri ? (
                  <Pressable key={slot.key} accessibilityRole="button" accessibilityLabel={`Open ${slot.label} photo`}
                    onPress={() => onOpenPhoto(uri, photo!.photo_type)}
                    style={({ pressed }) => ({ width: 36, height: 36, borderRadius: 9, overflow: 'hidden', opacity: pressed ? 0.85 : 1 })}>
                    <AuthImage uri={uri} resizeMode="cover" style={{ width: '100%', height: '100%', backgroundColor: C.card2 }} />
                    <View style={{ position: 'absolute', left: 3, bottom: 3, backgroundColor: 'rgba(18,20,18,0.82)', borderRadius: 4, paddingHorizontal: 4, paddingVertical: 1 }}>
                      <Text maxFontSizeMultiplier={1.2} style={{ color: C.white, fontSize: 8.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.6 }}>{slot.key}</Text>
                    </View>
                  </Pressable>
                ) : (
                  <View key={slot.key} accessible accessibilityLabel={`${slot.label} — open detail to view`}
                    style={{ height: 32, paddingHorizontal: 9, borderRadius: 9, backgroundColor: C.bg, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, flexDirection: 'row', alignItems: 'center', gap: 5 }}>
                    <Icon name="image" size={14} color={C.neutralIcon} />
                    <Text maxFontSizeMultiplier={1.2} style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.6 }}>{slot.key}</Text>
                  </View>
                );
              })}
              <Pressable accessibilityRole="button" accessibilityLabel="Open detail"
                onPress={() => onOpenDetail(item.id)} hitSlop={7}
                style={({ pressed }) => ({ marginLeft: 'auto', minHeight: 34, borderRadius: R.pill, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 13, opacity: pressed ? 0.85 : 1 })}>
                <Text numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>Detail ›</Text>
              </Pressable>
            </View>
            {isReviewer && own ?
              <View accessible accessibilityLabel="Your own inspection — another QE or QM must review it. Four-eyes rule."
                style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: 14, padding: 12, marginTop: S.sm }}>
                <Icon name="review" size={18} color={C.amberDark} />
                <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>Your own inspection — another QE/QM must review it (four-eyes).</Text>
              </View> : null}
            {isReviewer && !own ? <>
              <View style={{ marginTop: S.md, marginBottom: S.sm }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, textTransform: 'uppercase', marginBottom: 6 }}>Decision comment (required)</Text>
                <TextInput accessibilityLabel="Decision comment (required)" value={commentValue}
                  onChangeText={(t: string) => onCommentChange(item.id, t)}
                  placeholder="Add required decision comment…" placeholderTextColor={C.faint}
                  multiline maxLength={4000} textAlignVertical="top" returnKeyType="default"
                  style={{ backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border, borderRadius: 12, color: C.text, fontSize: 15.5, minHeight: 54, paddingHorizontal: 14, paddingVertical: 12, lineHeight: 21 }} />
              </View>
              <View style={{ gap: 8 }}>
                <DecisionButton title="Approve" accessibilityLabel="Approve" icon="check" bg="#15803D" border="#15803D" color="#FFFFFF"
                  busy={busy} disabled={decisionsDisabled} onPress={() => onReview(item, 'APPROVE', commentValue)} />
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  <DecisionButton title="Revision" accessibilityLabel="Request revision" icon="sync" bg={C.amberBg} border={C.amber} color={C.amberDark} flex={1}
                    disabled={decisionsDisabled} onPress={() => onReview(item, 'REQUEST_REVISION', commentValue)} />
                  <DecisionButton title="Reject" accessibilityLabel="Confirm rejection" icon="x" bg={C.ngBg} border={C.ng} color={C.ngDark} flex={1}
                    disabled={decisionsDisabled} onPress={() => onReview(item, 'REJECT_CONFIRM', commentValue)} />
                </View>
              </View>
            </> : null}
          </Card>
          </View>);
});

const keyExtractor = (i: Inspection) => i.id;

export default function Pending() {
  const { isReviewer, canInspect, drafts, user } = useApp(); const queueView = canViewReviewQueue(user); // QE/QM decide; Admin read-only
  const { isDaylight } = useTheme(); const router = useRouter(); const navigation = useNavigation(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<Inspection[]>([]); const [loading, setLoading] = useState(true);
  const [hasMore, setHasMore] = useState(false); const [total, setTotal] = useState<number | null>(null); const [base, setBase] = useState('');
  const [error, setError] = useState(''); const [comment, setComment] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  // Cursor pagination (backend keyset cursor): next_cursor from each
  // page drives Load more; rows beyond page 1 are reachable, not hidden.
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false); const [moreError, setMoreError] = useState('');
  const [gradeCodes, setGradeCodes] = useState<Record<string, string>>({});
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'REJECTED' | 'REVIEW'>('ALL');
  const pageUrl = useCallback((cursor: string | null) => {
    const c = cursor ? `&cursor=${encodeURIComponent(cursor)}` : '';
    return queueView ? `/reviews/queue?limit=25${c}` : `/inspections?status=DRAFT&limit=25${c}`;
  }, [queueView]);
  const [refreshing, setRefreshing] = useState(false);
  // Focus-refetch guards: tab screens stay mounted, so every return to
  // this tab used to refire queue + base + surface-grades (3 requests)
  // and flash the refresh spinner over existing rows. Now: dedupe
  // in-flight loads, skip a focus refetch <30s after a successful one
  // for the same role/user (pull-to-refresh and Retry always force;
  // a stale row decided elsewhere still 409s and force-reloads), and
  // cache surface-grade codes for 5 min (they only label a pill).
  const loadKey = `${queueView}|${canInspect}|${user?.id ?? ''}`;
  const lastLoadRef = useRef<{ key: string; at: number } | null>(null);
  const loadInFlightRef = useRef<Promise<void> | null>(null);
  const gradesCacheRef = useRef<{ base: string; at: number; codes: Record<string, string> } | null>(null);
  const load = useCallback((opts?: { force?: boolean; manual?: boolean }): Promise<void> => {
    if (loadInFlightRef.current) {
      if (opts?.manual) { setRefreshing(true); void loadInFlightRef.current.finally(() => setRefreshing(false)); }
      return loadInFlightRef.current;
    }
    if (!queueView && !canInspect) { setItems((prev) => (prev.length ? [] : prev)); setHasMore(false); setNextCursor(null); setTotal(null); setLoading(false); return Promise.resolve(); }
    const last = lastLoadRef.current;
    if (!opts?.force && last?.key === loadKey && Date.now() - last.at < 30_000) return Promise.resolve();
    const run = (async () => {
      if (opts?.manual) setRefreshing(true);
      if (!lastLoadRef.current) setLoading(true); // skeletons only before first success
      setError(''); setMoreError('');
      const toCodes = (grades: any) => {
        const list = Array.isArray(grades) ? grades : grades?.data ?? [];
        return Object.fromEntries(list.filter((g: any) => g?.id && g?.code).map((g: any) => [g.id, g.code])) as Record<string, string>;
      };
      try {
        const cached = gradesCacheRef.current;
        const gradesFresh = !!cached && Date.now() - cached.at < 300_000;
        const [d, b, grades] = await Promise.all([
          api<any>(pageUrl(null)),
          getBase().catch(() => ''),
          // Queue payload carries only surface_grade_id — resolve the code
          // from the real grade list; failure just leaves the pill hidden.
          gradesFresh ? Promise.resolve(null) : api<any>('/surface-grades').catch(() => []),
        ]);
        setBase(b);
        setItems(d.data ?? d ?? []);
        setHasMore(d?.has_more === true); setNextCursor(d?.next_cursor ?? null);
        setTotal(typeof d?.total === 'number' ? d.total : null);
        if (grades !== null) {
          const codes = toCodes(grades);
          gradesCacheRef.current = { base: b, at: Date.now(), codes };
          setGradeCodes(codes);
        } else if (cached && cached.base !== b) {
          // Server changed under a fresh cache — grade ids are
          // server-scoped, so the cached codes must not label rows.
          const codes = toCodes(await api<any>('/surface-grades').catch(() => []));
          gradesCacheRef.current = { base: b, at: Date.now(), codes };
          setGradeCodes(codes);
        }
        lastLoadRef.current = { key: loadKey, at: Date.now() };
      } catch (e: any) { setError(safeErrorMessage(e)); }
      finally { setLoading(false); setRefreshing(false); }
    })();
    loadInFlightRef.current = run;
    void run.finally(() => { if (loadInFlightRef.current === run) loadInFlightRef.current = null; });
    return run;
  }, [queueView, canInspect, pageUrl, loadKey]);
  const loadingMoreRef = useRef(false);
  const loadMore = useCallback(async () => {
    // Ref guard: state is async, a double-tap could fetch the same
    // cursor page twice before loadingMore flips.
    if (!hasMore || !nextCursor || loadingMoreRef.current || loadInFlightRef.current) return;
    loadingMoreRef.current = true; setLoadingMore(true); setMoreError('');
    try {
      const d = await api<any>(pageUrl(nextCursor));
      setItems((prev) => mergeCursorPage(prev, d.data ?? []));
      setHasMore(d?.has_more === true); setNextCursor(d?.next_cursor ?? null);
    } catch (e: any) { setMoreError(safeErrorMessage(e)); }
    finally { loadingMoreRef.current = false; setLoadingMore(false); }
  }, [hasMore, nextCursor, pageUrl]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  useFocusEffect(useCallback(() => {
    navigation.setOptions({ title: queueView ? 'Review queue' : 'Pending drafts' });
  }, [navigation, queueView]));
  // Duplicate-decision guard: synchronous ref (state updates are async,
  // so a double-tap in one frame could pass a busyId check), a decided
  // set that survives until reload, expected_version for the backend
  // atomic claim, and a stable Idempotency-Key per item+action so a
  // retry after a network drop replays instead of double-deciding.
  const inFlightRef = useRef<Set<string>>(new Set());
  const decidedRef = useRef<Set<string>>(new Set());
  const idemRef = useRef<Record<string, string>>({});
  const review = useCallback(async (item: Inspection, action: string, commentText: string) => {
    const id = item.id;
    const c = commentText.trim();
    if (!c) return showAlert('Comment required', 'Review actions need a comment (audit trail).');
    if (inFlightRef.current.size || decidedRef.current.has(id)) return;
    inFlightRef.current.add(id); setBusyId(id);
    const key = `${id}:${action}`;
    if (!idemRef.current[key]) idemRef.current[key] = `${id}-${action}-${Date.now()}`;
    try {
      await api(`/inspections/${id}/reviews`, { method: 'POST', idempotencyKey: idemRef.current[key],
        body: { action, comment: c, expected_version: item.version } });
      decidedRef.current.add(id);
      setItems((prev) => prev.filter((i) => i.id !== id));
      setTotal((t) => (t != null ? Math.max(0, t - 1) : t));
      setComment((prev) => { const n = { ...prev }; delete n[id]; return n; });
      showAlert('Done', `Review recorded: ${action}`);
    } catch (e: any) {
      if (e?.status === 409) { decidedRef.current.add(id); void load({ force: true }); }
      showAlert('Review failed', safeErrorMessage(e));
    } finally { inFlightRef.current.delete(id); setBusyId(null); }
  }, [load]);
  const onCommentChange = useCallback((id: string, text: string) => {
    setComment((prev) => (prev[id] === text ? prev : { ...prev, [id]: text }));
  }, []);
  const onOpenDetail = useCallback((id: string) => { router.push({ pathname: '/detail/[id]', params: { id } }); }, [router]);
  const onOpenPhoto = useCallback((uri: string, title: string) => { router.push({ pathname: '/image-preview', params: { uri, title } }); }, [router]);
  const title = queueView ? 'Review queue' : 'Pending drafts';
  const openCount = total != null ? `${total} open` : hasMore ? `${items.length}+ open` : `${items.length}`;
  const hasOpen = total != null ? total > 0 : items.length > 0 || hasMore;
  const visibleItems = useMemo(() => (!queueView || statusFilter === 'ALL' ? items
    : items.filter((i) => statusFilter === 'REJECTED' ? i.status === 'REJECTED'
      : ['UNDER_REVIEW', 'PENDING', 'SUBMITTED'].includes(i.status))), [items, queueView, statusFilter]);
  const contentStyle = useMemo(() => ({ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%' as const, maxWidth: 760, alignSelf: 'center' as const }), [insets.top, tabBarInset]);
  const renderItem = useCallback(({ item }: { item: Inspection }) => {
    const anyItem = item as any;
    const gradeCode: string | undefined = anyItem.grade_code || anyItem.surface_grade_code
      || anyItem.surface_grade?.code || anyItem.grade?.code
      || (item.surface_grade_id ? gradeCodes[item.surface_grade_id] : undefined);
    return (
      <QueueCard item={item} own={!!(item.inspector?.id && user?.id && item.inspector.id === user.id)}
        isReviewer={isReviewer} base={base} gradeCode={gradeCode}
        commentValue={comment[item.id] || ''} busy={busyId === item.id}
        decisionsDisabled={!!busyId} isDaylight={isDaylight}
        onCommentChange={onCommentChange} onReview={review}
        onOpenDetail={onOpenDetail} onOpenPhoto={onOpenPhoto} />
    );
  }, [user?.id, isReviewer, base, gradeCodes, comment, busyId, isDaylight, onCommentChange, review, onOpenDetail, onOpenPhoto]);
  // Header/footer/empty are memoized so a comment keystroke does not
  // rebuild them (FlatList re-renders these whenever identity changes).
  const listHeader = useMemo(() => (<>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
            <Pressable accessibilityRole="button" accessibilityLabel="Go back"
              onPress={() => goBackOrHome(router)}
              style={({ pressed }) => ({ width: 48, height: 48, flexShrink: 0, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
              <Icon name="arrowLeft" size={21} color={C.text} />
            </Pressable>
            <Text accessibilityRole="header" numberOfLines={1} style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 28, flex: 1, textAlign: 'center' }}>{title}</Text>
            <View accessible accessibilityLabel={total != null ? `${total} open in total` : hasMore ? `${items.length} shown, more available` : `${items.length} open`}
              style={{ backgroundColor: hasOpen ? C.amberBg : C.surfaceMuted, borderWidth: 1, borderColor: hasOpen ? C.amber : C.border, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 4, minHeight: 28, justifyContent: 'center', flexShrink: 0 }}>
              <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: hasOpen ? C.amberDark : C.muted, fontSize: 13, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{openCount}</Text>
            </View>
          </View>
          {isReviewer ? (
            <View accessible accessibilityLabel="Four-eyes active: you cannot review your own inspections."
              style={{ flexDirection: 'row', gap: 8, alignItems: 'center', backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 10, marginTop: S.sm }}>
              <Icon name="review" size={18} color={C.neutralIcon} />
              <Text style={{ color: C.muted, fontSize: 13, flex: 1, lineHeight: 18 }}><Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600' }}>Four-eyes active:</Text> you cannot review your own inspections.</Text>
            </View>
          ) : queueView ? (
            <Text style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>Read-only queue view — decisions are for Quality Engineer / Quality Manager.</Text>
          ) : (
            <Text style={{ color: C.muted, marginTop: 6, lineHeight: 20 }}>{canInspect ? `${drafts.length} local draft(s) on this device.` : isAdminOnly(user) ? 'Administrator accounts do not create or review inspections. User & system management is on the web portal.' : 'Your account cannot create or review inspections. Ask Admin/QM if you need access.'}</Text>
          )}
          {(canInspect || queueView) ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: S.sm, marginBottom: S.md, flexWrap: 'nowrap' }}>
              {canInspect ? (
                <Pressable accessibilityRole="button" accessibilityLabel={drafts.length ? `My drafts & sync queue (${drafts.length})` : 'Offline drafts & sync queue'}
                  onPress={() => router.push('/offline-drafts')} hitSlop={8}
                  style={({ pressed }) => ({ minHeight: 32, borderRadius: R.pill, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 10, opacity: pressed ? 0.85 : 1 })}>
                  <Icon name="wifiOff" size={15} color={C.neutralIcon} />
                  <Text numberOfLines={1} style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>Drafts & sync{drafts.length ? ` (${drafts.length})` : ''}</Text>
                </Pressable>
              ) : null}
              {queueView ? ([
                { key: 'ALL', label: 'All' }, { key: 'REJECTED', label: 'Rejected' }, { key: 'REVIEW', label: 'Review' },
              ] as const).map((f) => {
                const active = statusFilter === f.key;
                return (
                  <Pressable key={f.key} accessibilityRole="button" accessibilityLabel={`Filter ${f.label}`}
                    accessibilityState={{ selected: active }} onPress={() => setStatusFilter(f.key)} hitSlop={8}
                    style={({ pressed }) => ({ height: 30, borderRadius: R.pill, borderWidth: 1, borderColor: active ? (isDaylight ? '#121412' : C.white) : C.border, backgroundColor: active ? (isDaylight ? '#121412' : C.white) : C.card, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 10, opacity: pressed ? 0.85 : 1 })}>
                    <Text numberOfLines={1} style={{ color: active ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{f.label}</Text>
                  </Pressable>
                );
              }) : null}
            </View>
          ) : <View style={{ marginBottom: S.md }} />}
          {error ? <ErrorBox message={error} onRetry={() => load({ force: true })} /> : null}
        </>),
    [title, total, hasMore, items.length, hasOpen, openCount, isReviewer, queueView,
     canInspect, drafts.length, statusFilter, isDaylight, error, load, router, user]);
  const listEmpty = useMemo(() => (loading ? <><Skeleton /><Skeleton /></> : error ? null
          : items.length && queueView && statusFilter !== 'ALL'
            ? <EmptyState icon="review" title={`No ${statusFilter === 'REJECTED' ? 'rejected' : 'under-review'} items loaded`} hint={hasMore ? 'Load more below — the filter applies to loaded items.' : 'Try the All filter.'} />
            : <EmptyState icon="checkCircle" title={queueView ? 'Queue clear' : 'No pending drafts'} hint={queueView ? 'Nothing waiting for review.' : canInspect ? 'Start a new inspection from Home.' : isAdminOnly(user) ? 'Administrator accounts do not create or review inspections.' : 'Your account cannot create or review inspections.'} />),
    [loading, error, items.length, queueView, statusFilter, hasMore, canInspect, user, isDaylight]);
  const listFooter = useMemo(() => (items.length ? (
          <View style={{ marginTop: S.sm, gap: S.sm }}>
            {moreError ? <ErrorBox message={moreError} onRetry={loadMore} /> : null}
            {queueView && statusFilter !== 'ALL' && hasMore ? <Text style={{ color: C.muted, textAlign: 'center', fontSize: 12.5 }}>Filter applies to loaded items — load more to see older matches.</Text> : null}
            {hasMore ? (
              <Pressable accessibilityRole="button" accessibilityLabel="Load more" accessibilityState={{ disabled: loadingMore, busy: loadingMore }}
                disabled={loadingMore} onPress={loadMore}
                style={({ pressed }) => ({ minHeight: 52, borderRadius: R.pill, borderWidth: 1.5, borderColor: C.border, backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, opacity: loadingMore ? 0.6 : pressed ? 0.85 : 1 })}>
                {loadingMore ? <ActivityIndicator color={C.text} /> : <Icon name="arrowRight" size={17} color={C.text} />}
                <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14.5 }}>{loadingMore ? 'Loading more…' : `Load more (${items.length} shown)`}</Text>
              </Pressable>
            ) : <Text style={{ color: C.muted, textAlign: 'center', fontSize: 12.5 }}>End of list — {items.length} shown</Text>}
          </View>) : null),
    [items.length, moreError, queueView, statusFilter, hasMore, loadingMore, loadMore, isDaylight]);
  return (
    <Screen><KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}>
      <FlatList keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets data={visibleItems} keyExtractor={keyExtractor} contentContainerStyle={contentStyle}
        initialNumToRender={6} maxToRenderPerBatch={4} windowSize={7} updateCellsBatchingPeriod={50}
        refreshControl={<RefreshControl refreshing={loading || refreshing} onRefresh={() => load({ force: true, manual: true })} tintColor={C.muted} />}
        ListHeaderComponent={listHeader}
        // Error != empty: on error the header ErrorBox (with Retry) is
        // the only state shown — never "Queue clear" over a failure.
        ListEmptyComponent={listEmpty}
        ListFooterComponent={listFooter}
        renderItem={renderItem} />
    </KeyboardAvoidingView></Screen>
  );
}
