/** Quality Intelligence hub — dashboard summary + entry to alerts / machine
 * health / shift handover / defect history. All figures from the API.
 * Obsidian & Acid-Lime: lime Live Plant Signals hero (real counts),
 * dark severity/trend card, dark menu rows. */
import React, { useCallback, useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { Stack, useFocusEffect, useRouter } from 'expo-router';
import { Card, EmptyState, ErrorBox, IconTile, Screen, ScreenHeader, Skeleton } from '../src/components/ui';
import { useApp } from '../src/lib/store';
import { canViewIntelligence } from '../src/lib/roles';
import { Icon, IconName } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatDateIST } from '../src/lib/dates';
import {
  IntelligenceDashboard, fetchIntelligenceDashboard, severityMeta,
} from '../src/lib/intelligence';

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const;

export default function IntelligenceHub() {
  const { user } = useApp(); const qiView = canViewIntelligence(user);
  const router = useRouter();
  const [data, setData] = useState<IntelligenceDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try { setData(await fetchIntelligenceDashboard(7)); }
    catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, [qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const nav: { route: string; icon: IconName; title: string; hint: string }[] = [
    { route: '/alerts', icon: 'alerts', title: 'Repeat-Defect Alerts', hint: 'Escalation & resolution' },
    { route: '/defect-history', icon: 'history', title: 'Defect History', hint: 'Checkpoint NG trends' },
    { route: '/machine-health', icon: 'machine', title: 'Machine Health', hint: 'Score & sufficiency' },
    { route: '/shift-handover', icon: 'handover', title: 'Shift Handover', hint: 'A / B / C acknowledge' },
    { route: '/production-change', icon: 'change4m', title: '4M Change Trigger', hint: 'Mould / Material / Operator / Shift' },
  ];

  const maxTrend = Math.max(1, ...(data?.historical_trends ?? []).map((t) => t.inspections_with_ng));

  if (!qiView) return <Screen><ScreenHeader title="Quality intelligence" /><EmptyState icon="lock" title="Quality Intelligence is QE / QM / Admin" hint="Repeat-defect alerts, machine health and shift handover are for Quality Engineer, Quality Manager and Administrator (view-only). Inspectors get the repeat-defect warning while starting an inspection." /></Screen>;
  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title="Quality intelligence" />
      <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(true)} tintColor={C.muted} />}>

        {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}

        {loading && !data ? (<><Skeleton height={140} /><Skeleton height={76} /><Skeleton height={76} /></>) : data ? (<>
          {/* Lime Live Plant Signals hero — real dashboard counts only. */}
          <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md }}>
            <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>LIVE SIGNALS · LAST {data.window_days} DAYS</Text>
            <Text style={{ color: C.onPrimary, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, marginTop: 4 }}>Live Plant Signals</Text>
            <View style={{ flexDirection: 'row', gap: S.md, marginTop: S.md }}>
              {[
                { label: 'Alerts', value: data.active_alerts },
                { label: 'Escalated', value: data.escalated_alerts },
                { label: 'NG checkpoints', value: data.most_frequent_ng_checkpoints.length },
              ].map((stat) => (
                <View key={stat.label} accessible accessibilityLabel={`${stat.label}: ${stat.value}`} style={{ flex: 1 }}>
                  <Text style={{ color: C.onPrimary, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', opacity: 0.75 }}>{stat.label}</Text>
                  <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>{stat.value}</Text>
                </View>))}
            </View>
          </View>
          <Card style={{ marginBottom: S.md }}>
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>
              ACTIVE ALERTS BY SEVERITY
            </Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginTop: S.sm }}>
              {SEVERITIES.map((sev) => {
                const m = severityMeta(sev);
                const n = data.alerts_by_severity?.[sev] ?? 0;
                return (
                  <View key={sev} accessible accessibilityLabel={`${m.label} severity: ${n} active alerts`}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexGrow: 1, flexBasis: '47%', backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                    <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
                    <Text style={{ color: m.textColor, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{m.label} · {n}</Text>
                  </View>
                );
              })}
            </View>

            {data.most_frequent_ng_checkpoints.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>
                  MOST FREQUENT NG CHECKPOINTS
                </Text>
                {data.most_frequent_ng_checkpoints.slice(0, 5).map((row) => (
                  <Pressable key={row.checkpoint_code} accessibilityRole="button"
                    accessibilityLabel={`Defect history for checkpoint ${row.checkpoint_code}, ${row.ng_count} NG inspections`}
                    onPress={() => router.push({ pathname: '/defect-history', params: { checkpoint_code: row.checkpoint_code } })}
                    style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 48, paddingVertical: 8, opacity: pressed ? 0.7 : 1 })}>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flex: 1, paddingRight: S.sm }} numberOfLines={2}>{row.checkpoint_code}</Text>
                    <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700' }}>{row.ng_count} NG</Text>
                    <Icon name="chevronRight" size={18} color={C.faint} />
                  </Pressable>
                ))}
              </View>
            ) : (
              <Text style={{ color: C.muted, marginTop: S.md }}>No NG checkpoints recorded in this window.</Text>
            )}

            {data.historical_trends.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 8 }}>
                  INSPECTIONS WITH NG — DAILY TREND
                </Text>
                <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 6, height: 72 }}>
                  {data.historical_trends.map((t) => (
                    <View key={t.date} accessible accessibilityLabel={`${t.date}: ${t.inspections_with_ng} inspections with NG, ${t.alerts_raised} alerts raised`}
                      style={{ flex: 1, alignItems: 'center', gap: 4 }}>
                      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }} numberOfLines={1}>{t.inspections_with_ng}</Text>
                      <View style={{ width: '100%', height: Math.max(4, (t.inspections_with_ng / maxTrend) * 40), borderRadius: 4, backgroundColor: t.inspections_with_ng > 0 ? C.ng : C.card2 }} />
                      <Text style={{ color: C.muted, fontSize: 10, textAlign: 'center' }} numberOfLines={1}>{formatDateIST(t.date).slice(0, 5)}</Text>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}
          </Card>
        </>) : null}

        {nav.map((item) => (
          <Card key={item.route} accessibilityLabel={`Open ${item.title}`}
            onPress={() => router.push(item.route as any)}
            style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name={item.icon} size={44} iconSize={22} radius={12} bg={C.surfaceMuted} color={C.neutralIcon} />
            <View style={{ flex: 1 }}>
              <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21 }} numberOfLines={2}>{item.title}</Text>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>{item.hint}</Text>
            </View>
            <View style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: C.surfaceMuted, alignItems: 'center', justifyContent: 'center' }}>
              <Icon name="arrowRight" size={16} color={C.text} />
            </View>
          </Card>
        ))}
      </ScrollView>
    </Screen>
  );
}
