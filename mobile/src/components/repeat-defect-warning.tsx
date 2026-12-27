/**
 * Repeat-defect warning panel shown at inspection start (part selection).
 *
 * Warning only: it never blocks starting the inspection and never
 * pre-marks a checkpoint NG — the inspector still judges every checkpoint
 * fresh. Empty history renders a calm "no previous NG" state; a load
 * failure renders a retry, never a fake all-clear.
 */
import React, { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { Card, ErrorBox, GhostButton, Skeleton } from './ui';
import { Icon } from './icons';
import { C, R, S } from '../theme';
import { safeErrorMessage } from '../lib/validate';
import { formatDateTime } from '../lib/intelligence';
import {
  RepeatDefectWarning, fetchRepeatDefectWarning, repeatBadge,
  resolutionLabel, summarizeWarning,
} from '../lib/fpaTriggers';

export function RepeatDefectWarningPanel({
  machineId, machineCode, partId, partRevisionId,
}: {
  machineId: string;
  machineCode?: string | null;
  partId?: string | null;
  partRevisionId?: string | null;
}) {
  const router = useRouter();
  const [data, setData] = useState<RepeatDefectWarning | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      setData(await fetchRepeatDefectWarning(machineId, { partId, partRevisionId }));
    } catch (e: any) {
      setData(null);
      setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, [machineId, partId, partRevisionId]);
  useEffect(() => { load(); }, [load]);

  if (loading && !data) {
    return (
      <View style={{ marginBottom: S.md }} accessibilityLabel="Loading previous defect history">
        <Skeleton height={92} />
      </View>
    );
  }
  if (error) {
    return (
      <View style={{ marginBottom: S.md }}>
        <ErrorBox message={`Previous-defect history could not be loaded. ${error}`}
          onRetry={load} />
      </View>
    );
  }
  const summary = summarizeWarning(data);
  if (!summary.hasWarning) {
    return (
      <View accessible accessibilityLabel="No previous NG in the warning window">
      <Card style={{ marginBottom: S.md, borderLeftWidth: 5, borderLeftColor: C.ok }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
          <Icon name="checkCircle" size={22} color={C.okDark} />
          <Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 15, flex: 1 }}>
            No previous NG in the warning window
          </Text>
        </View>
        <Text style={{ color: C.muted, marginTop: 4, lineHeight: 19, fontSize: 13 }}>
          Last {data?.lookback_inspections ?? 5} inspections
          {data ? ` within ${data.window_hours}h` : ''} checked
          {partId ? ' for this machine and part' : ' for this machine'}.
        </Text>
      </Card>
      </View>
    );
  }
  return (
    <View accessible accessibilityLabel={`Repeat defect warning. ${summary.headline}. `
        + 'Warning only — it does not block this inspection.'}>
    <Card style={{ marginBottom: S.md, borderLeftWidth: 5, borderLeftColor: C.amber,
                   backgroundColor: C.amberBg }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
        <Icon name="alertTriangle" size={24} color={C.amberDark} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: C.text, fontFamily: 'Inter_700Bold', fontWeight: '700', fontSize: 16 }}>
            Previous NG — check carefully
          </Text>
          <Text style={{ color: C.amberDark, fontFamily: 'Inter_700Bold', fontWeight: '700', marginTop: 1 }}>
            {summary.headline}
          </Text>
        </View>
      </View>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 19, fontSize: 13 }}>
        Warning only — this does not block the inspection and no checkpoint is
        pre-marked NG. Judge every checkpoint fresh.
      </Text>
      <View style={{ marginTop: S.sm, gap: S.sm }}>
        {summary.rows.map((row) => (
          <View key={row.checkpoint_id}
            style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
                     borderRadius: R.ctrl, padding: S.sm + 4 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 15 }}>
                Checkpoint {row.checkpoint_code ?? '—'}
              </Text>
              <View style={{ backgroundColor: C.ngBg, borderWidth: 1, borderColor: C.ng + '59',
                             borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
                <Text style={{ color: C.ngDark, fontSize: 11, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>
                  {repeatBadge(row)}
                </Text>
              </View>
              <Text style={{ color: C.muted, fontSize: 12, fontFamily: 'Inter_700Bold', fontWeight: '700' }}>
                {resolutionLabel(row.resolution_state)}
              </Text>
            </View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 3, lineHeight: 18 }}>
              Last NG {formatDateTime(row.last_ng_at)}
              {row.last_inspector_name ? ` · ${row.last_inspector_name}` : ''}
            </Text>
            {row.last_remark ? (
              <Text style={{ color: C.text, fontSize: 13, marginTop: 2, lineHeight: 18 }}>
                “{row.last_remark}”
              </Text>
            ) : null}
          </View>
        ))}
      </View>
      <View style={{ marginTop: S.md }}>
        <GhostButton title="View defect history" icon="history"
          onPress={() => router.push({
            pathname: '/defect-history',
            params: {
              machine_id: machineId,
              ...(machineCode ? { machine_code: machineCode } : {}),
              ...(summary.rows[0]?.checkpoint_code
                ? { checkpoint_code: summary.rows[0].checkpoint_code } : {}),
            },
          })} />
      </View>
      {data?.config_is_demo ? (
        <Text style={{ color: C.muted, fontSize: 11, marginTop: S.sm, lineHeight: 15 }}>
          Warning window/threshold are proposed values — Quality configures the
          official values.
        </Text>
      ) : null}
    </Card>
    </View>
  );
}
