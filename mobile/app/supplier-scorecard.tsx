/** Supplier scorecard + SCAR view (SQM Phase 3 stack route,
 * 5 tabs unchanged). Read-only on mobile: scorecard config,
 * SCAR issue/reply/close stay QE/QM web flows. Null metrics
 * render "No Data" — zero/below-min lots, never a fake score. */
import React, { useCallback, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';
import { canViewSqmReports } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Screen, ScreenHeader,
  SectionTitle, Skeleton,
} from '../src/components/ui';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  fetchScars, fetchScorecards, fmtMetric, tierLabel,
  type Scar, type Scorecard,
} from '../src/lib/sqm';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function SupplierScorecard() {
  const { user } = useApp();
  const insets = useSafeAreaInsets();
  const [cards, setCards] = useState<Scorecard[] | null>(null);
  const [scars, setScars] = useState<Scar[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [scorecards, scarRows] = await Promise.all([
        fetchScorecards(), fetchScars(),
      ]);
      setCards(scorecards);
      setScars(scarRows);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      if (cards === null) setCards([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  if (!canViewSqmReports(user)) {
    return (
      <Screen>
        <ScreenHeader title="Supplier scorecard"
          subtitle="Vendor performance" />
        <EmptyState icon="analytics" title="Not available"
          hint="Supplier reports are for QE / QM / Administrator. IQC inspectors see lot verdicts in Incoming IQC." />
      </Screen>
    );
  }

  return (
    <Screen>
      <ScreenHeader title="Supplier scorecard"
        subtitle="Decided IQC lots only · No Data = below minimum lots" />
      <ScrollView
        contentContainerStyle={{
          padding: S.md, paddingBottom: insets.bottom + S.lg,
        }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}
        {cards === null ? (
          <><Skeleton /><Skeleton /></>
        ) : cards.length === 0 ? (
          <EmptyState icon="analytics" title="No suppliers yet"
            hint="Scorecards appear once suppliers and decided IQC lots exist." />
        ) : (
          <>
            <SectionTitle>Scorecards</SectionTitle>
            {cards.map((c) => (
              <Card key={c.supplier_id}
                style={{
                  marginTop: S.sm, backgroundColor: C.card,
                  borderColor: C.border,
                }}>
                <Text style={{
                  color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(16, 21),
                }}>
                  {c.supplier_code} · {c.supplier_name}
                </Text>
                <Text style={{
                  color: c.tier === 'CRITICAL' ? C.ng : C.muted,
                  marginTop: 4, ...text(13, 18),
                }}>
                  {tierLabel(c.tier)} · Score {c.score_label}
                  {' · '}{c.decided_lots} decided lots
                  {c.config_is_demo ? ' · DEMO config' : ''}
                </Text>
                <Text style={{
                  color: C.muted, marginTop: 2, ...text(13, 18),
                }}>
                  Accept {fmtMetric(c.acceptance_rate)} · Reject{' '}
                  {fmtMetric(c.rejection_rate)} · PPM{' '}
                  {fmtMetric(c.defect_ppm, '')} · SCAR on-time{' '}
                  {fmtMetric(c.on_time_scar_pct)}
                </Text>
                <Text style={{
                  color: C.muted, marginTop: 2, ...text(13, 18),
                }}>
                  {c.open_scars} open SCAR
                  {c.overdue_scars > 0
                    ? ` (${c.overdue_scars} overdue)` : ''}
                </Text>
              </Card>
            ))}
            <SectionTitle>SCARs</SectionTitle>
            {scars.length === 0 ? (
              <EmptyState icon="clipboard" title="No SCARs yet"
                hint="SCARs issued from rejected IQC lots appear here with clean-lot effectiveness progress." />
            ) : scars.map((s) => (
              <Card key={s.id}
                style={{
                  marginTop: S.sm, backgroundColor: C.card,
                  borderColor: C.border,
                }}>
                <Text style={{
                  color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(15, 20),
                }}>
                  {s.ncr_number} · {s.status}
                  {s.reopened_count > 0
                    ? ` · re-opened ×${s.reopened_count}` : ''}
                </Text>
                <Text style={{
                  color: C.muted, marginTop: 4, ...text(13, 18),
                }}>
                  {s.supplier_code ?? '—'} · lot{' '}
                  {s.internal_lot_code ?? '—'} ·{' '}
                  {s.defect_category ?? '—'}
                </Text>
                <Text style={{
                  color: s.supplier_response_overdue ? C.ng : C.muted,
                  marginTop: 2, ...text(13, 18),
                }}>
                  {s.scar_discipline} · {s.severity} · effectiveness{' '}
                  {s.effectiveness_clean_lots_count}/
                  {s.effectiveness_clean_lots_required ?? 3} clean
                  lots · {s.effectiveness_status}
                  {s.supplier_response_overdue
                    ? ' · response overdue' : ''}
                </Text>
              </Card>
            ))}
            <View style={{ height: S.md }} />
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
