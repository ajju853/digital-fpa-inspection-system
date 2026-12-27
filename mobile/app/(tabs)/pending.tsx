/** Screen 25 — Pending: inspector drafts / QE-QM review queue with approve/reject.
 * Reference layout: in-page title + real open-count pill, evidence strip
 * (INT/EXT/BIN), decision comment box, stacked full-width decision buttons.
 * Truthfulness: the queue payload is detail=false (photos/checkpoints are
 * empty arrays, grade is only surface_grade_id), so evidence slots fall
 * back to placeholders and Grade/NG pills render ONLY when real grade/NG
 * fields are present in the payload — never invented. */
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, RefreshControl, Text, TextInput, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useFocusEffect, useNavigation, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, GhostButton, Screen, Skeleton, StatusPill } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { AuthImage } from '../../src/components/AuthImage';
import { C, R, S } from '../../src/theme';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { safeErrorMessage } from '../../src/lib/validate';
import { formatDateTimeIST } from '../../src/lib/dates';
import { draftLabel } from '../../src/lib/draftLabel';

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
      {busy ? <ActivityIndicator color={color} /> : <Icon name={icon} size={19} color={color} strokeWidth={2.2} />}
      <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color, fontSize: 15.5, fontWeight: '800', flexShrink: 1 }}>{title}</Text>
    </Pressable>
  );
}

export default function Pending() {
  const { isReviewer, canInspect, drafts, user } = useApp(); const router = useRouter(); const navigation = useNavigation(); const insets = useSafeAreaInsets();
  const [items, setItems] = useState<Inspection[]>([]); const [loading, setLoading] = useState(true);
  const [hasMore, setHasMore] = useState(false); const [total, setTotal] = useState<number | null>(null); const [base, setBase] = useState('');
  const [error, setError] = useState(''); const [comment, setComment] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!isReviewer && !canInspect) { setItems([]); setHasMore(false); setTotal(null); setLoading(false); return; }
    setLoading(true); setError('');
    try {
      const [d, b] = await Promise.all([
        isReviewer ? api<any>('/reviews/queue') : api<any>('/inspections?status=DRAFT&limit=50'),
        getBase().catch(() => ''),
      ]);
      setBase(b);
      setItems(d.data ?? d ?? []);
      setHasMore(d?.has_more === true); setTotal(typeof d?.total === 'number' ? d.total : null);
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [isReviewer, canInspect]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  useFocusEffect(useCallback(() => {
    navigation.setOptions({ title: isReviewer ? 'Review queue' : 'Pending drafts' });
  }, [navigation, isReviewer]));
  const review = async (id: string, action: string) => {
    const c = (comment[id] || '').trim();
    if (!c) return showAlert('Comment required', 'Review actions need a comment (audit trail).');
    if (busyId) return; setBusyId(id);
    try { await api(`/inspections/${id}/reviews`, { method: 'POST', body: { action, comment: c } }); showAlert('Done', `Review recorded: ${action}`); load(); }
    catch (e: any) { showAlert('Review failed', safeErrorMessage(e)); }
    finally { setBusyId(null); }
  };
  const title = isReviewer ? 'Review queue' : 'Pending drafts';
  const openCount = total != null ? `${total} total` : hasMore ? `${items.length}+ shown` : `${items.length}`;
  return (
    <Screen>
      <FlatList data={items} keyExtractor={(i) => i.id} contentContainerStyle={{ padding: S.md, paddingTop: insets.top + 8, paddingBottom: 120 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.primary} />}
        ListHeaderComponent={<>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm }}>
            <View style={{ width: 56 }} />
            <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontWeight: '800', letterSpacing: -0.4, lineHeight: 28, flexShrink: 1, textAlign: 'center' }}>{title}</Text>
            <View style={{ width: 56, alignItems: 'flex-end' }}>
              <View accessible accessibilityLabel={total != null ? `${total} open in total` : hasMore ? `${items.length} shown, more available` : `${items.length} open`}
                style={{ backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 4, minHeight: 28, justifyContent: 'center' }}>
                <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 13, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{openCount}</Text>
              </View>
            </View>
          </View>
          <Text style={{ color: C.muted, marginTop: 6, marginBottom: S.md, lineHeight: 20 }}>{isReviewer ? 'REJECTED + UNDER REVIEW awaiting your decision. You cannot review your own inspection.' : canInspect ? `${drafts.length} local draft(s) on this device.` : 'Administrator accounts do not create or review inspections. User & system management is on the web portal.'}</Text>
          {error ? <ErrorBox message={error} onRetry={load} /> : null}
          {!isReviewer ? <View style={{ marginBottom: S.md, alignSelf: 'flex-start' }}><GhostButton size="small" title="Offline drafts & sync queue" icon="wifiOff" onPress={() => router.push('/offline-drafts')} /></View> : null}
        </>}
        ListEmptyComponent={loading ? <><Skeleton /><Skeleton /></> : <EmptyState icon="checkCircle" title={isReviewer ? 'Queue clear' : 'No pending drafts'} hint={isReviewer ? 'Nothing waiting for review.' : 'Start a new inspection from Home.'} />}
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
            || anyItem.surface_grade?.code || anyItem.grade?.code || undefined;
          const resultRows: any[] = [...(item.checkpoints ?? []), ...(item.results ?? [])];
          const ngCount = resultRows.length
            ? resultRows.filter((r) => (r?.result_value || r?.verdict) === 'NG').length : null;
          return (
          <View style={{ marginBottom: S.md }}>
          <Card style={{ backgroundColor: C.nested, borderColor: C.nested, borderRadius: 28, padding: 18 }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
              <Text style={{ color: C.onNested, fontSize: 20, fontWeight: '800', letterSpacing: -0.3, fontVariant: ['tabular-nums'], flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.inspection_number || draftLabel(item as any)}</Text>
              <StatusPill status={item.status} />
            </View>
            {meta ? <Text style={{ color: '#4B524B', marginTop: 5, lineHeight: 20, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{meta}</Text> : null}
            {gradeCode || ngCount !== null ? (
              <View style={{ flexDirection: 'row', gap: 6, marginTop: S.sm, flexWrap: 'wrap' }}>
                {gradeCode ? (
                  <View accessible accessibilityLabel={`Surface grade ${gradeCode}`}
                    style={{ backgroundColor: gradeCode.toUpperCase() === 'C' ? '#FDECEA' : gradeCode.toUpperCase() === 'A' ? '#E6F4EA' : '#FEF3C7', borderWidth: 1, borderColor: gradeCode.toUpperCase() === 'C' ? '#FF3B30' : gradeCode.toUpperCase() === 'A' ? C.ok : C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: gradeCode.toUpperCase() === 'C' ? '#B42318' : gradeCode.toUpperCase() === 'A' ? '#05603A' : '#92400E', fontSize: 11.5, fontWeight: '800', letterSpacing: 0.4 }}>Grade {gradeCode}</Text>
                  </View>) : null}
                {ngCount !== null ? (
                  <View accessible accessibilityLabel={`${ngCount} NG checkpoint${ngCount === 1 ? '' : 's'}`}
                    style={{ backgroundColor: ngCount ? '#FDECEA' : '#E6F4EA', borderWidth: 1, borderColor: ngCount ? C.ng : C.ok, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text maxFontSizeMultiplier={1.3} style={{ color: ngCount ? '#B42318' : '#05603A', fontSize: 11.5, fontWeight: '800', letterSpacing: 0.4 }}>{ngCount} NG</Text>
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
                    <Text maxFontSizeMultiplier={1.2} style={{ color: '#fff', fontSize: 10, fontWeight: '700', letterSpacing: 0.8 }}>{slot.key}</Text>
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
                    <Text maxFontSizeMultiplier={1.2} style={{ color: C.white, fontSize: 13, fontWeight: '800', letterSpacing: 0.8 }}>{slot.key}</Text>
                  </View>
                );
              })}
            </View>
            {/* INT/EXT/BIN evidence pills — present only when the payload
                actually carries that photo; otherwise "open detail". */}
            <View style={{ flexDirection: 'row', gap: 6, marginTop: S.sm, flexWrap: 'wrap' }}>
              {EVIDENCE_SLOTS.map((slot) => {
                const present = (item.photos ?? []).some((ph) => (slot.types as readonly string[]).includes(ph.photo_type));
                return (
                  <View key={slot.key} accessible accessibilityLabel={`${slot.label}: ${present ? 'photo present' : 'not in list payload, open detail to view'}`}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 5, backgroundColor: present ? '#E6F4EA' : '#F1F2EF', borderWidth: 1, borderColor: present ? C.ok : '#C9CDC9', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Icon name={present ? 'check' : 'clock'} size={12} color={present ? '#05603A' : '#4B524B'} strokeWidth={2.4} />
                    <Text maxFontSizeMultiplier={1.3} style={{ color: present ? '#05603A' : '#4B524B', fontSize: 11.5, fontWeight: '800', letterSpacing: 0.4 }}>{slot.key}{present ? '' : ' · detail'}</Text>
                  </View>);
              })}
            </View>
            <View style={{ marginTop: S.sm, alignSelf: 'flex-start' }}><GhostButton size="small" title="Open detail" icon="file" onPress={() => router.push({ pathname: '/detail/[id]', params: { id: item.id } })} /></View>
            {isReviewer && own ?
              <View accessible accessibilityLabel="Your own inspection — another QE or QM must review it. Four-eyes rule."
                style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: '#FEF3C7', borderWidth: 1, borderColor: C.amber, borderRadius: 14, padding: 12, marginTop: S.sm }}>
                <Icon name="shieldCheck" size={18} color="#92400E" />
                <Text style={{ color: '#92400E', fontWeight: '700', flex: 1, lineHeight: 20 }}>Your own inspection — another QE/QM must review it (four-eyes).</Text>
              </View> : null}
            {isReviewer && !own ? <>
              <View style={{ marginTop: S.md, marginBottom: S.sm }}>
                <Text style={{ color: '#4B524B', fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', marginBottom: 6 }}>Decision comment (required)</Text>
                <TextInput accessibilityLabel="Decision comment (required)" value={comment[item.id] || ''}
                  onChangeText={(t: string) => setComment({ ...comment, [item.id]: t })}
                  placeholder="Add required decision comment…" placeholderTextColor="#6B726B"
                  style={{ backgroundColor: '#F4F4F2', borderWidth: 1, borderColor: '#E3E5E0', borderRadius: 16, color: C.onNested, fontSize: 15.5, minHeight: 52, paddingHorizontal: 14 }} />
              </View>
              <View style={{ gap: S.sm }}>
                <DecisionButton title="Approve" icon="check" bg={C.ok} border={C.ok} color="#121412"
                  busy={busyId === item.id} disabled={!!busyId} onPress={() => review(item.id, 'APPROVE')} />
                <DecisionButton title="Request revision" icon="sync" bg="#FEF3C7" border={C.amber} color="#92400E"
                  disabled={!!busyId} onPress={() => review(item.id, 'REQUEST_REVISION')} />
                <DecisionButton title="Confirm rejection" icon="x" bg="#FFFFFF" border={C.ng} color="#C81E1E"
                  disabled={!!busyId} onPress={() => review(item.id, 'REJECT_CONFIRM')} />
              </View>
            </> : null}
          </Card>
          {isReviewer && !own ? (
            <View accessible accessibilityLabel="Four-eyes enforced: own inspections cannot be approved"
              style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, padding: 12, marginTop: S.sm }}>
              <Icon name="shieldCheck" size={16} color={C.primary} />
              <Text style={{ color: C.muted, fontSize: 12.5, flex: 1, lineHeight: 18 }}>Four-eyes enforced: own inspections cannot be approved — another QE/QM must decide those.</Text>
            </View>) : null}
          </View>);
        }} />
    </Screen>
  );
}
