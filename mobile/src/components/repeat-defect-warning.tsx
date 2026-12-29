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
import { C, FONT, R, S } from '../theme';
import { safeErrorMessage } from '../lib/validate';
import { formatDateTime } from '../lib/intelligence';
import {
  RepeatDefectWarning, fetchRepeatDefectWarning, summarizeWarning,
} from '../lib/fpaTriggers';
import { useApp } from '../lib/store';
import { makeTranslator, TranslationKey } from '../i18n';
const EN_T = makeTranslator('en');
const RESOLUTION_KEYS: Record<string, TranslationKey> = {
  UNRESOLVED: 'warn.resolution.UNRESOLVED',
  UNDER_REVIEW: 'warn.resolution.UNDER_REVIEW',
  RESOLVED: 'warn.resolution.RESOLVED',
  RECORDED: 'warn.resolution.RECORDED',
};

export function RepeatDefectWarningPanel({
  machineId, machineCode, partId, partRevisionId,
}: {
  machineId: string;
  machineCode?: string | null;
  partId?: string | null;
  partRevisionId?: string | null;
}) {
  const t = useApp()?.t ?? EN_T;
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
      <View style={{ marginBottom: S.md }} accessibilityLabel={t('warn.loadingHistory')}>
        <Skeleton height={44} />
      </View>
    );
  }
  if (error) {
    return (
      <View style={{ marginBottom: S.md }}>
        <ErrorBox message={t('warn.loadFailed', { error })}
          onRetry={load} />
      </View>
    );
  }
  const summary = summarizeWarning(data);
  if (!summary.hasWarning) {
    // Clear state: one slim green strip, not a tall card — the part
    // list below is the job. Full warning card only when NGs exist.
    const checked = data?.lookback_inspections ?? 5;
    return (
      <View accessible accessibilityLabel={t('warn.noRecentNgA11y')}
        style={{ marginBottom: S.md, backgroundColor: C.okBg, borderWidth: 1, borderColor: C.ok,
                 borderRadius: 14, paddingHorizontal: 12, paddingVertical: 9,
                 flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <Icon name="checkCircle" size={18} color={C.okDark} />
        <Text style={{ color: C.okDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, flex: 1, minWidth: 0 }} numberOfLines={2}>
          {data ? t('warn.noRecentNg', { checked, hours: data.window_hours }) : t('warn.noRecentNgWindow')}
        </Text>
      </View>
    );
  }
  const headline = t('warn.headline', { count: summary.checkpointCount })
    + (summary.repeatCount
      ? t('warn.headlineRepeat', { count: summary.repeatCount }) : '');
  return (
    <View accessible accessibilityLabel={t('warn.a11y', { headline })}>
    <Card style={{ marginBottom: S.md, borderLeftWidth: 5, borderLeftColor: C.amber,
                   backgroundColor: C.amberBg }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
        <Icon name="alertTriangle" size={24} color={C.amberDark} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16 }}>
            {t('warn.title')}
          </Text>
          <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: 1 }}>
            {headline}
          </Text>
        </View>
      </View>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 19, fontSize: 13 }}>
        {t('warn.warningOnly')}
      </Text>
      <View style={{ marginTop: S.sm, gap: S.sm }}>
        {summary.rows.map((row) => (
          <View key={row.checkpoint_id}
            style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
                     borderRadius: R.ctrl, padding: S.sm + 4 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15 }}>
                {t('warn.checkpoint', { code: row.checkpoint_code ?? '—' })}
              </Text>
              <View style={{ backgroundColor: C.ngBg, borderWidth: 1, borderColor: C.ng + '59',
                             borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3 }}>
                <Text style={{ color: C.ngDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600' }}>
                  {row.consecutive_ng >= 2
                    ? t('warn.badgeRow', { count: row.ng_count, consec: row.consecutive_ng })
                    : row.is_repeat
                      ? t('warn.badgeRepeat', { count: row.ng_count })
                      : t('warn.badge', { count: row.ng_count })}
                </Text>
              </View>
              <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>
                {t(RESOLUTION_KEYS[(row.resolution_state || '').toUpperCase()] ?? 'warn.resolution.RECORDED')}
              </Text>
            </View>
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 3, lineHeight: 18 }}>
              {t('warn.lastNg', { when: formatDateTime(row.last_ng_at) })}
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
        <GhostButton title={t('warn.viewHistory')} icon="history"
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
          {t('warn.demoNote')}
        </Text>
      ) : null}
    </Card>
    </View>
  );
}
