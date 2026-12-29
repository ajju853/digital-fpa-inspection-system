/** Shift handover — backend-calculated shift summary, pending issues, and
 * outgoing/incoming acknowledgement (outgoing first, different users).
 * DEMO shifts are labelled as such; timings are plant-configured.
 * Obsidian & Acid-Lime: lime shift hero (real period), white Open Items
 * card, black acknowledge CTA. */
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from 'react-native';
import { Stack, useFocusEffect } from 'expo-router';
import {
  Card, EmptyState, ErrorBox, GhostButton, IconTile,
  Screen, ScreenHeader, SectionTitle, Skeleton, StatusPill,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { useApp } from '../src/lib/store';
import { canManageHandover, canViewIntelligence } from '../src/lib/roles';
import { safeErrorMessage } from '../src/lib/validate';
import {
  AckRole, AckSlotState, ShiftHandover, acknowledgeHandover, fetchHandover,
  fetchHandovers, formatDateTime, formatPeriod, handoverAckState, prettyEnum, scoreLabel,
} from '../src/lib/intelligence';

function DemoPill() {
  return (
    <View accessible accessibilityLabel="Demo shift configuration"
      style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
      <Text style={{ color: C.amberDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>DEMO SHIFT</Text>
    </View>
  );
}

function Stat({ label, value, color }: { label: string; value: number; color?: string }) {
  return (
    <View style={{ width: '31%', minHeight: 80, justifyContent: 'center', backgroundColor: C.surfaceMuted, borderRadius: R.ctrl, paddingVertical: 10, paddingHorizontal: 8, alignItems: 'center' }}>
      <Text style={{ color: color ?? C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700' }}>{value}</Text>
      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', textAlign: 'center', lineHeight: 14, marginTop: 2 }}>{label}</Text>
    </View>
  );
}

export default function ShiftHandoverScreen() {
  const { user } = useApp(); const qiView = canViewIntelligence(user); const manageHandover = canManageHandover(user);
  const [handovers, setHandovers] = useState<ShiftHandover[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<ShiftHandover | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [remarks, setRemarks] = useState('');
  const [acking, setAcking] = useState<AckRole | null>(null);
  const [ackError, setAckError] = useState('');

  const load = useCallback(async (refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try { setHandovers(await fetchHandovers()); }
    catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, [qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openDetail = async (h: ShiftHandover) => {
    setSelected(h); setDetailError(''); setAckError(''); setRemarks(''); setDetailLoading(true);
    try { setSelected(await fetchHandover(h.id)); }
    catch (e: any) { setDetailError(safeErrorMessage(e)); }
    finally { setDetailLoading(false); }
  };

  const doAck = async (role: AckRole) => {
    if (!selected) return;
    setAcking(role); setAckError('');
    try {
      const updated = await acknowledgeHandover(selected.id, role, remarks);
      setSelected(updated); setRemarks('');
      setHandovers((prev) => prev.map((h) => (h.id === updated.id ? { ...h, ...updated } : h)));
    } catch (e: any) {
      setAckError(e?.status === 403
        ? 'You do not have permission to acknowledge this handover.'
        : safeErrorMessage(e));
      // State may have changed server-side (e.g. already acknowledged) — resync.
      try { setSelected(await fetchHandover(selected.id)); } catch { /* keep shown error */ }
    } finally { setAcking(null); }
  };

  if (!qiView) return <Screen><ScreenHeader title="Shift handover" /><EmptyState icon="lock" title="Quality Intelligence is QE / QM / Admin" hint="Repeat-defect alerts, machine health and shift handover are for Quality Engineer, Quality Manager and Administrator (view-only). Inspectors get the repeat-defect warning while starting an inspection." /></Screen>;
  if (selected) {
    const sum = selected.summary ?? {};
    const ack = handoverAckState(selected, user?.id);
    const items = selected.items ?? [];
    const ackBlock = (slot: AckSlotState, title: string, hint: string) => (
      <View style={{ marginBottom: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
          <IconTile name={slot.done ? 'checkCircle' : 'clock'} size={38} iconSize={20} radius={12}
            bg={slot.done ? C.okBg : C.surfaceMuted} color={slot.done ? C.okDark : C.muted} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15 }}>{title}</Text>
            <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18 }}>
              {slot.done
                ? `Acknowledged by ${slot.by ?? '—'} · ${formatDateTime(slot.at)}`
                : hint}
            </Text>
          </View>
        </View>
        {!slot.done && slot.canAck && manageHandover ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={`Acknowledge as ${slot.role === 'OUTGOING' ? 'outgoing' : 'incoming'} shift`}
            accessibilityState={{ disabled: acking !== null }} disabled={acking !== null}
            onPress={() => doAck(slot.role)}
            style={({ pressed }) => ({ marginTop: S.sm, minHeight: 54, borderRadius: R.pill, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8, paddingHorizontal: 16, opacity: acking !== null && acking !== slot.role ? 0.5 : pressed ? 0.85 : 1 })}>
            {acking === slot.role ? <ActivityIndicator color={C.bg} /> : <>
              <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14, flexShrink: 1, textAlign: 'center', lineHeight: 19 }}>
                {`Acknowledge Handover — ${slot.role === 'OUTGOING' ? 'outgoing' : 'incoming'} shift`}
              </Text>
              <Icon name="check" size={17} color={C.bg} /></>}
          </Pressable>
        ) : null}
        {!slot.done && !manageHandover ? (
          <Text style={{ color: C.muted, fontSize: 13, marginTop: 6 }}>Read-only for your role — acknowledgement is for Quality Engineer / Quality Manager.</Text>
        ) : !slot.done && !slot.canAck && slot.blockedReason ? (
          <Text style={{ color: C.orangeDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 6 }}>{slot.blockedReason}</Text>
        ) : null}
      </View>
    );

    return (
      <Screen>
        <Stack.Screen options={{ headerShown: false }} />
        <ScreenHeader title="Shift handover detail" />
        <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
          refreshControl={<RefreshControl refreshing={detailLoading} onRefresh={() => openDetail(selected)} tintColor={C.muted} />}>
          <View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title="Back to handovers" icon="arrowLeft" onPress={() => setSelected(null)} /></View>
          <View style={{ height: S.md }} />
          {detailError ? <ErrorBox message={detailError} onRetry={() => openDetail(selected)} /> : null}

          <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md }}>
            <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>ASIA / KOLKATA</Text>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap', marginTop: 4 }}>
              <Text style={{ color: C.onPrimary, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, flexShrink: 1 }} numberOfLines={2}>
                {selected.shift_name ?? 'Shift'}
              </Text>
              {selected.shift_is_demo ? <DemoPill /> : null}
              <StatusPill status={selected.status} />
            </View>
            <Text style={{ color: C.onPrimary, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 4, lineHeight: 19, opacity: 0.8 }}>
              {selected.area_name || selected.area_code || ''}
              {'\n'}{formatPeriod(selected.period_start, selected.period_end)}
            </Text>
            {selected.shift_is_demo ? (
              <Text style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 4 }}>
                Demo shift timings — plant must confirm real shift timings.
              </Text>
            ) : null}
          </View>
          <Card style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm }}>
              <Stat label="Total inspections" value={sum.total_inspections ?? 0} />
              <Stat label="Approved" value={sum.approved ?? 0} color={C.okDark} />
              <Stat label="Rejected" value={sum.rejected ?? 0} color={(sum.rejected ?? 0) > 0 ? C.ngDark : undefined} />
              <Stat label="Pending" value={sum.pending ?? 0} />
              <Stat label="Under review" value={sum.under_review ?? 0} color={(sum.under_review ?? 0) > 0 ? C.amberDark : undefined} />
              <Stat label="Pending quality reviews" value={sum.pending_quality_reviews ?? 0} />
              <Stat label="Repeat-defect alerts open" value={sum.repeat_defect_alerts_open ?? 0} color={(sum.repeat_defect_alerts_open ?? 0) > 0 ? C.ngDark : undefined} />
              <Stat label="Open escalations" value={sum.open_escalations ?? 0} color={(sum.open_escalations ?? 0) > 0 ? C.ngDark : undefined} />
            </View>

            {(sum.ng_checkpoint_summary ?? []).length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>NG CHECKPOINTS THIS SHIFT</Text>
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm }}>
                  {sum.ng_checkpoint_summary!.map((row) => (
                    <View key={row.checkpoint_code} style={{ backgroundColor: C.ngBg, borderWidth: 1, borderColor: C.ng, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                      <Text style={{ color: C.ngDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{row.checkpoint_code} · {row.ng_count} NG</Text>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}

            {(sum.machines_requiring_attention ?? []).length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>MACHINES REQUIRING ATTENTION</Text>
                {sum.machines_requiring_attention!.map((row, i) => (
                  <Text key={i} style={{ color: C.text, fontSize: 14, lineHeight: 21 }}>
                    {row.machine_code ?? '—'} · health {scoreLabel(row.score)} · {prettyEnum(row.category)}
                  </Text>
                ))}
              </View>
            ) : null}
          </Card>

          <View style={{ marginBottom: S.md, backgroundColor: C.card, borderRadius: 28, padding: S.lg }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap', marginBottom: S.sm }}>
              <Text style={{ color: C.text, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>Open Items ({items.length})</Text>
              <View accessible accessibilityLabel={ack.complete ? 'Acknowledged' : 'Pending acknowledgement'}
                style={{ backgroundColor: ack.complete ? C.okBg : C.amberBg, borderWidth: 1, borderColor: ack.complete ? C.ok : C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                <Text style={{ color: ack.complete ? C.ok : C.amberDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{ack.complete ? 'Acknowledged' : 'Pending Ack'}</Text>
              </View>
            </View>
            {detailLoading && items.length === 0 ? <Skeleton height={64} /> : items.length === 0 ? (
              <Text style={{ color: C.muted, lineHeight: 20 }}>No unresolved issues carried into this handover.</Text>
            ) : items.map((item) => (
              <View key={item.id} style={{ flexDirection: 'row', gap: S.sm, paddingVertical: 8, borderTopWidth: 1, borderTopColor: C.border }}>
                <Icon name="alertTriangle" size={19} color={item.item_type === 'OPEN_ESCALATION' ? C.ngDark : C.orangeDark} />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20 }}>{item.title}</Text>
                  <Text style={{ color: C.muted, fontSize: 12, marginTop: 2 }}>
                    {prettyEnum(item.item_type)} · {prettyEnum(item.status)}
                  </Text>
                </View>
              </View>
            ))}
          </View>

          <View style={{ backgroundColor: C.card, borderRadius: 28, padding: S.lg }}>
            <Text style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.sm }}>Acknowledgement</Text>
            {ack.complete ? (
              <Text style={{ color: C.okDark, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.md }}>
                Handover completed — both shifts have acknowledged.
              </Text>
            ) : (
              <View style={{ marginBottom: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: 6 }}>REMARKS (OPTIONAL)</Text>
                <TextInput accessibilityLabel="Remarks (optional)" value={remarks} onChangeText={setRemarks}
                  placeholder="Notes for the next shift…" placeholderTextColor={C.faint} multiline
                  style={{ minHeight: 84, borderRadius: 16, backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border, paddingHorizontal: 14, paddingVertical: 12, color: C.text, fontSize: 15, textAlignVertical: 'top' }} />
              </View>
            )}
            {ackError ? <ErrorBox message={ackError} /> : null}
            {ackBlock(ack.outgoing, 'Outgoing shift review', 'Outgoing shift confirms the summary and pending issues.')}
            {ackBlock(ack.incoming, 'Incoming shift acknowledgement', 'Incoming shift confirms they have received the pending issues.')}
          </View>
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title="Shift handover" />
      <FlatList data={handovers} keyExtractor={(h) => h.id}
        // No removeClippedSubviews: header holds the remarks TextInput.
        initialNumToRender={8} maxToRenderPerBatch={8} windowSize={7}
        updateCellsBatchingPeriod={50}
        contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            Server-calculated summary per shift and area. Tap a handover to review pending issues and acknowledge.
          </Text>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={104} /><Skeleton height={104} /></>
          : !error ? <EmptyState icon="handover" title="No handovers yet"
              hint="Handovers appear here after a shift period ends." actionTitle="Retry" onAction={() => load()} /> : null}
        renderItem={({ item }) => {
          const sum = item.summary ?? {};
          const ack = handoverAckState(item, user?.id);
          return (
            <Card accessibilityLabel={`${item.shift_name ?? 'Shift'} handover, ${item.area_name ?? ''}, status ${prettyEnum(item.status)}${item.shift_is_demo ? ', demo shift' : ''}. Open detail.`}
              onPress={() => openDetail(item)} style={{ marginBottom: S.sm, borderLeftWidth: 5, borderLeftColor: C.hairline }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 21 }} numberOfLines={2}>
                  {item.shift_name ?? 'Shift'}
                </Text>
                {item.shift_is_demo ? <DemoPill /> : null}
                <StatusPill status={item.status} />
                <Icon name="chevronRight" size={20} color={C.muted} />
              </View>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 19 }}>
                {item.area_name || item.area_code || ''} · {formatPeriod(item.period_start, item.period_end)}
              </Text>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                {sum.total_inspections ?? 0} inspections · {sum.rejected ?? 0} rejected ·{' '}
                {sum.repeat_defect_alerts_open ?? 0} open alert(s) · {sum.pending_quality_reviews ?? 0} pending review(s)
              </Text>
              <Text style={{ color: ack.complete ? C.ok : C.amberDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 4 }}>
                {ack.complete ? 'Both shifts acknowledged'
                  : ack.outgoing.done ? 'Waiting for incoming acknowledgement'
                  : 'Waiting for outgoing review'}
              </Text>
            </Card>
          );
        }} />
    </Screen>
  );
}
