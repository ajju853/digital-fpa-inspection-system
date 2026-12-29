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
import type { TranslationKey } from '../src/i18n';

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const;

export default function IntelligenceHub() {
  const { user, t } = useApp(); const qiView = canViewIntelligence(user);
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
    { route: '/alerts', icon: 'alerts', title: t('intel.navAlerts'), hint: t('intel.navAlertsHint') },
    { route: '/defect-history', icon: 'history', title: t('intel.navDefectHistory'), hint: t('intel.navDefectHistoryHint') },
    { route: '/machine-health', icon: 'machine', title: t('intel.navMachineHealth'), hint: t('intel.navMachineHealthHint') },
    { route: '/shift-handover', icon: 'handover', title: t('intel.navShiftHandover'), hint: t('intel.navShiftHandoverHint') },
    { route: '/production-change', icon: 'change4m', title: t('intel.navChange'), hint: t('intel.navChangeHint') },
  ];

  const maxTrend = Math.max(1, ...(data?.historical_trends ?? []).map((t) => t.inspections_with_ng));

  if (!qiView) return <Screen><ScreenHeader title={t('intel.title')} /><EmptyState icon="lock" title={t('intel.lockedTitle')} hint={t('intel.lockedHint')} /></Screen>;
  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title={t('intel.title')} />
      <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(true)} tintColor={C.muted} />}>

        {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}

        {loading && !data ? (<><Skeleton height={140} /><Skeleton height={76} /><Skeleton height={76} /></>) : data ? (<>
          {/* Lime Live Plant Signals hero — real dashboard counts only. */}
          <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.md }}>
            <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>{t('intel.liveEyebrow', { days: data.window_days })}</Text>
            <Text style={{ color: C.onPrimary, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, marginTop: 4 }}>{t('intel.liveSignals')}</Text>
            <View style={{ flexDirection: 'row', gap: S.md, marginTop: S.md }}>
              {[
                { label: t('intel.statAlerts'), value: data.active_alerts },
                { label: t('intel.statEscalated'), value: data.escalated_alerts },
                { label: t('intel.statNgCheckpoints'), value: data.most_frequent_ng_checkpoints.length },
              ].map((stat) => (
                <View key={stat.label} accessible accessibilityLabel={`${stat.label}: ${stat.value}`} style={{ flex: 1 }}>
                  <Text style={{ color: C.onPrimary, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', opacity: 0.75 }}>{stat.label}</Text>
                  <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>{stat.value}</Text>
                </View>))}
            </View>
          </View>
          <Card style={{ marginBottom: S.md }}>
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>
              {t('intel.severityTitle')}
            </Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginTop: S.sm }}>
              {SEVERITIES.map((sev) => {
                const m = severityMeta(sev);
                const sevLabel = t(`intel.severity.${sev}` as TranslationKey);
                const n = data.alerts_by_severity?.[sev] ?? 0;
                return (
                  <View key={sev} accessible accessibilityLabel={t('intel.severityA11y', { label: sevLabel, count: n })}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexGrow: 1, flexBasis: '47%', backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                    <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
                    <Text style={{ color: m.textColor, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{sevLabel} · {n}</Text>
                  </View>
                );
              })}
            </View>

            {data.most_frequent_ng_checkpoints.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 6 }}>
                  {t('intel.frequentTitle')}
                </Text>
                {data.most_frequent_ng_checkpoints.slice(0, 5).map((row) => (
                  <Pressable key={row.checkpoint_code} accessibilityRole="button"
                    accessibilityLabel={t('intel.defectHistoryA11y', { code: row.checkpoint_code, count: row.ng_count })}
                    onPress={() => router.push({ pathname: '/defect-history', params: { checkpoint_code: row.checkpoint_code } })}
                    style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 48, paddingVertical: 8, opacity: pressed ? 0.7 : 1 })}>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flex: 1, paddingRight: S.sm }} numberOfLines={2}>{row.checkpoint_code}</Text>
                    <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700' }}>{row.ng_count} NG</Text>
                    <Icon name="chevronRight" size={18} color={C.faint} />
                  </Pressable>
                ))}
              </View>
            ) : (
              <Text style={{ color: C.muted, marginTop: S.md }}>{t('intel.noNgWindow')}</Text>
            )}

            {data.historical_trends.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8, marginBottom: 8 }}>
                  {t('intel.trendTitle')}
                </Text>
                <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 6, height: 72 }}>
                  {data.historical_trends.map((day) => (
                    <View key={day.date} accessible accessibilityLabel={t('intel.trendA11y', { date: day.date, ng: day.inspections_with_ng, alerts: day.alerts_raised })}
                      style={{ flex: 1, alignItems: 'center', gap: 4 }}>
                      <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }} numberOfLines={1}>{day.inspections_with_ng}</Text>
                      <View style={{ width: '100%', height: Math.max(4, (day.inspections_with_ng / maxTrend) * 40), borderRadius: 4, backgroundColor: day.inspections_with_ng > 0 ? C.ng : C.card2 }} />
                      <Text style={{ color: C.muted, fontSize: 10, textAlign: 'center' }} numberOfLines={1}>{formatDateIST(day.date).slice(0, 5)}</Text>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}
          </Card>
        </>) : null}

        {nav.map((item) => (
          <Card key={item.route} accessibilityLabel={t('intel.openA11y', { title: item.title })}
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
