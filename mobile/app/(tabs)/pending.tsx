/** Screen 25 — Pending: inspector drafts / QE-QM review queue with approve/reject.
 * Reference layout: in-page title + real open-count pill, evidence strip
 * (INT/EXT/BIN), decision comment box, stacked full-width decision buttons.
 * Truthfulness: the queue payload is detail=false (photos/checkpoints are
 * empty arrays, grade is only surface_grade_id), so evidence slots fall
 * back to placeholders and Grade/NG pills render ONLY when real grade/NG
 * fields are present in the payload — never invented. */
import React, { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, KeyboardAvoidingView, Platform, Pressable, RefreshControl, Text, TextInput, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useFocusEffect, useNavigation, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { AuthImage } from '../../src/components/AuthImage';
import { C, FONT, R, S } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';
import { draftLabel } from '../../src/lib/draftLabel';
import { mergeCursorPage } from '../../src/lib/pagination';
import { goBackOrHome } from '../../src/lib/navigation';
import { keyboardBehavior } from '../../src/lib/layout';
import { isAdminOnly } from '../../src/lib/roles';

/* Spec green #16A34A (C.ok); white 15.5px/800 button text is large
   text (3.30:1 >= 3:1 AA-large). Revision/rejection text uses darker
   AA variants on white; borders carry the spec amber/red. */
const EVIDENCE_SLOTS = [
  { key: 'INT', label: 'Internal barcode evidence', types: ['BARCODE_INTERNAL', 'INTERNAL'] },
  { key: 'EXT', label: 'External barcode evidence', types: ['BARCODE_EXTERNAL', 'EXTERNAL'] },
  { key: 'BIN', label: 'Bin card evidence', types: ['BARCODE_BIN_CARD', 'BIN_CARD'] },
] as const;

function DecisionButton({ title, icon, bg, border, color, busy, disabled, onPress }: {
  title: string; icon: IconName; bg: string; border: string; color: string;
  busy?: boolean; disabled?: boolean; onPress: () => void;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={title}
      accessibilityState={{ disabled: !!disabled, busy: !!busy }}
      disabled={disabled} onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 52, borderRadius: R.pill, borderWidth: 1.5, borderColor: border,
        backgroundColor: bg, flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
        gap: 8, paddingHorizontal: S.md, opacity: disabled ? 0.5 : pressed ? 0.85 : 1,
      })}>
      {busy ? <ActivityIndicator color={color} /> : <Icon name={icon} size={19} color={color} />}
      <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color, fontSize: 15.5, fontFamily: FONT.extrabold, fontWeight: '800', flexShrink: 1 }}>{title}</Text>
    </Pressable>
  );
}

export default function Pending() {
  const { isReviewer, canInspect, drafts, user } = useApp(); const router = useRouter(); const navigation = useNavigation(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [items, setItems] = useState<Inspection[]>([]); const [loading, setLoading] = useState(true);
  const [hasMore, setHasMore] = useState(false); const [total, setTotal] = useState<number | null>(null); const [base, setBase] = useState('');
  const [error, setError] = useState(''); const [comment, setComment] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  // Cursor pagination (backend keyset cursor): next_cursor from each
  // page drives Load more; rows beyond page 1 are reachable, not hidden.
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false); const [moreError, setMoreError] = useState('');
  const [gradeCodes, setGradeCodes] = useState<Record<string, string>>({});
  const pageUrl = useCallback((cursor: string | null) => {
    const c = cursor ? `&cursor=${encodeURIComponent(cursor)}` : '';
    return isReviewer ? `/reviews/queue?limit=25${c}` : `/inspections?status=DRAFT&limit=25${c}`;
  }, [isReviewer]);
  const load = useCallback(async () => {
    if (!isReviewer && !canInspect) { setItems([]); setHasMore(false); setNextCursor(null); setTotal(null); setLoading(false); return; }
    setLoading(true); setError(''); setMoreError('');
    try {
      const [d, b, grades] = await Promise.all([
        api<any>(pageUrl(null)),
        getBase().catch(() => ''),
        // Queue payload carries only surface_grade_id — resolve the code
        // from the real grade list; failure just leaves the pill hidden.
        api<any>('/surface-grades').catch(() => []),
      ]);
      setBase(b);
      setItems(d.data ?? d ?? []);
      setHasMore(d?.has_more === true); setNextCursor(d?.next_cursor ?? null);
      setTotal(typeof d?.total === 'number' ? d.total : null);
      const list = Array.isArray(grades) ? grades : grades?.data ?? [];
      setGradeCodes(Object.fromEntries(list.filter((g: any) => g?.id && g?.code).map((g: any) => [g.id, g.code])));
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [isReviewer, canInspect, pageUrl]);
  const loadMore = useCallback(async () => {
    if (!hasMore || !nextCursor || loadingMore || loading) return;
    setLoadingMore(true); setMoreError('');
    try {
      const d = await api<any>(pageUrl(nextCursor));
      setItems((prev) => mergeCursorPage(prev, d.data ?? []));
      setHasMore(d?.has_more === true); setNextCursor(d?.next_cursor ?? null);
    } catch (e: any) { setMoreError(safeErrorMessage(e)); } finally { setLoadingMore(false); }
  }, [hasMore, nextCursor, loadingMore, loading, pageUrl]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  useFocusEffect(useCallback(() => {
    navigation.setOptions({ title: isReviewer ? 'Review queue' : 'Pending drafts' });
  }, [navigation, isReviewer]));
  // Duplicate-decision guard: synchronous ref (state updates are async,
  // so a double-tap in one frame could pass a busyId check), a decided
  // set that survives until reload, expected_version for the backend
  // atomic claim, and a stable Idempotency-Key per item+action so a
  // retry after a network drop replays instead of double-deciding.
  const inFlightRef = useRef<Set<string>>(new Set());
  const decidedRef = useRef<Set<string>>(new Set());
  const idemRef = useRef<Record<string, string>>({});
  const review = async (item: Inspection, action: string) => {
    const id = item.id;
    const c = (comment[id] || '').trim();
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
      if (e?.status === 409) { decidedRef.current.add(id); load(); }
      showAlert('Review failed', safeErrorMessage(e));
    } finally { inFlightRef.current.delete(id); setBusyId(null); }
  };
  const title = isReviewer ? 'Review queue' : 'Pending drafts';
  const openCount = total != null ? `${total} total` : hasMore ? `${items.length}+ shown` : `${items.length}`;
  return (
    <Screen><KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}>
      <FlatList keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md, paddingTop: insets.top + 8, paddingBottom: tabBarInset, width: '100%', maxWidth: 760, alignSelf: 'center' }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm }}>
            {/* Equal flex spacers keep the title centred while letting
                the count pill size to its text ("25+ shown" wrapped to
                two lines inside the old fixed 56pt box). */}
            <View style={{ flex: 1, alignItems: 'flex-start' }}>
              <Pressable accessibilityRole="button" accessibilityLabel="Go back"
                onPress={() => goBackOrHome(router)}
                style={({ pressed }) => ({ width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
                <Icon name="arrowLeft" size={21} color={C.text} />
              </Pressable>
            </View>
            <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: FONT.extrabold, fontWeight: '800', letterSpacing: -0.4, lineHeight: 28, flexShrink: 1, textAlign: 'center' }}>{title}</Text>
            <View style={{ flex: 1, alignItems: 'flex-end' }}>
              <View accessible accessibilityLabel={total != null ? `${total} open in total` : hasMore ? `${items.length} shown, more available` : `${items.length} open`}
                style={{ backgroundColor: openCount !== '0' ? C.amberBg : C.surfaceMuted, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 4, minHeight: 28, justifyContent: 'center', flexShrink: 0 }}>
                <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: openCount !== '0' ? C.amberDark : C.muted, fontSize: 13, fontFamily: FONT.extrabold, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{openCount}</Text>
              </View>
            </View>
          </View>
          <Text style={{ color: C.muted, marginTop: 6, marginBottom: S.md, lineHeight: 20 }}>{isReviewer ? `REJECTED + UNDER REVIEW awaiting your decision. You cannot review your own inspection.${canInspect && drafts.length ? ` You also have ${drafts.length} local draft(s) on this device.` : ''}` : canInspect ? `${drafts.length} local draft(s) on this device.` : isAdminOnly(user) ? 'Administrator accounts do not create or review inspections. User & system management is on the web portal.' : 'Your account cannot create or review inspections. Ask Admin/QM if you need access.'}</Text>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
          {/* Reviewers who also inspect (QE/QM) keep their drafts entry here —
              hiding it for isReviewer stranded their own local drafts. */}
          {canInspect ? <View style={{ marginBottom: S.md, alignSelf: 'flex-start' }}><GhostButton size="small" title={drafts.length ? `My drafts & sync queue (${drafts.length})` : 'Offline drafts & sync queue'} icon="wifiOff" onPress={() => router.push('/offline-drafts')} /></View> : null}
        </>}
        // Error != empty: on error the header ErrorBox (with Retry) is
        // the only state shown — never "Queue clear" over a failure.
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : error ? null
          : <EmptyState icon="checkCircle" title={isReviewer ? 'Queue clear' : 'No pending drafts'} hint={isReviewer ? 'Nothing waiting for review.' : canInspect ? 'Start a new inspection from Home.' : isAdminOnly(user) ? 'Administrator accounts do not create or review inspections.' : 'Your account cannot create or review inspections.'} />}
        ListFooterComponent={items.length ? (
          <View style={{ marginTop: S.sm, gap: S.sm }}>
            {moreError ? <ErrorBox message={moreError} onRetry={loadMore} /> : null}
            {hasMore ? (
              <Pressable accessibilityRole="button" accessibilityLabel="Load more" accessibilityState={{ disabled: loadingMore, busy: loadingMore }}
                disabled={loadingMore} onPress={loadMore}
                style={({ pressed }) => ({ minHeight: 52, borderRadius: R.pill, borderWidth: 1.5, borderColor: C.border, backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, opacity: loadingMore ? 0.6 : pressed ? 0.85 : 1 })}>
                {loadingMore ? <ActivityIndicator color={C.text} /> : <Icon name="arrowRight" size={17} color={C.text} />}
                <Text style={{ color: C.text, fontFamily: FONT.extrabold, fontWeight: '800', fontSize: 14.5 }}>{loadingMore ? 'Loading more…' : `Load more (${items.length} shown)`}</Text>
              </Pressable>
            ) : <Text style={{ color: C.muted, textAlign: 'center', fontSize: 12.5 }}>End of list — {items.length} shown</Text>}
          </View>) : null}
        renderItem={({ item }) => {
          const own = !!(item.inspector?.id && user?.id && item.inspector.id === user.id);
          const machine = item.machine?.code || item.machine?.name || item.machine_name || '';
          const inspector = item.inspector?.full_name || item.inspector_name || '';
          const meta = [machine, inspector, item.created_at ? formatDateTimeIST(item.created_at) : ''].filter(Boolean).join(' · ');
          // Grade/NG pills only from real payload fields. Today's queue
          // payload carries neither a grade code nor checkpoint results,
          // so these stay hidden rather than showing invented values.
          const anyItem = item as any;
          const gradeCode: string | undefined = anyItem.grade_code || anyItem.surface_grade_code
            || anyItem.surface_grade?.code || anyItem.grade?.code
            || (item.surface_grade_id ? gradeCodes[item.surface_grade_id] : undefined);
          const resultRows: any[] = [...(item.checkpoints ?? []), ...(item.results ?? [])];
          const ngCount = resultRows.length
            ? resultRows.filter((r) => (r?.result_value || r?.verdict) === 'NG').length : null;
          return (
          <View style={{ marginBottom: S.md }}>
          <Card style={{ backgroundColor: C.nested, borderColor: C.nested, borderRadius: 28, padding: 18 }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
              {/* Draft labels carry the full machine name — wrap to two
                  lines instead of ellipsizing it away at 390pt. */}
              <Text style={{ color: C.onNested, fontSize: 20, fontFamily: FONT.extrabold, fontWeight: '800', letterSpacing: -0.3, lineHeight: 25, fontVariant: ['tabular-nums'], flex: 1 }} numberOfLines={2} ellipsizeMode="tail">{item.inspection_number || draftLabel(item as any)}</Text>
              <StatusPill status={item.status} />
            </View>
            {meta ? <Text style={{ color: '#4A4F4A', marginTop: 5, lineHeight: 20, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{meta}</Text> : null}
            {gradeCode || ngCount !== null ? (
              <View style={{ flexDirection: 'row', gap: 6, marginTop: S.sm, flexWrap: 'wrap' }}>
                {gradeCode ? (
                  <View accessible accessibilityLabel={`Surface grade ${gradeCode}`}
                    style={{ backgroundColor: gradeCode.toUpperCase() === 'C' ? '#FDECEA' : gradeCode.toUpperCase() === 'A' ? '#E6F4EA' : '#FEF3C7', borderWidth: 1, borderColor: gradeCode.toUpperCase() === 'C' ? '#FF3B30' : gradeCode.toUpperCase() === 'A' ? C.ok : C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: gradeCode.toUpperCase() === 'C' ? '#B42318' : gradeCode.toUpperCase() === 'A' ? '#05603A' : '#92400E', fontSize: 11.5, fontFamily: FONT.extrabold, fontWeight: '800', letterSpacing: 0.4 }}>Grade {gradeCode}</Text>
                  </View>) : null}
                {ngCount !== null ? (
                  <View accessible accessibilityLabel={`${ngCount} NG checkpoint${ngCount === 1 ? '' : 's'}`}
                    style={{ backgroundColor: ngCount ? '#FDECEA' : '#E6F4EA', borderWidth: 1, borderColor: ngCount ? C.ng : C.ok, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: ngCount ? '#B42318' : '#05603A', fontSize: 11.5, fontFamily: FONT.extrabold, fontWeight: '800', letterSpacing: 0.4 }}>{ngCount} NG</Text>
                  </View>) : null}
              </View>) : null}
            {/* Evidence strip: real barcode photos when the payload carries
                them (AuthImage, same URI shape as detail), else labelled
                placeholder slots — open detail for the full evidence. */}
            <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }} accessibilityLabel="Barcode evidence: internal, external, bin card">
              {EVIDENCE_SLOTS.map((slot) => {
                const photo = (item.photos ?? []).find((p) => (slot.types as readonly string[]).includes(p.photo_type));
                const uri = photo ? (photo.url ? (photo.url.startsWith('http') ? photo.url : `${base}${photo.url}`) : base ? `${base}/photos/${photo.id}/content` : '') : '';
                const slotStyle = { width: 56, height: 56, borderRadius: 14, overflow: 'hidden' as const, backgroundColor: C.obsidian };
                const tag = (
                  <View style={{ position: 'absolute', left: 6, bottom: 6, backgroundColor: 'rgba(18,20,18,0.82)', borderRadius: 6, paddingHorizontal: 6, paddingVertical: 2 }}>
                    <Text maxFontSizeMultiplier={1.2} style={{ color: '#fff', fontSize: 10, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.8 }}>{slot.key}</Text>
                  </View>
                );
                return uri ? (
                  <Pressable key={slot.key} accessibilityRole="button" accessibilityLabel={`Open ${slot.label} photo`}
                    onPress={() => router.push({ pathname: '/image-preview', params: { uri, title: photo!.photo_type } })}
                    style={({ pressed }) => ({ ...slotStyle, opacity: pressed ? 0.85 : 1 })}>
                    <AuthImage uri={uri} resizeMode="cover" style={{ width: '100%', height: '100%', backgroundColor: C.card2 }} />
                    {tag}
                  </Pressable>
                ) : (
                  <View key={slot.key} accessible accessibilityLabel={`${slot.label} — open detail to view`}
                    style={{ ...slotStyle, alignItems: 'center', justifyContent: 'center' }}>
                    <Text maxFontSizeMultiplier={1.2} style={{ color: C.white, fontSize: 13, fontFamily: FONT.extrabold, fontWeight: '800', letterSpacing: 0.8 }}>{slot.key}</Text>
                  </View>
                );
              })}
            </View>
            <View style={{ marginTop: S.sm, alignSelf: 'flex-start' }}><GhostButton size="small" title="Open detail" icon="inspections" onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} /></View>
            {isReviewer && own ?
              <View accessible accessibilityLabel="Your own inspection — another QE or QM must review it. Four-eyes rule."
                style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: '#FEF3C7', borderWidth: 1, borderColor: C.amber, borderRadius: 14, padding: 12, marginTop: S.sm }}>
                <Icon name="review" size={18} color="#92400E" />
                <Text style={{ color: '#92400E', fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>Your own inspection — another QE/QM must review it (four-eyes).</Text>
              </View> : null}
            {isReviewer && !own ? <>
              <View style={{ marginTop: S.md, marginBottom: S.sm }}>
                <Text style={{ color: '#4A4F4A', fontSize: 12, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', marginBottom: 6 }}>Decision comment (required)</Text>
                <TextInput accessibilityLabel="Decision comment (required)" value={comment[item.id] || ''}
                  onChangeText={(t: string) => setComment((prev) => ({ ...prev, [item.id]: t }))}
                  placeholder="Add required decision comment…" placeholderTextColor="#6B726B"
                  multiline maxLength={4000} textAlignVertical="top" returnKeyType="default"
                  style={{ backgroundColor: '#F4F4F2', borderWidth: 1, borderColor: '#E3E5E0', borderRadius: 16, color: C.onNested, fontSize: 15.5, minHeight: 76, paddingHorizontal: 14, paddingVertical: 12, lineHeight: 21 }} />
              </View>
              <View style={{ gap: S.sm }}>
                <DecisionButton title="Approve" icon="check" bg={C.ok} border={C.ok} color="#121412"
                  busy={busyId === item.id} disabled={!!busyId} onPress={() => review(item, 'APPROVE')} />
                <DecisionButton title="Request revision" icon="sync" bg="#FEF3C7" border={C.amber} color="#92400E"
                  disabled={!!busyId} onPress={() => review(item, 'REQUEST_REVISION')} />
                <DecisionButton title="Confirm rejection" icon="x" bg="#FFFFFF" border={C.ng} color="#C81E1E"
                  disabled={!!busyId} onPress={() => review(item, 'REJECT_CONFIRM')} />
              </View>
            </> : null}
          </Card>
          {isReviewer && !own ? (
            <View accessible accessibilityLabel="Four-eyes enforced: own inspections cannot be approved"
              style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, padding: 12, marginTop: S.sm }}>
              <Icon name="review" size={16} color={C.neutralIcon} />
              <Text style={{ color: C.muted, fontSize: 12.5, flex: 1, lineHeight: 18 }}>Four-eyes enforced: own inspections cannot be approved — another QE/QM must decide those.</Text>
            </View>) : null}
          </View>);
        }} />
    </KeyboardAvoidingView></Screen>
  );
}
