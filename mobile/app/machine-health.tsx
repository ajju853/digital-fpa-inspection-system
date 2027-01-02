/** Machine health — quality-health ranking + per-machine detail.
 * INSUFFICIENT_DATA machines are never shown as healthy; proposed bands are
 * labelled as not official standards (disclaimer from the API).
 * Obsidian & Acid-Lime: period pills, dark cards with score bars/pills;
 * insufficient data stays honest — no bar, no green. */
import React, { useCallback, useRef, useState } from 'react';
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
  MachineHealth, PeriodType, categoryMeta,
  componentLabel, fetchMachineHealth, fetchMachineHealthDetail, formatPeriod,
  isInsufficientData, scoreLabel,
} from '../src/lib/intelligence';
import { makeTranslator, TranslationKey } from '../src/i18n';
const EN_T = makeTranslator('en');
const CATEGORY_KEYS = [
  'EXCELLENT', 'GOOD', 'NEEDS_ATTENTION', 'POOR', 'CRITICAL',
  'INSUFFICIENT_DATA',
];
const COMPONENT_KEYS = [
  'rejection_rate', 'repeat_defect_frequency',
  'ng_checkpoint_severity', 'unresolved_alerts',
];

const PERIODS: PeriodType[] = ['DAILY', 'WEEKLY', 'MONTHLY'];

function CategoryPill({ category }: { category: string }) {
  const t = useApp()?.t ?? EN_T;
  const m = categoryMeta(category);
  const code = (category || '').toUpperCase();
  const label = CATEGORY_KEYS.includes(code)
    ? t(`health.category.${code}` as TranslationKey)
    : m.label; // unknown category enum: verbatim
  return (
    <View accessible accessibilityLabel={t('health.categoryA11y', { label })}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
      <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
      <Text style={{ color: m.textColor, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>{label.toUpperCase()}</Text>
    </View>
  );
}

function Disclaimer({ text }: { text?: string }) {
  const t = useApp()?.t ?? EN_T;
  return (
    <View style={{ flexDirection: 'row', gap: S.sm, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.card, padding: S.md, marginBottom: S.md }}>
      <Icon name="alertTriangle" size={19} color={C.amberDark} />
      <Text style={{ color: C.amberDark, fontSize: 13, lineHeight: 19, flex: 1 }}>
        {text || t('health.disclaimerFallback')}
      </Text>
    </View>
  );
}

export default function MachineHealthScreen() {
  const { user, t } = useApp(); const qiView = canViewIntelligence(user);
  const [period, setPeriod] = useState<PeriodType>('WEEKLY');
  const [ranking, setRanking] = useState<MachineHealth[]>([]);
  const [disclaimer, setDisclaimer] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<MachineHealth | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');

  const loadSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const load = useCallback(async (p = period, refresh = false) => {
    if (!qiView) { setLoading(false); return; }
    const seq = ++loadSeqRef.current;
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const d = await fetchMachineHealth(p);
      if (seq !== loadSeqRef.current) return;
      setRanking(d.ranking ?? []);
      setDisclaimer(d.disclaimer ?? '');
    } catch (e: any) {
      if (seq === loadSeqRef.current) setError(safeErrorMessage(e));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false); setRefreshing(false);
      }
    }
  }, [period, qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickPeriod = (p: PeriodType) => {
    detailSeqRef.current += 1;
    setPeriod(p); setSelected(null); load(p);
  };

  const openDetail = async (row: MachineHealth) => {
    const seq = ++detailSeqRef.current;
    setSelected(row); setDetailError(''); setDetailLoading(true);
    try {
      const detail = await fetchMachineHealthDetail(row.machine_id, period);
      if (seq === detailSeqRef.current) setSelected(detail);
    } catch (e: any) {
      if (seq === detailSeqRef.current) setDetailError(safeErrorMessage(e));
    } finally {
      if (seq === detailSeqRef.current) setDetailLoading(false);
    }
  };

  if (!qiView) return <Screen><ScreenHeader title={t('health.title')} /><EmptyState icon="lock" title={t('intel.lockedTitle')} hint={t('intel.lockedHint')} /></Screen>;
  if (selected) {
    const m = categoryMeta(selected.category);
    const insufficient = isInsufficientData(selected);
    const components = Object.entries(selected.components ?? {});
    return (
      <Screen>
        <Stack.Screen options={{ headerShown: false }} />
        <ScreenHeader title={t('health.detailTitle')} />
        <ScrollView contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
          refreshControl={<RefreshControl refreshing={detailLoading} onRefresh={() => openDetail(selected)} tintColor={C.muted} />}>
          <View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title={t('health.backRanking')} icon="arrowLeft" onPress={() => setSelected(null)} /></View>
          <View style={{ height: S.md }} />
          {detailError ? <ErrorBox message={detailError} onRetry={() => openDetail(selected)} /> : null}
          <Card style={{ marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <IconTile name="machine" size={52} iconSize={26} radius={14} bg={m.bg} color={m.textColor} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: C.text, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3 }} numberOfLines={2}>
                  {selected.machine_code ?? t('health.machineFallback')}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18 }} numberOfLines={3}>
                  {[selected.machine_name, selected.area_code].filter(Boolean).join(' · ')}
                </Text>
              </View>
              <View style={{ alignItems: 'flex-end' }}>
                <Text style={{ color: insufficient ? C.muted : m.textColor, fontSize: 34, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5 }}>
                  {scoreLabel(selected.score)}
                </Text>
                <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{insufficient ? t('health.noScore') : t('health.healthScore')}</Text>
              </View>
            </View>
            <View style={{ marginTop: S.sm }}><CategoryPill category={selected.category} /></View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: S.sm, lineHeight: 19 }}>
              {t('health.periodLine', {
                period: t(`health.period.${period}` as TranslationKey),
                range: formatPeriod(selected.period_start, selected.period_end) })}
              {'\n'}{t('health.inspectionsInPeriod',
                { count: selected.inspection_count })}
              {selected.config_version
                ? t('health.modelConfig',
                    { version: selected.config_version }) : ''}
            </Text>
            {insufficient ? (
              <Text style={{ color: C.muted, fontSize: 14, lineHeight: 20, marginTop: S.sm }}>
                {t('health.insufficientBody')}
              </Text>
            ) : null}
          </Card>

          {components.length > 0 ? (
            <Card style={{ marginBottom: S.md }}>
              <SectionTitle style={{ marginBottom: S.sm }}>{t('health.scoreComponents')}</SectionTitle>
              {components.map(([key, comp]) => {
                const compLabel = COMPONENT_KEYS.includes(key)
                  ? t(`health.component.${key}` as TranslationKey)
                  : componentLabel(key);
                return (
                <View key={key} style={{ marginBottom: S.md }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flex: 1, paddingRight: S.sm, lineHeight: 20 }}>{compLabel}</Text>
                    <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', marginRight: S.sm }}>
                      {t('health.weight',
                        { pct: Math.round((comp.weight ?? 0) * 100) })}
                    </Text>
                    <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>{scoreLabel(comp.score)}</Text>
                  </View>
                  <View accessible accessibilityLabel={t('health.componentScoreA11y', { label: compLabel, score: scoreLabel(comp.score) })}
                    style={{ height: 8, borderRadius: 4, backgroundColor: C.surfaceMuted, overflow: 'hidden', marginTop: 6 }}>
                    <View style={{ height: 8, borderRadius: 4, width: `${Math.max(0, Math.min(100, comp.score ?? 0))}%`, backgroundColor: m.color }} />
                  </View>
                </View>
                );
              })}
              <Text style={{ color: C.muted, fontSize: 12 }}>{t('health.hundredNote')}</Text>
            </Card>
          ) : null}

          {(selected.explanation ?? []).length > 0 ? (
            <Card style={{ marginBottom: S.md }}>
              <SectionTitle style={{ marginBottom: S.sm }}>{t('health.whyScore')}</SectionTitle>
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
      <ScreenHeader title={t('health.title')} />
      <FlatList data={ranking} keyExtractor={(r) => r.machine_id}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load(period, true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            {t('health.rankingIntro')}
          </Text>
          <View style={{ flexDirection: 'row', gap: S.sm, marginBottom: S.md }}>
            {PERIODS.map((p) => {
              const sel = p === period;
              const pLabel = t(`health.period.${p}` as TranslationKey);
              return (
                <Pressable key={p} accessibilityRole="button" accessibilityState={{ selected: sel }}
                  accessibilityLabel={t('health.periodA11y', { label: pLabel })} onPress={() => pickPeriod(p)}
                  style={({ pressed }) => ({
                    flex: 1, alignItems: 'center', justifyContent: 'center', borderRadius: R.pill, borderWidth: 1,
                    minHeight: 48, paddingVertical: 11, paddingHorizontal: 4, backgroundColor: sel ? C.text : C.card,
                    borderColor: sel ? C.text : C.border, opacity: pressed ? 0.85 : 1,
                  })}>
                  <Text style={{ color: sel ? C.bg : C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }} numberOfLines={1}>{pLabel}</Text>
                </Pressable>
              );
            })}
          </View>
          <Disclaimer text={disclaimer} />
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={92} /><Skeleton height={92} /><Skeleton height={92} /></>
          : !error ? <EmptyState icon="machine" title={t('health.noData')}
              hint={t('health.noDataHint')} actionTitle={t('common.retry')} onAction={() => load()} /> : null}
        renderItem={({ item, index }) => {
          const m = categoryMeta(item.category);
          const insufficient = isInsufficientData(item);
          const catCode = (item.category || '').toUpperCase();
          const catLabel = CATEGORY_KEYS.includes(catCode)
            ? t(`health.category.${catCode}` as TranslationKey) : m.label;
          return (
            <Card accessibilityLabel={insufficient
              ? t('health.cardInsufficientA11y', {
                  code: item.machine_code ?? t('health.machineFallback'),
                  count: item.inspection_count })
              : t('health.cardScoreA11y', {
                  code: item.machine_code ?? t('health.machineFallback'),
                  score: scoreLabel(item.score), category: catLabel,
                  count: item.inspection_count })}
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
                      ? t('health.insufficientLine',
                          { count: item.inspection_count })
                      : `${t('health.inspectionsLine',
                          { count: item.inspection_count })}${item.explanation?.[0] ? ` · ${item.explanation[0]}` : ''}`}
                  </Text>
                  <View style={{ marginTop: 8, alignSelf: 'flex-start' }}>
                    {insufficient ? <CategoryPill category={item.category} /> : (
                      <View accessible accessibilityLabel={t('health.categoryScoreA11y', { label: catLabel, score: scoreLabel(item.score) })}
                        style={{ flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: m.bg, borderWidth: 1, borderColor: m.color + '59', borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 5 }}>
                        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: m.color }} />
                        <Text style={{ color: m.textColor, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>{catLabel} · {scoreLabel(item.score)}</Text>
                      </View>)}
                  </View>
                </View>
                <Icon name="chevronRight" size={20} color={C.muted} />
              </View>
              {/* Score bar only when a real score exists — insufficient
                  data never gets a bar (and never fakes green). */}
              {!insufficient && item.score != null ? (
                <View accessible accessibilityLabel={t('health.scoreA11y', { score: scoreLabel(item.score) })}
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
