/** Defect history — past NG results, optionally filtered by machine and/or
 * checkpoint code (codes come from the API / navigation params only).
 * Obsidian & Acid-Lime: dark Pareto card (red bars, aggregated from the
 * real rows) + dark rows with NG pills. */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { Stack, useFocusEffect, useLocalSearchParams } from 'expo-router';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, Screen, ScreenHeader, Skeleton, StatusPill,
} from '../src/components/ui';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { useApp } from '../src/lib/store';
import { canViewIntelligence } from '../src/lib/roles';
import { validCodeParam, validUuidParam } from '../src/lib/deeplink';
import {
  DefectHistoryRow, fetchDefectHistory, formatDateTime,
} from '../src/lib/intelligence';

export default function DefectHistory() {
  const { user, t } = useApp(); const qiView = canViewIntelligence(user);
  const params = useLocalSearchParams<{ machine_id?: string; machine_code?: string; checkpoint_code?: string }>();
  // SEC-FPA-030: deep-link filters are UUID / bounded-code only.
  const [machineId, setMachineId] = useState(validUuidParam(params.machine_id) ?? '');
  const [checkpoint, setCheckpoint] = useState(validCodeParam(params.checkpoint_code));
  const [appliedCheckpoint, setAppliedCheckpoint] = useState(validCodeParam(params.checkpoint_code));
  const [rows, setRows] = useState<DefectHistoryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const loadSeqRef = useRef(0);
  const load = useCallback(async (
    opts: { machineId?: string; checkpointCode?: string } = {}, refresh = false,
  ) => {
    if (!qiView) { setLoading(false); return; }
    const seq = ++loadSeqRef.current;
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const next = await fetchDefectHistory({
        machineId: opts.machineId ?? machineId,
        checkpointCode: opts.checkpointCode ?? appliedCheckpoint,
      });
      if (seq === loadSeqRef.current) setRows(next);
    } catch (e: any) {
      if (seq === loadSeqRef.current) setError(safeErrorMessage(e));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false); setRefreshing(false);
      }
    }
  }, [machineId, appliedCheckpoint, qiView]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const paramsKey = `${params.machine_id ?? ''}|${params.checkpoint_code ?? ''}`;
  const appliedParamsRef = useRef(paramsKey);
  useEffect(() => {
    if (appliedParamsRef.current === paramsKey) return;
    appliedParamsRef.current = paramsKey;
    const nextMachine = validUuidParam(params.machine_id) ?? '';
    const nextCheckpoint = validCodeParam(params.checkpoint_code);
    setMachineId(nextMachine);
    setCheckpoint(nextCheckpoint);
    setAppliedCheckpoint(nextCheckpoint);
    load({ machineId: nextMachine, checkpointCode: nextCheckpoint });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paramsKey]);

  const applyFilter = () => { setAppliedCheckpoint(checkpoint.trim()); load({ checkpointCode: checkpoint.trim() }); };
  const clearFilters = () => {
    setCheckpoint(''); setAppliedCheckpoint(''); setMachineId('');
    load({ machineId: '', checkpointCode: '' });
  };
  const hasFilter = !!machineId || !!appliedCheckpoint;
  // Pareto aggregated from the actual rows on screen — never invented.
  const pareto = Object.entries(rows.reduce<Record<string, number>>((acc, r) => {
    const code = r.checkpoint_code ?? '—'; acc[code] = (acc[code] ?? 0) + 1; return acc;
  }, {})).sort((a, b) => b[1] - a[1]).slice(0, 5);
  const paretoMax = Math.max(1, ...pareto.map(([, n]) => n));

  if (!qiView) return <Screen><ScreenHeader title={t('defectHistory.title')} /><EmptyState icon="lock" title={t('defectHistory.qiTitle')} hint={t('defectHistory.qiHint')} /></Screen>;
  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title={t('defectHistory.title')} />
      <FlatList data={rows} keyExtractor={(r, i) => `${r.inspection_id}-${r.checkpoint_code ?? ''}-${i}`}
        initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7}
        updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load({}, true)} tintColor={C.muted} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            {t('defectHistory.subtitle', { machine: params.machine_code && machineId ? t('defectHistory.machineSuffix', { code: params.machine_code }) : '' })}
          </Text>
          <Field label={t('defectHistory.checkpointCode')} value={checkpoint} onChangeText={setCheckpoint}
            placeholder={t('defectHistory.checkpointCodePlaceholder')} autoCapitalize="characters" autoCorrect={false}
            returnKeyType="search" onSubmitEditing={applyFilter} />
          <View style={{ flexDirection: 'row', gap: S.sm, marginBottom: S.md }}>
            <View style={{ flex: 1 }}><GhostButton size="small" title={t('defectHistory.applyFilter')} icon="search" onPress={applyFilter} /></View>
            {hasFilter ? <View style={{ flex: 1 }}><GhostButton size="small" title={t('defectHistory.clearFilters')} icon="x" onPress={clearFilters} /></View> : null}
          </View>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
          {pareto.length ? (
            <Card style={{ marginBottom: S.md }}>
              <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1 }}>{t('defectHistory.topFailing')}</Text>
              {pareto.map(([code, n]) => (
                <View key={code} accessible accessibilityLabel={t('defectHistory.ngResultsA11y', { code, count: n })}
                  style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginTop: 10 }}>
                  <Text style={{ color: C.neutralIcon, fontFamily: FONT.heading, fontWeight: '700', fontSize: 12, flexBasis: 76, flexShrink: 1, minWidth: 44, fontVariant: ['tabular-nums'] }} numberOfLines={2}>{code}</Text>
                  <View style={{ flex: 1, height: 9, borderRadius: 5, backgroundColor: C.surfaceMuted, overflow: 'hidden' }}>
                    <View style={{ height: 9, borderRadius: 5, width: `${Math.max(6, (n / paretoMax) * 100)}%`, backgroundColor: C.ng }} />
                  </View>
                  <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 12, minWidth: 52, flexShrink: 0, textAlign: 'right', fontVariant: ['tabular-nums'] }}>{n} · {rows.length ? Math.round((n / rows.length) * 100) : 0}%</Text>
                </View>))}
            </Card>
          ) : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={84} /><Skeleton height={84} /><Skeleton height={84} /></>
          : !error ? <EmptyState icon="history" title={t('defectHistory.emptyTitle')}
              hint={hasFilter ? t('defectHistory.emptyHintFilter') : t('defectHistory.emptyHint')}
              actionTitle={hasFilter ? t('defectHistory.clearFilters') : t('common.retry')}
              onAction={hasFilter ? clearFilters : () => load()} /> : null}
        renderItem={({ item }) => (
          <Card style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', flexShrink: 1, lineHeight: 21 }} numberOfLines={2}>
                {item.checkpoint_code ?? '—'}{item.machine_code ? ` · ${item.machine_code}` : ''}
              </Text>
              <View style={{ flex: 1 }} />
              <View accessible accessibilityLabel={t('defectHistory.resultNgA11y')}
                style={{ backgroundColor: C.ngBg, borderWidth: 1, borderColor: C.ng, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                <Text style={{ color: C.ngDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', letterSpacing: 0.5 }}>NG</Text>
              </View>
              <StatusPill status={item.status} />
            </View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 19 }}>
              {t('defectHistory.inspectionLine', { number: item.inspection_number ?? '—', area: item.area_code ? t('defectHistory.areaSuffix', { area: item.area_code }) : '' })}
              {'\n'}{formatDateTime(item.submitted_at)}
            </Text>
            {item.remark ? (
              <Text style={{ color: C.text, fontSize: 14, marginTop: 6, lineHeight: 20 }}>“{item.remark}”</Text>
            ) : null}
          </Card>
        )} />
    </Screen>
  );
}
