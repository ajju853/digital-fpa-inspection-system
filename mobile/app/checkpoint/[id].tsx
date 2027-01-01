/** Screen 15 — Checkpoint detail: Grade A/B/C refs, big OK/NG, remarks, photo, Prev/Next */
import React, { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { fetchAllPages } from '../../src/lib/pagination';
import { useApp } from '../../src/lib/store';
import { Grade } from '../../src/lib/types';
import { OkNg } from '../../src/components/okng';
import { GRADE_COLORS_ON_DARK } from '../../src/lib/grades';
import { Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton, ProgressBar, Screen, Skeleton, StickyFooter } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { checkpointInstruction, checkpointLabel } from '../../src/i18n';
import { LanguageSelector } from '../../src/components/LanguageSelector';
import { VoiceRemarkPanel } from '../../src/components/VoiceRemarkPanel';
import { Scanner } from '../../src/components/scanner';
import {
  Gauge, checkpointNeedsGauge, gaugeBlockMessage, gaugeRangeLabel,
  gaugeStatusLabel, gaugeTypeApproved, gaugesForCheckpoint, isGaugeUsable,
} from '../../src/lib/gauges';
import { safeErrorMessage } from '../../src/lib/validate';
import { keyboardBehavior } from '../../src/lib/layout';
import { numericTextOf, parseNumericText } from '../../src/lib/numericInput';
import { validUuidParam } from '../../src/lib/deeplink';
import { C, FONT, R, S } from '../../src/theme';

const GRADE_COLORS = GRADE_COLORS_ON_DARK; // AA on charcoal; C red family
export default function CheckpointDetail() {
  const params = useLocalSearchParams<{ id: string; voice?: string }>();
  // SEC-FPA-030: checkpoint id must be a UUID; voice is a strict flag.
  const id = validUuidParam(params.id) ?? '';
  const voice = params.voice === '1' ? '1' : undefined;
  const { draft, setDraft, lang, t, checkpointTranslations } = useApp(); const router = useRouter();
  const [grades, setGrades] = useState<Grade[]>([]);
  const [gradesLoading, setGradesLoading] = useState(true);
  const [gradesError, setGradesError] = useState('');
  const loadGrades = () => {
    setGradesLoading(true); setGradesError('');
    api<any>('/surface-grades')
      .then((d) => setGrades(d.data ?? d ?? []))
      .catch((e) => setGradesError(safeErrorMessage(e, t('flow.grades.loadFailed'))))
      .finally(() => setGradesLoading(false));
  };
  const [gauges, setGauges] = useState<Gauge[]>([]);
  const [gaugeError, setGaugeError] = useState('');
  const [showScanner, setShowScanner] = useState(false);
  // Raw measurement text: deriving the field value from the parsed
  // number eats the decimal point while typing ("12." -> 12 -> 123).
  const [numericText, setNumericText] = useState(
    () => numericTextOf(draft?.results[id]?.numeric_value));
  useEffect(() => {
    setNumericText(numericTextOf(draft?.results[id]?.numeric_value));
    // Reset only when navigating to another checkpoint, never on
    // every keystroke-driven draft update.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(loadGrades, []);
  const gaugeCp = draft?.checkpoints.find((c) => c.checkpoint_id === id);
  const showGauge = !!gaugeCp && (checkpointNeedsGauge(gaugeCp)
    || gaugeCp.snapshot?.result_type === 'NUMERIC');
  useEffect(() => {
    if (!showGauge) return;
    // Page-walked: gauges past row 200 must stay selectable.
    fetchAllPages<Gauge>((page, pageSize) =>
      api<{ data: Gauge[]; total?: number }>(
        `/gauges?page=${page}&page_size=${pageSize}`))
      .then((rows) => { setGauges(rows); setGaugeError(''); })
      .catch((e) => setGaugeError(safeErrorMessage(e, t('flow.gauge.loadFailed'))));
  }, [showGauge, id]);
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const idx = draft.checkpoints.findIndex((c) => c.checkpoint_id === id);
  const cp = draft.checkpoints[idx];
  if (!cp) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="template" title={t('checkpoint.notFound')} actionTitle={t('checkpoint.backToChecklist')} onAction={() => router.replace('/checklist')} /></Screen>;
  const result = draft.results[cp.checkpoint_id] ?? { checkpoint_id: cp.checkpoint_id, result_value: null };
  const patch = (p: Partial<typeof result>) => setDraft({ ...draft, results: { ...draft.results, [cp.checkpoint_id]: { ...result, ...p } }, updatedAt: Date.now() });
  const needsGauge = checkpointNeedsGauge(cp);
  const selectGauge = (g: Gauge) => {
    const blocked = gaugeBlockMessage(g, t);
    if (blocked) return showAlert(t('flow.gauge.cannotUse'), blocked);
    if (!gaugeTypeApproved(g, cp))
      return showAlert(t('flow.gauge.typeNotApprovedTitle'),
        t('flow.gauge.typeNotApprovedBody', { type: g.gauge_type }));
    patch({ gauge_id: g.id, gauge_code: g.code,
            measurement_unit: cp.snapshot?.unit || g.range_unit || undefined });
    setShowScanner(false);
  };
  const lookupGauge = async (code: string) => {
    try {
      const g = await api<Gauge>(`/gauges/lookup?code=${encodeURIComponent(code.trim())}`);
      selectGauge(g);
    } catch (e: any) {
      showAlert(t('flow.gauge.notFoundTitle'), safeErrorMessage(e, t('flow.gauge.notFoundBody', { code })));
    }
  };
  const go = (next: number) => {
    const target = draft.checkpoints[next];
    if (target) router.replace({ pathname: '/checkpoint/[id]', params: { id: target.checkpoint_id } });
    else router.replace('/checklist');
  };
  return (
    <Screen><KeyboardAvoidingView style={{ flex: 1 }} behavior={keyboardBehavior(Platform.OS)}><ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.md }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: S.sm }}>
        <Text style={{ color: C.neutralIcon, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, letterSpacing: 1.3, flexShrink: 1 }} numberOfLines={1}>{cp.code}</Text>
        <View accessible accessibilityLabel={t('flow.checkpoint.positionA11y', { index: idx + 1, total: draft.checkpoints.length })} style={{ borderWidth: 1.5, borderColor: C.hairline, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 3, flexShrink: 0 }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 12, fontVariant: ['tabular-nums'] }}>{idx + 1}/{draft.checkpoints.length}</Text>
        </View>
      </View>
      <View style={{ marginVertical: 8 }}><ProgressBar done={idx + 1} total={draft.checkpoints.length} /></View>
      <Text style={{ color: C.text, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 31 }}>{checkpointLabel(lang, cp, checkpointTranslations)}</Text>
      {checkpointInstruction(lang, cp, checkpointTranslations) ? (
        <Text style={{ color: C.muted, fontSize: 14, lineHeight: 20, marginTop: 6 }}>{checkpointInstruction(lang, cp, checkpointTranslations)}</Text>
      ) : null}
      <View style={{ marginTop: S.md }}><LanguageSelector compact /></View>
      {cp.is_required ? <View style={{ flexDirection: 'row', marginTop: 8 }}><View style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexShrink: 0 }}><Text maxFontSizeMultiplier={1.3} style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11, letterSpacing: 0.5 }}>{t('checkpoint.requiredBadge')}</Text></View></View> : null}

      <Text style={{ color: C.muted, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, marginTop: S.lg, marginBottom: S.sm, letterSpacing: 1 }}>{t('checkpoint.gradeReference')}</Text>
      {gradesLoading ? <Skeleton height={110} /> : gradesError ? (
        <ErrorBox message={gradesError} onRetry={loadGrades} />
      ) : (
      <View style={{ flexDirection: 'row', gap: S.sm }}>
        {['A', 'B', 'C'].map((code) => {
          const g = grades.find((x) => x.code?.toUpperCase() === code);
          const selected = draft.gradeId && g && draft.gradeId === g.id;
          return (
            <Card key={code} accessibilityLabel={g ? t('flow.checkpoint.selectGradeA11y', { code }) : t('flow.checkpoint.gradeNotConfiguredA11y', { code })} accessibilityState={{ selected: !!selected, disabled: !g }} onPress={() => g && setDraft({ ...draft, gradeId: g.id })} style={{ flex: 1, alignItems: 'center', backgroundColor: C.card, borderColor: selected ? C.primaryDeep : C.border, borderWidth: selected ? 2 : 1, opacity: g ? 1 : 0.55 }}>
              <View style={{ width: 52, height: 52, borderRadius: 26, backgroundColor: GRADE_COLORS[code] + '2A', alignItems: 'center', justifyContent: 'center' }}>
                <Text style={{ color: GRADE_COLORS[code], fontSize: 24, fontFamily: FONT.heading, fontWeight: '700' }}>{code}</Text>
              </View>
              <Text style={{ color: C.muted, fontSize: 12, marginTop: 6, textAlign: 'center', lineHeight: 16 }} numberOfLines={2} ellipsizeMode="tail">{g ? (g.name || `Grade ${code}`) : t('checkpoint.gradeNotConfigured')}</Text>
              {selected ? <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center', flexWrap: 'wrap', gap: 4, marginTop: 4 }}><Icon name="check" size={13} color={GRADE_COLORS[code]} /><Text style={{ color: GRADE_COLORS[code], fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11, letterSpacing: 0.5 }}>{t('checkpoint.selected')}</Text></View> : null}
            </Card>);
        })}
      </View>)}
      <View style={{ marginTop: S.sm }}><GhostButton title={t('checkpoint.gradeGallery')} icon="grade" onPress={() => router.push('/grades')} /></View>

      <View style={{ marginTop: S.lg }}><OkNg value={result.result_value} onChange={(v) => patch({ result_value: v })}
        labels={{ ok: t('result.okWord'), ng: t('result.ngWord'), markOk: t('result.markOk'), markNg: t('result.markNg') }} /></View>
      {result.result_value === 'NG' ? (
        <VoiceRemarkPanel checkpointId={cp.checkpoint_id} checkpointCode={cp.code}
          initialTranscript={result.remark || ''} autoStart={voice === '1'}
          onSaved={(transcript) => patch({ remark: transcript })} />
      ) : null}

      {showGauge ? (
        <View style={{ marginTop: S.lg }}>
          <Text style={{ color: C.muted, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, marginBottom: S.sm, letterSpacing: 1 }}>
            {needsGauge ? t('flow.gauge.headingRequired') : t('flow.gauge.headingOptional')}
          </Text>
          {result.gauge_id || result.gauge_code ? (
            <Card style={{ borderColor: C.ok, backgroundColor: C.card, marginBottom: S.sm }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15 }}>
                {result.gauge_code ? t('flow.gauge.selected', { code: result.gauge_code }) : t('flow.gauge.selectedPlain')}
              </Text>
              <Text style={{ color: C.muted, marginTop: 2 }}>
                {t('flow.gauge.validityNote')}
              </Text>
              <View style={{ marginTop: S.sm }}>
                <GhostButton title={t('flow.gauge.clearSelection')} icon="x"
                  onPress={() => patch({ gauge_id: null, gauge_code: null })} />
              </View>
            </Card>
          ) : needsGauge ? (
            <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.sm, lineHeight: 20 }}>
              {t('flow.gauge.selectBeforeMeasure')}
            </Text>
          ) : null}
          <GhostButton title={showScanner ? t('flow.gauge.hideScanner') : t('flow.gauge.scan')} icon="camera"
            onPress={() => setShowScanner(!showScanner)} />
          {showScanner ? (
            <View style={{ minHeight: 560, marginTop: S.sm }}>
              <Scanner title={t('flow.gauge.scanTitle')} hint={t('flow.gauge.scanHint')}
                manualLabel={t('flow.gauge.manualLabel')}
                onCode={(code) => lookupGauge(code)} />
            </View>
          ) : null}
          {gaugeError ? (
            <View style={{ marginTop: S.sm }}>
              <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', marginBottom: S.sm }}>{gaugeError}</Text>
              <GhostButton title={t('flow.gauge.retryLoad')} icon="sync" onPress={() => {
                fetchAllPages<Gauge>((page, pageSize) =>
                  api<{ data: Gauge[]; total?: number }>(
                    `/gauges?page=${page}&page_size=${pageSize}`))
                  .then((rows) => { setGauges(rows); setGaugeError(''); })
                  .catch((e) => setGaugeError(safeErrorMessage(e)));
              }} />
            </View>
          ) : gauges.length === 0 ? (
            <Text style={{ color: C.muted, marginTop: S.sm }}>
              {t('flow.gauge.noneRegistered')}
            </Text>
          ) : gaugesForCheckpoint(gauges, cp).map((g) => {
            const usable = isGaugeUsable(g) && gaugeTypeApproved(g, cp);
            const selected = result.gauge_id === g.id;
            return (
              <Card key={g.id} onPress={() => selectGauge(g)}
                accessibilityLabel={t('flow.gauge.selectA11y', { code: g.code, status: gaugeStatusLabel(g, t) })}
                accessibilityState={{ selected, disabled: !usable }}
                style={{ marginTop: S.sm, opacity: usable ? 1 : 0.6, backgroundColor: C.card,
                         borderColor: selected ? C.primaryDeep : C.border, borderWidth: selected ? 2 : 1 }}>
                <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, lineHeight: 20 }}>
                  {g.code} · {g.name}{selected ? ` · ${t('flow.gauge.selectedSuffix')}` : ''}
                </Text>
                <Text style={{ color: C.muted, marginTop: 2, lineHeight: 19 }}>{gaugeRangeLabel(g)}</Text>
                <Text style={{ color: usable ? C.okDark : C.ngDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: 4, lineHeight: 19 }}>
                  {gaugeStatusLabel(g, t)}
                  {!gaugeTypeApproved(g, cp) ? ` · ${t('flow.gauge.typeNotApprovedSuffix')}` : ''}
                </Text>
                {!usable && gaugeBlockMessage(g, t) ? (
                  <Text style={{ color: C.ngDark, marginTop: 2 }}>{gaugeBlockMessage(g, t)}</Text>
                ) : null}
              </Card>
            );
          })}
        </View>
      ) : null}
      {/* Gauge / remark / measurement — dark card, white nested inputs. */}
      <Card style={{ marginTop: S.md, backgroundColor: C.card }}>
        <Field label={t('checkpoint.remarks')} value={result.remark || ''} onChangeText={(text: string) => patch({ remark: text })} placeholder={result.result_value === 'NG' ? t('checkpoint.remarkNgPlaceholder') : t('checkpoint.remarkPlaceholder')} multiline
          error={result.result_value === 'NG' && !result.remark?.trim() ? t('checkpoint.remarkRequiredError') : undefined} />
        <Field label={t('checkpoint.measuredValue')} value={numericText} keyboardType="numbers-and-punctuation"
          onChangeText={(text: string) => { setNumericText(text); patch({ numeric_value: parseNumericText(text) }); }} placeholder="e.g. 12.45" />
      </Card>
      <View style={{ marginTop: S.md }} />
      <GhostButton title={t('checkpoint.capturePhoto', { count: draft.photoUris.length })} icon="camera" onPress={() => router.push({ pathname: '/camera', params: { photoType: 'CHECKPOINT', checkpointId: cp.checkpoint_id } })} />
    </ScrollView></KeyboardAvoidingView>
    {/* Sticky Prev/Next: never clipped below the fold. */}
    <StickyFooter>
      <View style={{ flexDirection: 'row', gap: S.sm }}>
        <View style={{ flex: 1, minWidth: 0 }}><GhostButton title={t('common.previous')} icon="arrowLeft" onPress={() => go(idx - 1)} /></View>
        <View style={{ flex: 1, minWidth: 0 }}><PrimaryButton title={idx + 1 < draft.checkpoints.length ? t('common.next') : t('common.done')} icon={idx + 1 < draft.checkpoints.length ? 'arrowRight' : 'check'} onPress={() => go(idx + 1)} /></View>
      </View>
    </StickyFooter>
    </Screen>
  );
}
