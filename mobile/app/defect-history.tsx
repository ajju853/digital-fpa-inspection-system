/** Defect history — past NG results, optionally filtered by machine and/or
 * checkpoint code (codes come from the API / navigation params only). */
import React, { useCallback, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';
import { Stack, useFocusEffect, useLocalSearchParams } from 'expo-router';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, Screen, Skeleton, StatusPill,
} from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { validCodeParam, validUuidParam } from '../src/lib/deeplink';
import {
  DefectHistoryRow, fetchDefectHistory, formatDateTime,
} from '../src/lib/intelligence';

export default function DefectHistory() {
  const params = useLocalSearchParams<{ machine_id?: string; machine_code?: string; checkpoint_code?: string }>();
  // SEC-FPA-030: deep-link filters are UUID / bounded-code only.
  const [machineId, setMachineId] = useState(validUuidParam(params.machine_id) ?? '');
  const [checkpoint, setCheckpoint] = useState(validCodeParam(params.checkpoint_code));
  const [appliedCheckpoint, setAppliedCheckpoint] = useState(validCodeParam(params.checkpoint_code));
  const [rows, setRows] = useState<DefectHistoryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (
    opts: { machineId?: string; checkpointCode?: string } = {}, refresh = false,
  ) => {
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      setRows(await fetchDefectHistory({
        machineId: opts.machineId ?? machineId,
        checkpointCode: opts.checkpointCode ?? appliedCheckpoint,
      }));
    } catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, [machineId, appliedCheckpoint]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const applyFilter = () => { setAppliedCheckpoint(checkpoint.trim()); load({ checkpointCode: checkpoint.trim() }); };
  const clearFilters = () => {
    setCheckpoint(''); setAppliedCheckpoint(''); setMachineId('');
    load({ machineId: '', checkpointCode: '' });
  };
  const hasFilter = !!machineId || !!appliedCheckpoint;

  return (
    <Screen>
      <Stack.Screen options={{ title: 'Defect history' }} />
      <FlatList data={rows} keyExtractor={(r, i) => `${r.inspection_id}-${r.checkpoint_code ?? ''}-${i}`}
        contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => load({}, true)} tintColor={C.primary} />}
        ListHeaderComponent={<>
          {/* Header already carries the title — no in-page duplicate. */}
          <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
            Past NG checkpoint results{params.machine_code && machineId ? ` for machine ${params.machine_code}` : ''}, newest first.
          </Text>
          <Field label="Checkpoint code" value={checkpoint} onChangeText={setCheckpoint}
            placeholder="e.g. checkpoint code from an alert" autoCapitalize="characters" autoCorrect={false}
            returnKeyType="search" onSubmitEditing={applyFilter} />
          <View style={{ flexDirection: 'row', gap: S.sm, marginBottom: S.md }}>
            <View style={{ flex: 1 }}><GhostButton size="small" title="Apply filter" icon="search" onPress={applyFilter} /></View>
            {hasFilter ? <View style={{ flex: 1 }}><GhostButton size="small" title="Clear filters" icon="x" onPress={clearFilters} /></View> : null}
          </View>
          {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        </>}
        ListEmptyComponent={loading
          ? <><Skeleton height={84} /><Skeleton height={84} /><Skeleton height={84} /></>
          : !error ? <EmptyState icon="history" title="No defect history"
              hint={hasFilter ? 'No NG results match this filter.' : 'No NG checkpoint results recorded yet.'}
              actionTitle={hasFilter ? 'Clear filters' : 'Retry'}
              onAction={hasFilter ? clearFilters : () => load()} /> : null}
        renderItem={({ item }) => (
          <Card style={{ marginBottom: S.sm, borderLeftWidth: 5, borderLeftColor: C.ng }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Text style={{ color: C.text, fontSize: 16, fontWeight: '800', flexShrink: 1, lineHeight: 21 }} numberOfLines={2}>
                Checkpoint {item.checkpoint_code ?? '—'}
              </Text>
              <StatusPill status={item.status} />
            </View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 19 }}>
              Inspection {item.inspection_number ?? '—'}
              {item.machine_code ? ` · ${item.machine_code}` : ''}
              {item.area_code ? ` · ${item.area_code}` : ''}
              {'\n'}Submitted {formatDateTime(item.submitted_at)}
            </Text>
            {item.remark ? (
              <Text style={{ color: C.text, fontSize: 14, marginTop: 6, lineHeight: 20 }}>“{item.remark}”</Text>
            ) : null}
          </Card>
        )} />
    </Screen>
  );
}
