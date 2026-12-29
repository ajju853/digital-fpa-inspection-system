/** Machine health — quality-health ranking + per-machine detail.
 * INSUFFICIENT_DATA machines are never shown as healthy; proposed bands are
 * labelled as not official standards (disclaimer from the API).
 * Obsidian & Acid-Lime: period pills, dark cards with score bars/pills;
 * insufficient data stays honest — no bar, no green. */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { Stack, useFocusEffect } from 'expo-router';
import {
  Card, EmptyState, ErrorBox, GhostButton, IconTile, Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { useApp } from '../src/lib/store';
import { canViewIntelligence } from '../src/lib/roles';
import {
  HEALTH_DISCLAIMER_FALLBACK, MachineHealth, PeriodType, categoryMeta,
  componentLabel, fetchMachineHealth, fetchMachineHealthDetail, formatPeriod,
  isInsufficientData, scoreLabel,
} from '../src/lib/intelligence';

const PERIODS: { key: PeriodType; label: string }[] = [
  { key: 'DAILY', label: 'Daily' },
  { key: 'WEEKLY', label: 'Weekly' },
  { key: 'MONTHLY', label: 'Monthly' },
];

function CategoryPill({ category }: { category: string }) {
  const m = categoryMeta(category);
  return (
    <View accessible accessibilityLabel={`Health category ${m.label}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
      <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
      <Text style={{ color: m.textColor, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>{m.label.toUpperCase()}</Text>
    </View>
  );
}

function Disclaimer({ text }: { text?: string }) {
  return (
    <View style={{ flexDirection: 'row', gap: S.sm, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.card, padding: S.md, marginBottom: S.md }}>
      <Icon name="alertTriangle" size={19} color={C.amberDark} />
      <Text style={{ color: C.amberDark, fontSize: 13, lineHeight: 19, flex: 1 }}>
        {text || HEALTH_DISCLAIMER_FALLBACK}
      </Text>
    </View>
  );
}

export default function MachineHealthScreen() {
  const { user } = useApp(); const qiView = canViewIntelligence(user);
  const [period, setPeriod] = useState<PeriodType>('WEEKLY');
  const [ranking, setRanking] = useState<MachineHealth[]>([]);
  const [disclaimer, setDisclaimer] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<MachineHealth | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');

  const load = useCallback(async (p = period, refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const d = await fetchMachineHealth(p);
      setRanking(d.ranking ?? []);
      setDisclaimer(d.disclaimer ?? '');
    } catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, [period, qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickPeriod = (p: PeriodType) => { setPeriod(p); setSelected(null); load(p); };

  const openDetail = async (row: MachineHealth) => {
    setSelected(row); setDetailError(''); setDetailLoading(true);
    try { setSelected(await fetchMachineHealthDetail(row.machine_id, period)); }
    catch (e: any) { setDetailError(safeErrorMessage(e)); }
    finally { setDetailLoading(false); }
  };

  if (!qiView) return <Screen><ScreenHeader title="Machine health" /><EmptyState icon="lock" title="Quality Intelligence is QE / QM / Admin" hint="Repeat-defect alerts, machine health and shift handover are for Quality Engineer, Quality Manager and Administrator (view-only). Inspectors get the repeat-defect warning while starting an inspection." /></Screen>;
  if (selected) {
    const m = categoryMeta(selected.category);
    const insufficient = isInsufficientData(selected);
    const components = Object.entries(selected.components ?? {});
    return (
      <Screen>
        <Stack.Screen options={{ headerShown: false }} />
        <ScreenHeader title="Machine health detail" />
        <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
          refreshControl={<RefreshControl refreshing={detailLoading} onRefresh={() => openDetail(selected)} tintColor={C.muted} />}>
          <View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title="Back to ranking" icon="arrowLeft" onPress={() => setSelected(null)} /></View>
          <View style={{ height: S.md }} />
          {detailError ? <ErrorBox message={detailError} onRetry={() => openDetail(selected)} /> : null}
          <Card style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <IconTile name="machine" size={52} iconSize={26} radius={14} bg={m.bg} color={m.textColor} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3 }} numberOfLines={2}>
                  {selected.machine_code ?? 'Machine'}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18 }} numberOfLines={3}>
                  {[selected.machine_name, selected.area_code].filter(Boolean).join(' · ')}
                </Text>
              </View>
              <View style={{ alignItems: 'flex-end' }}>
                <Text style={{ color: insufficient ? C.muted : m.textColor, fontSize: 34, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5 }}>
                  {scoreLabel(selected.score)}
                </Text>
                <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{insufficient ? 'NO SCORE' : 'HEALTH SCORE'}</Text>
              </View>
            </View>
            <View style={{ marginTop: S.sm }}><CategoryPill category={selected.category} /></View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: S.sm, lineHeight: 19 }}>
              {period.charAt(0) + period.slice(1).toLowerCase()} period · {formatPeriod(selected.period_start, selected.period_end)}
              {'\n'}{selected.inspection_count} inspection(s) in period
              {selected.config_version ? ` · model config v${selected.config_version}` : ''}
            </Text>
            {insufficient ? (
              <Text style={{ color: C.muted, fontSize: 14, lineHeight: 20, marginTop: S.sm }}>
                Not enough inspections in this period to calculate a reliable score.
                This machine is not classified as healthy — more inspection data is needed.
              </Text>
            ) : null}
          </Card>

          {components.length > 0 ? (
            <Card style={{ marginBottom: S.md }}>
              <SectionTitle style={{ marginBottom: S.sm }}>Score components</SectionTitle>
              {components.map(([key, comp]) => (
                <View key={key} style={{ marginBottom: S.md }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flex: 1, paddingRight: S.sm, lineHeight: 20 }}>{componentLabel(key)}</Text>
                    <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', marginRight: S.sm }}>
                      weight {Math.round((comp.weight ?? 0) * 100)}%
                    </Text>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>{scoreLabel(comp.score)}</Text>
                  </View>
                  <View accessible accessibilityLabel={`${componentLabel(key)} score ${scoreLabel(comp.score)} of 100`}
                    style={{ height: 8, borderRadius: 4, backgroundColor: C.surfaceMuted, overflow: 'hidden', marginTop: 6 }}>
                    <View style={{ height: 8, borderRadius: 4, width: `${Math.max(0, Math.min(100, comp.score ?? 0))}%`, backgroundColor: m.color }} />
                  </View>
                </View>
              ))}
              <Text style={{ color: C.muted, fontSize: 12 }}>100 = no concern in that component.</Text>
            </Card>
          ) : null}

          {(selected.explanation ?? []).length > 0 ? (
            <Card style={{ marginBottom: S.md }}>
              <SectionTitle style={{ marginBottom: S.sm }}>Why this score</SectionTitle>
              {selected.explanation.map((line, i) => (
                <View key={i} style={{ flexDirection: 'row', gap: S.sm, marginBottom: 6 }}>
                  <Icon name="check" size={17} color={C.okDark} />
                  <Text style={{ color: C.text, flex: 1, lineHeight: 20 }}>{line}</Text>
                </View>
              ))}
            </Card>
          ) : null}

          <Disclaimer text={selected.disclaimer || disclaimer} />
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title="Machine health" />
      <FlatList data={ranking} keyExtractor={(r) => r.machine_id}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(period, true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            Quality-health ranking from inspection records. Tap a machine for its score breakdown.
          </Text>
          <View style={{ flexDirection: 'row', gap: S.sm, marginBottom: S.md }}>
            {PERIODS.map((p) => {
              const sel = p.key === period;
              return (
                <Pressable key={p.key} accessibilityRole="button" accessibilityState={{ selected: sel }}
                  accessibilityLabel={`${p.label} period`} onPress={() => pickPeriod(p.key)}
                  style={({ pressed }) => ({
                    flex: 1, alignItems: 'center', justifyContent: 'center', borderRadius: R.pill, borderWidth: 1,
                    minHeight: 48, paddingVertical: 11, paddingHorizontal: 4, backgroundColor: sel ? C.text : C.card,
                    borderColor: sel ? C.text : C.border, opacity: pressed ? 0.85 : 1,
                  })}>
                  <Text style={{ color: sel ? C.bg : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }} numberOfLines={1}>{p.label}</Text>
                </Pressable>
              );
            })}
          </View>
          <Disclaimer text={disclaimer} />
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={92} /><Skeleton height={92} /><Skeleton height={92} /></>
          : !error ? <EmptyState icon="machine" title="No machine health data"
              hint="No machines were scored for this period yet." actionTitle="Retry" onAction={() => load()} /> : null}
        renderItem={({ item, index }) => {
          const m = categoryMeta(item.category);
          const insufficient = isInsufficientData(item);
          return (
            <Card accessibilityLabel={`${item.machine_code ?? 'Machine'}, ${insufficient ? 'insufficient data' : `score ${scoreLabel(item.score)}, ${m.label}`}, ${item.inspection_count} inspections. Open detail.`}
              onPress={() => openDetail(item)}
              style={{ marginBottom: S.sm }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
                <Text style={{ color: C.muted, fontSize: 15, fontFamily: FONT.heading, fontWeight: '700', width: 26, textAlign: 'center' }} numberOfLines={1}>{index + 1}</Text>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.text, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 24 }} numberOfLines={2}>
                    {item.machine_code ?? '—'}{item.area_code ? ` · ${item.area_code}` : ''}
                  </Text>
                  <Text style={{ color: C.muted, fontSize: 13, marginTop: 2, lineHeight: 18 }} numberOfLines={2}>
                    {insufficient
                      ? `${item.inspection_count} inspection(s) in period — insufficient data, not classified as healthy.`
                      : `${item.inspection_count} inspection(s)${item.explanation?.[0] ? ` · ${item.explanation[0]}` : ''}`}
                  </Text>
                  <View style={{ marginTop: 8, alignSelf: 'flex-start' }}>
                    {insufficient ? <CategoryPill category={item.category} /> : (
                      <View accessible accessibilityLabel={`${m.label}, score ${scoreLabel(item.score)}`}
                        style={{ flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
                        <Text style={{ color: m.textColor, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{m.label} · {scoreLabel(item.score)}</Text>
                      </View>)}
                  </View>
                </View>
                <Icon name="chevronRight" size={20} color={C.muted} />
              </View>
              {/* Score bar only when a real score exists — insufficient
                  data never gets a bar (and never fakes green). */}
              {!insufficient && item.score != null ? (
                <View accessible accessibilityLabel={`Health score ${scoreLabel(item.score)} of 100`}
                  style={{ height: 8, borderRadius: 4, backgroundColor: C.surfaceMuted, overflow: 'hidden', marginTop: S.md }}>
                  <View style={{ height: 8, borderRadius: 4, width: `${Math.max(0, Math.min(100, item.score))}%`, backgroundColor: m.color }} />
                </View>
              ) : null}
            </Card>
          );
        }} />
    </Screen>
  );
}
