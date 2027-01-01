/** Shift handover — backend-calculated shift summary, pending issues, and
 * outgoing/incoming acknowledgement (outgoing first, different users).
 * DEMO shifts are labelled as such; timings are plant-configured.
 * Obsidian & Acid-Lime: lime shift hero (real period), white Open Items
 * card, black acknowledge CTA. */
import React, { useCallback, useRef, useState } from 'react';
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
import { LOCALES, makeTranslator, TranslationKey } from '../src/i18n';
import { WEB_NO_OUTLINE } from '../src/lib/layout';
import { ShiftBriefCard } from '../src/ai/ShiftBriefCard';
const EN_T = makeTranslator('en');
const HEALTH_CATEGORY_KEYS = [
  'EXCELLENT', 'GOOD', 'NEEDS_ATTENTION', 'POOR', 'CRITICAL',
  'INSUFFICIENT_DATA',
];

function DemoPill() {
  const t = useApp()?.t ?? EN_T;
  return (
    <View accessible accessibilityLabel={t('handover.demoShiftA11y')}
      style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
      <Text style={{ color: C.amberDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>{t('handover.demoShift')}</Text>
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
  const { user, t } = useApp(); const qiView = canViewIntelligence(user); const manageHandover = canManageHandover(user);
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

  const loadSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const load = useCallback(async (refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    const seq = ++loadSeqRef.current;
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const rows = await fetchHandovers();
      if (seq === loadSeqRef.current) setHandovers(rows);
    } catch (e: any) {
      if (seq === loadSeqRef.current) setError(safeErrorMessage(e));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false); setRefreshing(false);
      }
    }
  }, [qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openDetail = async (h: ShiftHandover) => {
    const seq = ++detailSeqRef.current;
    setSelected(h); setDetailError(''); setAckError(''); setRemarks(''); setDetailLoading(true);
    try {
      const detail = await fetchHandover(h.id);
      if (seq === detailSeqRef.current) setSelected(detail);
    } catch (e: any) {
      if (seq === detailSeqRef.current) setDetailError(safeErrorMessage(e));
    } finally {
      if (seq === detailSeqRef.current) setDetailLoading(false);
    }
  };

  const doAck = async (role: AckRole) => {
    if (!selected) return;
    setAcking(role); setAckError('');
    try {
      const updated = await acknowledgeHandover(selected.id, role, remarks);
      detailSeqRef.current += 1; loadSeqRef.current += 1;
      setSelected(updated); setRemarks('');
      setHandovers((prev) => prev.map((h) => (h.id === updated.id ? { ...h, ...updated } : h)));
    } catch (e: any) {
      setAckError(e?.status === 403
        ? t('handover.ackPermissionError')
        : safeErrorMessage(e));
      // State may have changed server-side (e.g. already acknowledged) — resync.
      try { setSelected(await fetchHandover(selected.id)); } catch { /* keep shown error */ }
    } finally { setAcking(null); }
  };

  if (!qiView) return <Screen><ScreenHeader title={t('handover.title')} /><EmptyState icon="lock" title={t('intel.lockedTitle')} hint={t('intel.lockedHint')} /></Screen>;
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
                ? t('handover.ackBy', { by: slot.by ?? '—',
                    at: formatDateTime(slot.at) })
                : hint}
            </Text>
          </View>
        </View>
        {!slot.done && slot.canAck && manageHandover ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={t('handover.ackA11y', { role: slot.role === 'OUTGOING' ? t('handover.roleOutgoing') : t('handover.roleIncoming') })}
            accessibilityState={{ disabled: acking !== null }} disabled={acking !== null}
            onPress={() => doAck(slot.role)}
            style={({ pressed }) => ({ marginTop: S.sm, minHeight: 54, borderRadius: R.pill, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8, paddingHorizontal: 16, opacity: acking !== null && acking !== slot.role ? 0.5 : pressed ? 0.85 : 1 })}>
            {acking === slot.role ? <ActivityIndicator color={C.bg} /> : <>
              <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14, flexShrink: 1, textAlign: 'center', lineHeight: 19 }}>
                {t('handover.ackBtn', { role: slot.role === 'OUTGOING' ? t('handover.roleOutgoing') : t('handover.roleIncoming') })}
              </Text>
              <Icon name="check" size={17} color={C.bg} /></>}
          </Pressable>
        ) : null}
        {!slot.done && !manageHandover ? (
          <Text style={{ color: C.muted, fontSize: 13, marginTop: 6 }}>{t('handover.readOnlyRole')}</Text>
        ) : !slot.done && !slot.canAck && slot.blockedReason ? (
          <Text style={{ color: C.orangeDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 6 }}>{slot.blockedReason === 'Waiting for outgoing shift review first.'
            ? t('handover.blockedWaiting')
            : slot.blockedReason === 'Incoming acknowledgement must come from a different user than the outgoing reviewer.'
              ? t('handover.blockedDifferentUser')
              : slot.blockedReason}</Text>
        ) : null}
      </View>
    );

    return (
      <Screen>
        <Stack.Screen options={{ headerShown: false }} />
        <ScreenHeader title={t('handover.detailTitle')} />
        <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
          refreshControl={<RefreshControl refreshing={detailLoading} onRefresh={() => openDetail(selected)} tintColor={C.muted} />}>
          <View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title={t('handover.backHandovers')} icon="arrowLeft" onPress={() => setSelected(null)} /></View>
          <View style={{ height: S.md }} />
          {detailError ? <ErrorBox message={detailError} onRetry={() => openDetail(selected)} /> : null}

          <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md }}>
            <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>ASIA / KOLKATA</Text>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap', marginTop: 4 }}>
              <Text style={{ color: C.onPrimary, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, flexShrink: 1 }} numberOfLines={2}>
                {selected.shift_name ?? t('handover.shiftFallback')}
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
                {t('handover.demoTimings')}
              </Text>
            ) : null}
          </View>
          <Card style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm }}>
              <Stat label={t('handover.statTotal')} value={sum.total_inspections ?? 0} />
              <Stat label={t('status.APPROVED')} value={sum.approved ?? 0} color={C.okDark} />
              <Stat label={t('status.REJECTED')} value={sum.rejected ?? 0} color={(sum.rejected ?? 0) > 0 ? C.ngDark : undefined} />
              <Stat label={t('status.PENDING')} value={sum.pending ?? 0} />
              <Stat label={t('status.UNDER_REVIEW')} value={sum.under_review ?? 0} color={(sum.under_review ?? 0) > 0 ? C.amberDark : undefined} />
              <Stat label={t('handover.statPendingReviews')} value={sum.pending_quality_reviews ?? 0} />
              <Stat label={t('handover.statRepeatAlerts')} value={sum.repeat_defect_alerts_open ?? 0} color={(sum.repeat_defect_alerts_open ?? 0) > 0 ? C.ngDark : undefined} />
              <Stat label={t('handover.statEscalations')} value={sum.open_escalations ?? 0} color={(sum.open_escalations ?? 0) > 0 ? C.ngDark : undefined} />
            </View>

            {(sum.ng_checkpoint_summary ?? []).length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>{t('handover.ngCheckpointsShift')}</Text>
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
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>{t('handover.machinesAttention')}</Text>
                {sum.machines_requiring_attention!.map((row, i) => (
                  <Text key={i} style={{ color: C.text, fontSize: 14, lineHeight: 21 }}>
                    {t('handover.healthLine', {
                      code: row.machine_code ?? '—',
                      score: scoreLabel(row.score),
                      category: HEALTH_CATEGORY_KEYS.includes(
                          (row.category || '').toUpperCase())
                        ? t(`health.category.${(row.category || '').toUpperCase()}` as TranslationKey)
                        : prettyEnum(row.category) })}
                  </Text>
                ))}
              </View>
            ) : null}
          </Card>

          <View style={{ marginBottom: S.md, backgroundColor: C.card, borderRadius: 28, padding: S.lg }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap', marginBottom: S.sm }}>
              <Text style={{ color: C.text, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>{t('handover.openItems', { count: items.length })}</Text>
              <View accessible accessibilityLabel={ack.complete ? t('handover.acknowledged') : t('handover.pendingAckA11y')}
                style={{ backgroundColor: ack.complete ? C.okBg : C.amberBg, borderWidth: 1, borderColor: ack.complete ? C.ok : C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                <Text style={{ color: ack.complete ? C.ok : C.amberDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{ack.complete ? t('handover.acknowledged') : t('handover.pendingAck')}</Text>
              </View>
            </View>
            {detailLoading && items.length === 0 ? <Skeleton height={64} /> : items.length === 0 ? (
              <Text style={{ color: C.muted, lineHeight: 20 }}>{t('handover.noOpenItems')}</Text>
            ) : items.map((item) => (
              <View key={item.id} style={{ flexDirection: 'row', gap: S.sm, paddingVertical: 8, borderTopWidth: 1, borderTopColor: C.border }}>
                <Icon name="alertTriangle" size={19} color={item.item_type === 'OPEN_ESCALATION' ? C.ngDark : C.orangeDark} />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20 }}>{item.title}</Text>
                  <Text style={{ color: C.muted, fontSize: 12, marginTop: 2 }}>
                    {prettyEnum(item.item_type)} · {`status.${(item.status || '').toUpperCase()}` in LOCALES.en
                      ? t(`status.${(item.status || '').toUpperCase()}` as TranslationKey)
                      : prettyEnum(item.status)}
                  </Text>
                </View>
              </View>
            ))}
          </View>

          {/* AI shift brief (blueprint p.06): locked SQL tiles + draft
              prose copied into editable remarks; hidden when AI off. */}
          <ShiftBriefCard handoverId={selected.id}
            onCopyToHandover={(draftText) => setRemarks(draftText)} />

          <View style={{ backgroundColor: C.card, borderRadius: 28, padding: S.lg }}>
            <Text style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.sm }}>{t('handover.acknowledgement')}</Text>
            {ack.complete ? (
              <Text style={{ color: C.okDark, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.md }}>
                {t('handover.complete')}
              </Text>
            ) : (
              <View style={{ marginBottom: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: 6 }}>{t('handover.remarksOptional')}</Text>
                <TextInput accessibilityLabel={t('handover.remarksA11y')} value={remarks} onChangeText={setRemarks}
                  placeholder={t('handover.remarksPlaceholder')} placeholderTextColor={C.faint} multiline
                  style={[{ minHeight: 84, borderRadius: 16, backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border, paddingHorizontal: 14, paddingVertical: 12, color: C.text, fontSize: 15, textAlignVertical: 'top' }, WEB_NO_OUTLINE]} />
              </View>
            )}
            {ackError ? <ErrorBox message={ackError} /> : null}
            {ackBlock(ack.outgoing, t('handover.outgoingTitle'), t('handover.outgoingHint'))}
            {ackBlock(ack.incoming, t('handover.incomingTitle'), t('handover.incomingHint'))}
          </View>
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title={t('handover.title')} />
      <FlatList data={handovers} keyExtractor={(h) => h.id}
        // No removeClippedSubviews: header holds the remarks TextInput.
        initialNumToRender={8} maxToRenderPerBatch={8} windowSize={7}
        updateCellsBatchingPeriod={50}
        contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            {t('handover.listIntro')}
          </Text>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={104} /><Skeleton height={104} /></>
          : !error ? <EmptyState icon="handover" title={t('handover.noHandovers')}
              hint={t('handover.noHandoversHint')} actionTitle={t('common.retry')} onAction={() => load()} /> : null}
        renderItem={({ item }) => {
          const sum = item.summary ?? {};
          const ack = handoverAckState(item, user?.id);
          return (
            <Card accessibilityLabel={t('handover.cardA11y', {
              shift: item.shift_name ?? t('handover.shiftFallback'),
              area: item.area_name ?? '',
              status: `status.${(item.status || '').toUpperCase()}` in LOCALES.en
                ? t(`status.${(item.status || '').toUpperCase()}` as TranslationKey)
                : prettyEnum(item.status),
              demo: item.shift_is_demo ? t('handover.cardDemoSuffix') : '' })}
              onPress={() => openDetail(item)} style={{ marginBottom: S.sm, borderLeftWidth: 5, borderLeftColor: C.hairline }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 21 }} numberOfLines={2}>
                  {item.shift_name ?? t('handover.shiftFallback')}
                </Text>
                {item.shift_is_demo ? <DemoPill /> : null}
                <StatusPill status={item.status} />
                <Icon name="chevronRight" size={20} color={C.muted} />
              </View>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 19 }}>
                {item.area_name || item.area_code || ''} · {formatPeriod(item.period_start, item.period_end)}
              </Text>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                {t('handover.summaryLine', {
                  total: sum.total_inspections ?? 0,
                  rejected: sum.rejected ?? 0,
                  alerts: sum.repeat_defect_alerts_open ?? 0,
                  reviews: sum.pending_quality_reviews ?? 0 })}
              </Text>
              <Text style={{ color: ack.complete ? C.ok : C.amberDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 4 }}>
                {ack.complete ? t('handover.bothAcked')
                  : ack.outgoing.done ? t('handover.waitingIncoming')
                  : t('handover.waitingOutgoing')}
              </Text>
            </Card>
          );
        }} />
    </Screen>
  );
}
