/** Repeat-defect alerts — severity-coloured list, QE/QM acknowledgement.
 * QE/QM acknowledge; Administrator views read-only (no ack button);
 * Inspector has no QI access. Any 403 is surfaced, never swallowed.
 * Obsidian & Acid-Lime: filter pills, white severity card, black
 * Acknowledge, amber escalation-deadline state (escalation is automatic
 * server-side — there is no manual escalate endpoint to call). */
import React, { useCallback, useState } from 'react';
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

const FILTERS: { key: string; label: string; statuses: string[] }[] = [
  { key: 'active', label: 'Active', statuses: ACTIVE_ALERT_STATUSES },
  { key: 'open', label: 'Open', statuses: ['OPEN'] },
  { key: 'ack', label: 'Acknowledged', statuses: ['ACKNOWLEDGED'] },
  { key: 'esc', label: 'Escalated', statuses: ['ESCALATED'] },
  { key: 'closed', label: 'Resolved / closed', statuses: ['RESOLVED', 'CLOSED'] },
];

export default function Alerts() {
  const router = useRouter(); const insets = useSafeAreaInsets();
  const { user } = useApp(); const qiView = canViewIntelligence(user);
  const [filter, setFilter] = useState(FILTERS[0]);
  const [alerts, setAlerts] = useState<QualityAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [ackFor, setAckFor] = useState<string | null>(null);
  const [remarks, setRemarks] = useState('');
  const [acking, setAcking] = useState(false);
  const [ackError, setAckError] = useState('');

  const load = useCallback(async (f = filter, refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try { setAlerts(sortAlertsByUrgency(await fetchAlerts(f.statuses))); }
    catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, [filter, qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickFilter = (f: typeof FILTERS[number]) => { setFilter(f); setAckFor(null); load(f); };

  const doAck = async (alert: QualityAlert) => {
    setAcking(true); setAckError('');
    try {
      const updated = await acknowledgeAlert(alert.id, remarks);
      setAlerts((prev) => prev.map((a) => (a.id === alert.id ? { ...a, ...updated } : a)));
      setAckFor(null); setRemarks('');
    } catch (e: any) {
      setAckError(e?.status === 403
        ? 'Only Quality Engineer / Quality Manager can acknowledge alerts.'
        : safeErrorMessage(e));
    } finally { setAcking(false); }
  };

  if (!qiView) return <Screen><ScreenHeader title="Repeat-defect alerts" /><EmptyState icon="lock" title="Quality Intelligence is QE / QM / Admin" hint="Repeat-defect alerts, machine health and shift handover are for Quality Engineer, Quality Manager and Administrator (view-only). Inspectors get the repeat-defect warning while starting an inspection." /></Screen>;
  return (
    <Screen>
      <ScreenHeader title="Repeat-defect alerts" />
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
              accessibilityLabel="Open Quality intelligence: machine health, shift handover, defect history and 4M changes"
              onPress={() => router.push('/intelligence')}
              style={({ pressed }) => ({
                flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 48,
                backgroundColor: C.card, borderRadius: 24, borderWidth: 1, borderColor: C.border,
                padding: S.md, marginBottom: S.sm, opacity: pressed ? 0.85 : 1,
              })}>
              <IconTile name="intelligence" size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21 }} numberOfLines={2}>
                  Quality intelligence
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>
                  Machine health · shift handover · defect history · 4M changes
                </Text>
              </View>
              <View style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: C.surfaceMuted, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="arrowRight" size={16} color={C.text} />
              </View>
            </Pressable>
          ) : null}
          {/* Header already titles this screen — no duplicate heading. */}
          <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>
            Raised automatically when the same checkpoint keeps failing NG. Tap an alert for its defect history.
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.sm }}>
            {FILTERS.map((f) => {
              const selected = f.key === filter.key;
              return (
                <Pressable key={f.key} accessibilityRole="button" accessibilityState={{ selected }}
                  accessibilityLabel={`Show ${f.label} alerts`} onPress={() => pickFilter(f)}
                  style={({ pressed }) => ({
                    borderRadius: R.pill, borderWidth: 1, paddingHorizontal: 14, minHeight: 48, justifyContent: 'center',
                    backgroundColor: selected ? C.text : C.card,
                    borderColor: selected ? C.text : C.border, opacity: pressed ? 0.8 : 1,
                  })}>
                  <Text style={{ color: selected ? C.bg : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{f.label}</Text>
                </Pressable>
              );
            })}
          </View>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={110} /><Skeleton height={110} /></>
          : !error ? <EmptyState icon="checkCircle" title="No alerts here"
              hint={`No ${filter.label.toLowerCase()} repeat-defect alerts right now.`}
              actionTitle="Refresh" onAction={() => load()} /> : null}
        renderItem={({ item }) => {
          const sev = severityMeta(item.severity);
          const overdue = isAlertOverdue(item);
          const canAck = canAcknowledgeAlert(item, user?.permissions) && canManageAlerts(user);
          const ackOpen = ackFor === item.id;
          const where = [item.machine_code, item.area_name || item.area_code].filter(Boolean).join(' · ');
          return (
            <View style={{ marginBottom: S.sm, backgroundColor: C.card, borderRadius: 24, padding: S.lg, borderLeftWidth: 5, borderLeftColor: sev.color }}>
              <Pressable accessibilityRole="button"
                accessibilityLabel={`${sev.label} severity alert, checkpoint ${item.checkpoint_code ?? 'unknown'}, ${item.repeat_count} repeats, status ${alertStatusLabel(item.status)}. Open defect history.`}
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
                  {item.machine_code ?? 'Machine'} · {item.checkpoint_code ?? '—'}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                  {item.repeat_count} repeat NG occurrence(s) within {item.window_hours}h window.
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 19 }}>
                  {where ? `${where} · ` : ''}{item.scope === 'AREA' ? 'Area pattern' : 'Machine pattern'}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, marginTop: 2 }}>
                  Raised {formatDateTime(item.created_at)}
                  {item.acknowledged_at ? ` · Acknowledged ${formatDateTime(item.acknowledged_at)}` : ''}
                </Text>
                {item.escalation_deadline && (item.status === 'OPEN' || item.status === 'ESCALATED') ? (
                  <View accessible accessibilityLabel={item.status === 'ESCALATED'
                      ? `Escalated, acknowledgement overdue since ${formatDateTime(item.escalation_deadline)}`
                      : overdue ? `Escalation overdue since ${formatDateTime(item.escalation_deadline)}`
                      : `Escalates if unacknowledged by ${formatDateTime(item.escalation_deadline)}`}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: S.sm, alignSelf: 'flex-start', backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 7 }}>
                    <Icon name="alertTriangle" size={15} color={C.amberDark} />
                    <Text style={{ color: C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>
                      {item.status === 'ESCALATED' ? 'Escalated — ack overdue since '
                        : overdue ? 'Escalation overdue since ' : 'Escalates if unacknowledged by '}
                      {formatDateTime(item.escalation_deadline)}
                    </Text>
                  </View>
                ) : null}
                {item.resolution_remarks ? (
                  <Text style={{ color: C.muted, fontSize: 13, marginTop: 4 }}>Resolution: {item.resolution_remarks}</Text>
                ) : null}
              </Pressable>

              {canAck && !ackOpen ? (
                <Pressable accessibilityRole="button" accessibilityLabel="Acknowledge alert"
                  onPress={() => { setAckFor(item.id); setRemarks(''); setAckError(''); }}
                  style={({ pressed }) => ({ marginTop: S.md, minHeight: 52, borderRadius: R.pill, backgroundColor: C.text, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8, opacity: pressed ? 0.85 : 1 })}>
                  <Icon name="check" size={17} color={C.bg} />
                  <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }}>Acknowledge</Text>
                </Pressable>
              ) : null}
              {canAck && ackOpen ? (
                <View style={{ marginTop: S.md, backgroundColor: C.bg, borderRadius: 20, padding: S.md }}>
                  <Field label="Remarks (optional)" value={remarks} onChangeText={setRemarks}
                    placeholder="What action is being taken?" multiline />
                  {ackError ? <ErrorBox message={ackError} /> : null}
                  {/* Wrap: Confirm + Cancel overflowed the card's right
                      edge at 390pt (Cancel clipped off-card). */}
                  <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'center', flexWrap: 'wrap' }}>
                    <Pressable accessibilityRole="button" accessibilityLabel="Confirm acknowledgement"
                      accessibilityState={{ disabled: acking }} disabled={acking} onPress={() => doAck(item)}
                      style={({ pressed }) => ({ minHeight: 48, borderRadius: R.pill, backgroundColor: C.text, borderWidth: 1, borderColor: C.border, paddingHorizontal: 18, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 7, flexShrink: 1, opacity: acking ? 0.6 : pressed ? 0.85 : 1 })}>
                      {acking ? <ActivityIndicator color={C.bg} /> : <>
                        <Icon name="check" size={16} color={C.bg} />
                        <Text style={{ color: C.bg, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, flexShrink: 1, textAlign: 'center' }}>Confirm acknowledgement</Text></>}
                    </Pressable>
                    <GhostButton size="small" title="Cancel" onPress={() => { setAckFor(null); setAckError(''); }} />
                  </View>
                </View>
              ) : null}
              {!canAck && (item.status === 'OPEN' || item.status === 'ESCALATED') ? (
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: S.md }}>
                  <IconTile name="lock" size={26} iconSize={14} radius={8} bg={C.surfaceMuted} color={C.muted} />
                  <Text style={{ color: C.muted, fontSize: 13, flex: 1 }}>
                    Acknowledgement is for Quality Engineer / Quality Manager.
                  </Text>
                </View>
              ) : null}
            </View>
          );
        }} />
    </Screen>
  );
}
