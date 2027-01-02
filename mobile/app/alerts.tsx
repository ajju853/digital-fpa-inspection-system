/** Repeat-defect alerts — severity-coloured list, QE/QM acknowledgement.
 * QE/QM acknowledge; Administrator views read-only (no ack button);
 * Inspector has no QI access. Any 403 is surfaced, never swallowed.
 * Obsidian & Acid-Lime: filter pills, white severity card, black
 * Acknowledge, amber escalation-deadline state (escalation is automatic
 * server-side — there is no manual escalate endpoint to call). */
import React, { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, RefreshControl, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  EmptyState, ErrorBox, Field, GhostButton, IconTile, Screen, ScreenHeader, Skeleton, StatusPill,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { useApp } from '../src/lib/store';
import { canManageAlerts, canViewIntelligence } from '../src/lib/roles';
import { safeErrorMessage } from '../src/lib/validate';
import {
  ACTIVE_ALERT_STATUSES, QualityAlert, acknowledgeAlert, alertStatusLabel,
  canAcknowledgeAlert, fetchAlerts, formatDateTime, isAlertOverdue,
  severityMeta, sortAlertsByUrgency,
} from '../src/lib/intelligence';
import type { TranslationKey } from '../src/i18n';

const FILTERS: { key: string; labelKey: TranslationKey; statuses: string[] }[] = [
  { key: 'active', labelKey: 'alerts.filterActive', statuses: ACTIVE_ALERT_STATUSES },
  { key: 'open', labelKey: 'alerts.filterOpen', statuses: ['OPEN'] },
  { key: 'ack', labelKey: 'alerts.filterAck', statuses: ['ACKNOWLEDGED'] },
  { key: 'esc', labelKey: 'alerts.filterEscalated', statuses: ['ESCALATED'] },
  { key: 'closed', labelKey: 'alerts.filterClosed', statuses: ['RESOLVED', 'CLOSED'] },
];

export default function Alerts() {
  const router = useRouter(); const insets = useSafeAreaInsets();
  const { user, t } = useApp(); const qiView = canViewIntelligence(user);
  const [filter, setFilter] = useState(FILTERS[0]);
  const [alerts, setAlerts] = useState<QualityAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [ackFor, setAckFor] = useState<string | null>(null);
  const [remarks, setRemarks] = useState('');
  const [acking, setAcking] = useState(false);
  const [ackError, setAckError] = useState('');

  const loadSeqRef = useRef(0);
  const load = useCallback(async (f = filter, refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    const seq = ++loadSeqRef.current;
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const rows = sortAlertsByUrgency(await fetchAlerts(f.statuses));
      if (seq === loadSeqRef.current) setAlerts(rows);
    } catch (e: any) {
      if (seq === loadSeqRef.current) setError(safeErrorMessage(e));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false); setRefreshing(false);
      }
    }
  }, [filter, qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickFilter = (f: typeof FILTERS[number]) => { setFilter(f); setAckFor(null); load(f); };

  const doAck = async (alert: QualityAlert) => {
    setAcking(true); setAckError('');
    try {
      const updated = await acknowledgeAlert(alert.id, remarks);
      // Invalidate any in-flight load so it cannot resurrect the
      // pre-ack status, and refilter: an OPEN-filter list must drop
      // the now-ACKNOWLEDGED alert instead of showing it as open.
      loadSeqRef.current += 1;
      setAlerts((prev) => prev
        .map((a) => (a.id === alert.id ? { ...a, ...updated } : a))
        .filter((a) => filter.statuses.includes(a.status)));
      setAckFor(null); setRemarks('');
    } catch (e: any) {
      setAckError(e?.status === 403
        ? t('alerts.ackForbidden')
        : safeErrorMessage(e));
    } finally { setAcking(false); }
  };

  if (!qiView) return <Screen><ScreenHeader title={t('alerts.title')} /><EmptyState icon="lock" title={t('alerts.qiGateTitle')} hint={t('alerts.qiGateHint')} /></Screen>;
  return (
    <Screen>
      <ScreenHeader title={t('alerts.title')} />
      <FlatList data={alerts} keyExtractor={(a) => a.id}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ padding: S.md, paddingTop: S.sm, paddingBottom: Math.max(insets.bottom, 20) + 24, width: '100%', maxWidth: 760, alignSelf: 'center' }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(filter, true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Quality Intelligence hub entry — this screen is already
              canViewIntelligence-gated above (QE/QM act, Admin view,
              Inspector none); the explicit qiView guard keeps the card
              role-correct even if that gate ever moves. Without this
              link the hub (machine health / shift handover / defect
              history / 4M change) had no inbound navigation. */}
          {qiView ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={t('alerts.qiA11y')}
              onPress={() => router.push('/intelligence')}
              style={({ pressed }) => ({
                flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48,
                backgroundColor: C.card, borderRadius: 24, borderWidth: 1, borderColor: C.border,
                padding: S.md, marginBottom: S.sm, opacity: pressed ? 0.85 : 1,
              })}>
              <IconTile name="intelligence" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21 }} numberOfLines={2}>
                  {t('alerts.qi')}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>
                  {t('alerts.qiSub')}
                </Text>
              </View>
              <View style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: C.surfaceMuted, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="arrowRight" size={16} color={C.text} />
              </View>
            </Pressable>
          ) : null}
          {/* Header already titles this screen — no duplicate heading. */}
          <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>
            {t('alerts.intro')}
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.sm }}>
            {FILTERS.map((f) => {
              const selected = f.key === filter.key;
              return (
                <Pressable key={f.key} accessibilityRole="button" accessibilityState={{ selected }}
                  accessibilityLabel={t('alerts.showFilter', { label: t(f.labelKey) })} onPress={() => pickFilter(f)}
                  style={({ pressed }) => ({
                    borderRadius: R.pill, borderWidth: 1, paddingHorizontal: 14, minHeight: 48, justifyContent: 'center',
                    backgroundColor: selected ? C.text : C.card,
                    borderColor: selected ? C.text : C.border, opacity: pressed ? 0.8 : 1,
                  })}>
                  <Text style={{ color: selected ? C.bg : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{t(f.labelKey)}</Text>
                </Pressable>
              );
            })}
          </View>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={110} /><Skeleton height={110} /></>
          : !error ? <EmptyState icon="checkCircle" title={t('alerts.noAlerts')}
              hint={t('alerts.noAlertsHint', { filter: t(filter.labelKey).toLowerCase() })}
              actionTitle={t('alerts.refresh')} onAction={() => load()} /> : null}
        renderItem={({ item }) => {
          const sev = severityMeta(item.severity);
          const overdue = isAlertOverdue(item);
          const canAck = canAcknowledgeAlert(item, user?.permissions) && canManageAlerts(user);
          const ackOpen = ackFor === item.id;
          const where = [item.machine_code, item.area_name || item.area_code].filter(Boolean).join(' · ');
          return (
            <View style={{ marginBottom: S.sm, backgroundColor: C.card, borderRadius: 24, padding: S.lg, borderLeftWidth: 5, borderLeftColor: sev.color }}>
              <Pressable accessibilityRole="button"
                accessibilityLabel={t('alerts.severityA11y', { severity: sev.label, checkpoint: item.checkpoint_code ?? t('alerts.unknown'), count: item.repeat_count, status: alertStatusLabel(item.status) })}
                onPress={() => router.push({
                  pathname: '/defect-history',
                  params: {
                    ...(item.checkpoint_code ? { checkpoint_code: item.checkpoint_code } : {}),
                    ...(item.machine_id ? { machine_id: item.machine_id } : {}),
                    ...(item.machine_code ? { machine_code: item.machine_code } : {}),
                  },
                })}
                style={({ pressed }) => ({ opacity: pressed ? 0.85 : 1 })}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: sev.bg, borderWidth: 1, borderColor: sev.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: sev.color }} />
                    <Text style={{ color: sev.textColor, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>{sev.label.toUpperCase()}</Text>
                  </View>
                  <StatusPill status={item.status} />
                  <View style={{ flex: 1 }} />
                  <Icon name="chevronRight" size={19} color={C.muted} />
                </View>
                <Text style={{ color: C.text, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm }} numberOfLines={2}>
                  {item.machine_code ?? t('alerts.machine')} · {item.checkpoint_code ?? '—'}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                  {t('alerts.repeatOccurrences', { count: item.repeat_count, hours: item.window_hours })}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                  {where ? `${where} · ` : ''}{item.scope === 'AREA' ? t('alerts.areaPattern') : t('alerts.machinePattern')}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2 }}>
                  {t('alerts.raised', { date: formatDateTime(item.created_at) })}
                  {item.acknowledged_at ? ` · ${t('alerts.acknowledged', { date: formatDateTime(item.acknowledged_at) })}` : ''}
                </Text>
                {item.escalation_deadline && (item.status === 'OPEN' || item.status === 'ESCALATED') ? (
                  <View accessible accessibilityLabel={item.status === 'ESCALATED'
                      ? t('alerts.escalatedA11y', { date: formatDateTime(item.escalation_deadline) })
                      : overdue ? t('alerts.escalationOverdue', { date: formatDateTime(item.escalation_deadline) })
                      : t('alerts.escalatesBy', { date: formatDateTime(item.escalation_deadline) })}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: S.sm, alignSelf: 'flex-start', backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 7 }}>
                    <Icon name="alertTriangle" size={15} color={C.amberDark} />
                    <Text style={{ color: C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>
                      {item.status === 'ESCALATED' ? t('alerts.escalatedOverdue', { date: formatDateTime(item.escalation_deadline) })
                        : overdue ? t('alerts.escalationOverdue', { date: formatDateTime(item.escalation_deadline) })
                        : t('alerts.escalatesBy', { date: formatDateTime(item.escalation_deadline) })}
                    </Text>
                  </View>
                ) : null}
                {item.resolution_remarks ? (
                  <Text style={{ color: C.muted, fontSize: 13, marginTop: 4 }}>{t('alerts.resolution', { remarks: item.resolution_remarks })}</Text>
                ) : null}
              </Pressable>

              {canAck && !ackOpen ? (
                <Pressable accessibilityRole="button" accessibilityLabel={t('alerts.acknowledgeA11y')}
                  onPress={() => { setAckFor(item.id); setRemarks(''); setAckError(''); }}
                  style={({ pressed }) => ({ marginTop: S.md, minHeight: 52, borderRadius: R.pill, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8, opacity: pressed ? 0.85 : 1 })}>
                  <Icon name="check" size={17} color={C.bg} />
                  <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }}>{t('alerts.acknowledge')}</Text>
                </Pressable>
              ) : null}
              {canAck && ackOpen ? (
                <View style={{ marginTop: S.md, backgroundColor: C.bg, borderRadius: 20, padding: S.md }}>
                  <Field label={t('alerts.remarksOptional')} value={remarks} onChangeText={setRemarks}
                    placeholder={t('alerts.remarksPlaceholder')} multiline />
                  {ackError ? <ErrorBox message={ackError} /> : null}
                  {/* Wrap: Confirm + Cancel overflowed the card's right
                      edge at 390pt (Cancel clipped off-card). */}
                  <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'center', flexWrap: 'wrap' }}>
                    <Pressable accessibilityRole="button" accessibilityLabel={t('alerts.confirmAck')}
                      accessibilityState={{ disabled: acking }} disabled={acking} onPress={() => doAck(item)}
                      style={({ pressed }) => ({ minHeight: 48, borderRadius: R.pill, backgroundColor: C.text, borderWidth: 1, borderColor: C.border, paddingHorizontal: 18, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, flexShrink: 1, opacity: acking ? 0.6 : pressed ? 0.85 : 1 })}>
                      {acking ? <ActivityIndicator color={C.bg} /> : <>
                        <Icon name="check" size={16} color={C.bg} />
                        <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, flexShrink: 1, textAlign: 'center' }}>{t('alerts.confirmAck')}</Text></>}
                    </Pressable>
                    <GhostButton size="small" title={t('common.cancel')} onPress={() => { setAckFor(null); setAckError(''); }} />
                  </View>
                </View>
              ) : null}
              {!canAck && (item.status === 'OPEN' || item.status === 'ESCALATED') ? (
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: S.md }}>
                  <IconTile name="lock" size={26} iconSize={14} radius={8} bg={C.surfaceMuted} color={C.muted} />
                  <Text style={{ color: C.muted, fontSize: 13, flex: 1 }}>
                    {t('alerts.ackForQeQm')}
                  </Text>
                </View>
              ) : null}
            </View>
          );
        }} />
    </Screen>
  );
}
