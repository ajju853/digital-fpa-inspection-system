/** Quality Intelligence hub — dashboard summary + entry to alerts / machine
 * health / shift handover / defect history. All figures from the API. */
import React, { useCallback, useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { Stack, useFocusEffect, useRouter } from 'expo-router';
import { Card, ErrorBox, IconTile, Screen, SectionTitle, Skeleton } from '../src/components/ui';
import { Icon, IconName } from '../src/components/icons';
import { C, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatDateIST } from '../src/lib/dates';
import {
  IntelligenceDashboard, fetchIntelligenceDashboard, severityMeta,
} from '../src/lib/intelligence';

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const;

export default function IntelligenceHub() {
  const router = useRouter();
  const [data, setData] = useState<IntelligenceDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (refresh = false) => {
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try { setData(await fetchIntelligenceDashboard(7)); }
    catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const nav: { route: string; icon: IconName; title: string; hint: string; bg: string; color: string }[] = [
    { route: '/alerts', icon: 'bell', title: 'Repeat-defect alerts', hint: 'Open, acknowledged & escalated alerts', bg: C.ngBg, color: C.ngDark },
    { route: '/machine-health', icon: 'factory', title: 'Machine health', hint: 'Quality-health ranking by machine', bg: '#E6F7F3', color: C.teal },
    { route: '/shift-handover', icon: 'send', title: 'Shift handover', hint: 'Shift summaries & pending issues', bg: '#E7F0FE', color: C.primary },
    { route: '/defect-history', icon: 'history', title: 'Defect history', hint: 'Past NG results by checkpoint', bg: C.amberBg, color: C.amberDark },
    { route: '/production-change', icon: 'clipboard', title: 'Production change & FPA', hint: 'Record changes · pending FPA requirements', bg: '#E7F0FE', color: C.primary },
  ];

  const maxTrend = Math.max(1, ...(data?.historical_trends ?? []).map((t) => t.inspections_with_ng));

  return (
    <Screen>
      <Stack.Screen options={{ title: 'Quality intelligence' }} />
      <ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(true)} tintColor={C.primary} />}>
        {/* Header already carries the title — no in-page duplicate. */}
        <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
          Repeat defects, machine health and shift handovers — calculated by the server from inspection records.
        </Text>

        {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}

        {loading && !data ? (<><Skeleton height={110} /><Skeleton height={76} /><Skeleton height={76} /></>) : data ? (
          <Card style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 0.8 }}>ACTIVE ALERTS</Text>
                <Text style={{ color: data.active_alerts > 0 ? C.ngDark : C.okDark, fontSize: 34, fontWeight: '700', letterSpacing: -0.5 }}>
                  {data.active_alerts}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13 }}>
                  {data.escalated_alerts} escalated · last {data.window_days} days
                </Text>
              </View>
              <IconTile name="alert" size={56} iconSize={28} radius={18}
                bg={data.active_alerts > 0 ? C.ngBg : C.okBg} color={data.active_alerts > 0 ? C.ngDark : C.okDark} />
            </View>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginTop: S.md }}>
              {SEVERITIES.map((sev) => {
                const m = severityMeta(sev);
                const n = data.alerts_by_severity?.[sev] ?? 0;
                return (
                  <View key={sev} accessible accessibilityLabel={`${m.label} severity: ${n} active alerts`}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                    <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
                    <Text style={{ color: m.textColor, fontSize: 12, fontWeight: '800' }}>{m.label} · {n}</Text>
                  </View>
                );
              })}
            </View>

            {data.most_frequent_ng_checkpoints.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 0.8, marginBottom: 6 }}>
                  MOST FREQUENT NG CHECKPOINTS
                </Text>
                {data.most_frequent_ng_checkpoints.slice(0, 5).map((row) => (
                  <Pressable key={row.checkpoint_code} accessibilityRole="button"
                    accessibilityLabel={`Defect history for checkpoint ${row.checkpoint_code}, ${row.ng_count} NG inspections`}
                    onPress={() => router.push({ pathname: '/defect-history', params: { checkpoint_code: row.checkpoint_code } })}
                    style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 48, paddingVertical: 8, opacity: pressed ? 0.7 : 1 })}>
                    <Text style={{ color: C.text, fontWeight: '700', flex: 1, paddingRight: S.sm }} numberOfLines={2}>{row.checkpoint_code}</Text>
                    <Text style={{ color: C.ngDark, fontWeight: '800' }}>{row.ng_count} NG</Text>
                    <Icon name="chevronRight" size={18} color={C.faint} />
                  </Pressable>
                ))}
              </View>
            ) : (
              <Text style={{ color: C.muted, marginTop: S.md }}>No NG checkpoints recorded in this window.</Text>
            )}

            {data.historical_trends.length > 0 ? (
              <View style={{ marginTop: S.md }}>
                <Text style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 0.8, marginBottom: 8 }}>
                  INSPECTIONS WITH NG — DAILY TREND
                </Text>
                <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 6, height: 72 }}>
                  {data.historical_trends.map((t) => (
                    <View key={t.date} accessible accessibilityLabel={`${t.date}: ${t.inspections_with_ng} inspections with NG, ${t.alerts_raised} alerts raised`}
                      style={{ flex: 1, alignItems: 'center', gap: 4 }}>
                      <Text style={{ color: C.muted, fontSize: 11, fontWeight: '700' }} numberOfLines={1}>{t.inspections_with_ng}</Text>
                      <View style={{ width: '100%', height: Math.max(4, (t.inspections_with_ng / maxTrend) * 40), borderRadius: 4, backgroundColor: t.inspections_with_ng > 0 ? C.ng : C.card2 }} />
                      <Text style={{ color: C.muted, fontSize: 10, textAlign: 'center' }} numberOfLines={1}>{formatDateIST(t.date).slice(0, 5)}</Text>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}
          </Card>
        ) : null}

        <SectionTitle style={{ marginBottom: S.sm }}>Explore</SectionTitle>
        {nav.map((item) => (
          <Card key={item.route} accessibilityLabel={`Open ${item.title}`}
            onPress={() => router.push(item.route as any)}
            style={{ marginBottom: S.sm, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            <IconTile name={item.icon} size={52} iconSize={26} radius={16} bg={item.bg} color={item.color} />
            <View style={{ flex: 1 }}>
              <Text style={{ color: C.text, fontSize: 16, fontWeight: '800', letterSpacing: -0.2, lineHeight: 21 }} numberOfLines={2}>{item.title}</Text>
              <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }}>{item.hint}</Text>
            </View>
            <Icon name="chevronRight" size={21} color={C.faint} />
          </Card>
        ))}
      </ScrollView>
    </Screen>
  );
}
