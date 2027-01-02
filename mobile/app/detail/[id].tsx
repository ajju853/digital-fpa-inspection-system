/** Screen 24 — Inspection detail: checkpoints, barcodes, photos, reviews.
 * Factory-grade readiness card: machined segmented tabs with counts,
 * segmented pass-rate gauge, labelled evidence strip, tabular KPIs and
 * NG-first alert tiles. All counts from the API record. */
import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, Text, useWindowDimensions, View } from 'react-native';
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api, getBase } from '../../src/lib/api';
import { Checkpoint, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, ScreenHeader, Skeleton, StatusPill } from '../../src/components/ui';
import { useTheme } from '../../src/lib/themeContext';
import { formatCheckpointRow } from '../../src/lib/checkpointLabel';
import { Icon, IconName } from '../../src/components/icons';
import { C, FONT, R, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { AuthImage } from '../../src/components/AuthImage';
import { validUuidParam } from '../../src/lib/deeplink';
import { formatDateTimeIST, formatDateTimeShortIST } from '../../src/lib/dates';
import { cleanMachineName } from '../../src/lib/draftLabel';
import { useApp } from '../../src/lib/store';
import { enumLabel, type Translator, type TranslationKey } from '../../src/i18n';

type Tab = 'checkpoints' | 'barcodes' | 'evidence';
type CpFilter = 'ALL' | 'OK' | 'PENDING' | 'NG';
const TABS: { key: Tab; labelKey: TranslationKey; icon: IconName }[] = [
  { key: 'checkpoints', labelKey: 'detail.tabCheckpoints', icon: 'template' },
  { key: 'barcodes', labelKey: 'detail.tabBarcodes', icon: 'barcode' },
  { key: 'evidence', labelKey: 'detail.tabEvidence', icon: 'image' },
];

const keyExtractor = (c: Checkpoint) => c.checkpoint_id;

/** Memoised checkpoint row: switching tab/filter re-renders only rows
 * whose position/result/theme props changed. The checkpoint object
 * itself carries result_value/remark (QA-06), so no per-row lookup. */
const CheckpointRow = memo(function CheckpointRow({ item, first, last, isDaylight, t }: {
  item: Checkpoint; first: boolean; last: boolean; isDaylight: boolean; t: Translator;
}) {
  const { code, title, isUnapproved } = formatCheckpointRow(item.code, item.label);
  const isOk = item.result_value === 'OK'; const isNg = item.result_value === 'NG';
  return (
    <View accessible accessibilityLabel={t('detail.rowA11y', { code, title, suffix: isUnapproved ? t('detail.criteriaUnapprovedSuffix') : '', result: item.result_value || t('detail.notChecked') })}
      style={{
        flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingVertical: 10.5, paddingHorizontal: 12,
        backgroundColor: C.card,
        borderLeftWidth: 1, borderRightWidth: 1, borderColor: C.border,
        borderTopWidth: first ? 1 : 0, borderBottomWidth: last ? 1 : 0,
        borderTopLeftRadius: first ? 18 : 0, borderTopRightRadius: first ? 18 : 0,
        borderBottomLeftRadius: last ? 18 : 0, borderBottomRightRadius: last ? 18 : 0,
        borderBottomColor: C.border,
      }}>
      {!last ? <View style={{ position: 'absolute', left: 12, right: 12, bottom: 0, height: 1, backgroundColor: C.border }} /> : null}
      <View style={{
        width: 32, height: 32, borderRadius: 10, alignItems: 'center', justifyContent: 'center', flexShrink: 0,
        backgroundColor: isOk ? C.okBg : isNg ? C.ngBg : C.surfaceMuted,
        borderWidth: 1,
        borderColor: isOk ? (isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)')
          : isNg ? (isDaylight ? '#FECACA' : 'rgba(255,122,112,0.28)') : C.border,
      }}>
        <Icon name={isOk ? 'checkCircle' : isNg ? 'xCircle' : 'circle'} size={17}
          color={isOk ? C.okDark : isNg ? C.ngDark : C.faint} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
          <View style={{ backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 1, flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontSize: 10.5, fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{code}</Text>
          </View>
          <Text style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{title}</Text>
        </View>
        {isUnapproved ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 3 }}>
            <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: C.amber }} />
            <Text style={{ color: C.amberDark, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500' }}>{t('detail.criteriaUnapproved')}</Text>
          </View>) : null}
        {item.remark ? <Text style={{ color: C.muted, fontSize: 11.5, marginTop: 3, lineHeight: 16 }} numberOfLines={2}>“{item.remark}”</Text> : null}
      </View>
      <View style={{ flexShrink: 0 }}>
        <StatusPill status={item.result_value || 'NOT_CHECKED'} />
      </View>
    </View>);
});

export default function Detail() {
  const params = useLocalSearchParams<{ id: string }>(); const router = useRouter();
  // SEC-FPA-030: id is interpolated into the API path — UUID only.
  const id = validUuidParam(params.id);
  const [insp, setInsp] = useState<Inspection | null>(null); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [base, setBase] = useState('');
  const [tab, setTab] = useState<Tab>('checkpoints');
  const [cpFilter, setCpFilter] = useState<CpFilter>('ALL');
  const { isDaylight } = useTheme(); const { t } = useApp(); const { width: winW } = useWindowDimensions();
  const [gradeCode, setGradeCode] = useState('');
  const loadSeqRef = useRef(0);
  const loadedIdRef = useRef<string | null>(null);
  // Navigating A -> B must never keep showing record A (or its grade)
  // while B loads / after B errors.
  useEffect(() => {
    if (loadedIdRef.current !== id) {
      loadedIdRef.current = id;
      setInsp(null); setGradeCode('');
    }
  }, [id]);
  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true); setError(''); setBase(await getBase());
    if (seq !== loadSeqRef.current) return;
    if (!id) { setError(t('detail.invalidLink')); setLoading(false); return; }
    try {
      const [rec, grades] = await Promise.all([
        api<Inspection>(`/inspections/${id}`),
        // Detail payload carries only surface_grade_id — resolve the
        // real code from /surface-grades; failure leaves it unresolved,
        // never invented.
        api<any>('/surface-grades').catch(() => []),
      ]);
      if (seq !== loadSeqRef.current) return; // stale response
      setInsp(rec);
      const list = Array.isArray(grades) ? grades : grades?.data ?? [];
      setGradeCode(list.find((g: any) => g?.id === rec.surface_grade_id)?.code ?? '');
    }
    catch (e: any) {
      if (seq === loadSeqRef.current) setError(safeErrorMessage(e));
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, [id, t]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Backend returns result_value/remark on each checkpoint (no separate
  // results[] array) — read them from the checkpoint itself (QA-06).
  // Counts/filter memoised on the record + filter: tab switches and
  // refreshes no longer re-scan checkpoints several times per render.
  const derived = useMemo(() => {
    const enabled = (insp?.checkpoints ?? []).filter((c) => c.is_enabled !== false);
    let okCount = 0; let ngCount = 0; let ngNotes = 0; const ngCodes: string[] = [];
    for (const c of enabled) {
      if (c.result_value === 'OK') okCount += 1;
      else if (c.result_value === 'NG') { ngCount += 1; ngCodes.push(formatCheckpointRow(c.code, c.label).code); if (c.remark) ngNotes += 1; }
    }
    const checkedCount = okCount + ngCount;
    const pendingCount = enabled.length - checkedCount;
    const filteredCheckpoints = cpFilter === 'ALL' ? enabled : enabled.filter((c) =>
      cpFilter === 'OK' ? c.result_value === 'OK'
        : cpFilter === 'NG' ? c.result_value === 'NG'
          : c.result_value !== 'OK' && c.result_value !== 'NG');
    return {
      enabled, okCount, ngCount, checkedCount, pendingCount, filteredCheckpoints, ngNotes, ngCodes,
      hasUnapproved: enabled.some((c) => /\[UNAPPROVED\]/i.test(c.label || '')),
      cpFilters: [
        { key: 'ALL' as CpFilter, label: t('detail.filterAll'), count: enabled.length },
        { key: 'OK' as CpFilter, label: 'OK', count: okCount },
        { key: 'PENDING' as CpFilter, label: t('status.PENDING'), count: pendingCount },
        { key: 'NG' as CpFilter, label: 'NG', count: ngCount },
      ],
    };
  }, [insp, cpFilter, t]);
  const filteredLength = derived.filteredCheckpoints.length;
  const renderItem = useCallback(({ item, index }: { item: Checkpoint; index: number }) => (
    <CheckpointRow item={item} first={index === 0} last={index === filteredLength - 1} isDaylight={isDaylight} t={t} />
  ), [filteredLength, isDaylight, t]);
  if (loading && !insp) return <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title={t('detail.title')} /><View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}><Skeleton height={120} /><Skeleton /><Skeleton /></View></Screen>;
  if (!insp) return <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title={t('detail.title')} /><View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}>{error ? <ErrorBox message={error} onRetry={load} /> : null}<EmptyState icon="inspections" title={t('detail.notFound')} /></View></Screen>;
  const { enabled, okCount, ngCount, checkedCount, pendingCount, filteredCheckpoints, hasUnapproved, cpFilters, ngNotes, ngCodes } = derived;
  const evidenceCount = (insp.photos ?? []).length;
  const inspectorName = insp.inspector?.full_name || insp.inspector_name || '';
  const initials = inspectorName.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || 'FPA';
  const barcodeCount = (insp.barcodes ?? []).length;
  // Denominator is ALL enabled checkpoints, never just the checked
  // subset: 1 OK with 19 pending is 5.0% passed, not "100%".
  // Pending is always named in the summary while any remain.
  const passRate = enabled.length > 0 ? `${((okCount / enabled.length) * 100).toFixed(1)}%` : '—';
  const passSummary = enabled.length === 0 ? t('detail.noCheckpointsLoaded')
    : pendingCount > 0
      ? t('detail.passedOf', { total: enabled.length, pending: pendingCount, defects: ngCount ? t(ngCount === 1 ? 'detail.defectFlaggedSuffix' : 'detail.defectsFlaggedSuffix', { count: ngCount }) : '' })
      : ngCount > 0 ? t(ngCount === 1 ? 'detail.passRateDefect' : 'detail.passRateDefects', { count: ngCount })
      : t('detail.allChecksPassed');
  const gaugePill = ngCount > 0
    ? { label: t('detail.ngActionReq'), bg: isDaylight ? '#FEF2F2' : 'rgba(255,59,48,0.11)', fg: C.ngDark, bd: isDaylight ? '#FCA5A5' : 'rgba(255,59,48,0.38)' }
    : enabled.length > 0 && pendingCount === 0
      ? { label: t('detail.pass100'), bg: C.okBg, fg: C.okDark, bd: isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)' }
      : { label: t('detail.inProgress'), bg: C.amberBg, fg: C.amberDark, bd: C.amber };
  const tabCounts: Record<Tab, number> = { checkpoints: enabled.length, barcodes: barcodeCount, evidence: evidenceCount };
  const stripTiles: { icon: IconName; value: string; label: string; a11y: string; onPress: () => void }[] = [
    { icon: 'template', value: `${checkedCount}/${enabled.length}`, label: t('detail.stripChecklist'), a11y: t('detail.stripCheckpointsA11y', { count: enabled.length }), onPress: () => setTab('checkpoints') },
    { icon: 'barcode', value: `${barcodeCount}/3`, label: t('detail.tabBarcodes'), a11y: t('detail.stripBarcodesA11y', { count: barcodeCount }), onPress: () => setTab('barcodes') },
    { icon: 'review', value: gradeCode ? gradeCode : insp.surface_grade_id ? t('detail.verified') : t('status.PENDING'), label: t('detail.gradeId'), a11y: t('detail.gradeIdA11y', { state: gradeCode ? t('detail.gradeState', { grade: gradeCode }) : insp.surface_grade_id ? t('detail.gradeSelectedLower') : t('detail.gradePendingLower') }), onPress: () => setTab('checkpoints') },
    { icon: 'image', value: t('detail.filesCount', { count: evidenceCount }), label: t('detail.photos'), a11y: t('detail.evidenceA11y', { count: evidenceCount }), onPress: () => setTab('evidence') },
  ];
  const narrowStrip = winW <= 360;
  const machineKicker = [insp.machine?.code, cleanMachineName(insp.machine?.name || insp.machine_name)].filter(Boolean).join(' · ');
  const revRaw = (insp.part?.revision_code || '').trim();
  const revLabel = revRaw ? (/^rev\b/i.test(revRaw) ? revRaw : t('detail.revLabel', { rev: revRaw })) : '';
  // Grade semantics: A green, B amber, C RED (never amber).
  const gradePill = gradeCode === 'A'
    ? { label: t('detail.gradePill', { grade: 'A' }), bg: C.okBg, fg: C.okDark, bd: isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)' }
    : gradeCode.toUpperCase().startsWith('C')
      ? { label: t('detail.gradePill', { grade: gradeCode }), bg: C.ngBg, fg: C.ngDark, bd: C.ng }
      : gradeCode
      ? { label: t('detail.gradePill', { grade: gradeCode }), bg: C.amberBg, fg: C.amberDark, bd: C.amber }
      : insp.surface_grade_id
        ? { label: t('detail.selectedPill'), bg: C.surfaceMuted, fg: C.muted, bd: C.border }
        : { label: t('detail.notSelectedPill'), bg: C.amberBg, fg: C.amberDark, bd: C.amber };
  return (
    <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title={t('detail.title')} right={<StatusPill status={insp.status} />} /><FlatList data={tab === 'checkpoints' ? filteredCheckpoints : []} keyExtractor={keyExtractor}
      initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
      ListHeaderComponent={<>
        {/* Obsidian identity hero — machine, part, revision, owner. */}
        <View accessible accessibilityLabel={t('detail.heroA11y', { number: insp.inspection_number || t('detail.draftLower'), machine: machineKicker || t('detail.machineNotRecordedLower'), area: insp.area_name ? t('detail.areaSuffix', { area: insp.area_name }) : '', part: insp.part?.part_number || t('detail.notRecorded'), rev: revLabel ? t('detail.revSuffix', { rev: revLabel }) : '', inspector: inspectorName || t('detail.notRecorded') })}
          style={{ backgroundColor: isDaylight ? '#121412' : '#171A17', borderWidth: 1, borderColor: isDaylight ? '#121412' : '#262B26', borderRadius: 16, padding: 14 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ flex: 1, color: '#DCFF00', fontFamily: FONT.monoSemibold, fontSize: 10.5, lineHeight: 14, letterSpacing: 1, textTransform: 'uppercase', includeFontPadding: false }}>
              {machineKicker || t('detail.machineNotRecorded')}
            </Text>
            {insp.area_name ? <View style={{ backgroundColor: '#232823', borderWidth: 1, borderColor: '#2E332E', borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3, flexShrink: 0 }}>
              <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ color: '#D6DBD6', fontFamily: FONT.semibold, fontSize: 11, lineHeight: 14, includeFontPadding: false }}>{insp.area_name}</Text>
            </View> : null}
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, marginTop: 8 }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25}
                style={{ color: '#FFFFFF', fontFamily: FONT.heading, fontSize: 21, lineHeight: 27, letterSpacing: -0.3, fontVariant: ['tabular-nums'], includeFontPadding: false }}>
                {insp.part?.part_number || insp.inspection_number || t('detail.inspectionFallback')}
              </Text>
              {insp.part?.name ? <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25}
                style={{ color: '#B0B5B0', fontFamily: FONT.body, fontSize: 12.5, lineHeight: 17, marginTop: 2, includeFontPadding: false }}>{insp.part.name}</Text> : null}
            </View>
            {revLabel ? <View style={{ backgroundColor: '#DCFF00', borderRadius: 8, paddingHorizontal: 9, paddingVertical: 4, flexShrink: 0, marginTop: 2 }}>
              <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ color: '#121412', fontFamily: FONT.semibold, fontSize: 12, lineHeight: 15, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{revLabel}</Text>
            </View> : null}
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 12, paddingTop: 11, borderTopWidth: 1, borderTopColor: '#232823' }}>
            <View accessible accessibilityLabel={inspectorName ? t('detail.inspectorA11y', { name: inspectorName }) : t('detail.inspectorNotRecorded')}
              style={{ width: 24, height: 24, borderRadius: 7, backgroundColor: '#232823', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <Text maxFontSizeMultiplier={1.1} style={{ color: '#DCFF00', fontFamily: FONT.monoSemibold, fontSize: 10, lineHeight: 13, includeFontPadding: false }}>{initials}</Text>
            </View>
            <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25}
              style={{ flex: 1, color: '#FFFFFF', fontFamily: FONT.semibold, fontSize: 13, lineHeight: 17, includeFontPadding: false }}>{inspectorName || '—'}</Text>
            <Text numberOfLines={1} maxFontSizeMultiplier={1.25}
              style={{ color: '#B0B5B0', fontFamily: FONT.mono, fontSize: 11, lineHeight: 14, fontVariant: ['tabular-nums'], includeFontPadding: false }}>
              {insp.inspection_number || t('detail.draftUnsubmitted')}
            </Text>
          </View>
        </View>
        {(insp.status_reasons ?? []).map((r, i) => (
          <View key={`${r.code}-${i}`} style={{ flexDirection: 'row', gap: 7, marginTop: 8, alignItems: 'flex-start' }}>
            <Icon name="alertTriangle" size={16} color={C.amberDark} />
            <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, flex: 1, lineHeight: 19, includeFontPadding: false }}>{r.message}</Text>
          </View>))}
        {/* Machined 2x2 spec sheet — batch never falls back to part no. */}
        <View style={{ marginTop: S.md, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, overflow: 'hidden' }}>
          <View style={{ flexDirection: 'row' }}>
            <View accessible accessibilityLabel={t('detail.batchLotA11y', { value: insp.batch_lot?.trim() || t('summary.notEntered') })}
              style={{ flex: 1, padding: 12, borderRightWidth: 1, borderRightColor: C.border }}>
              <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, letterSpacing: 1, includeFontPadding: false }}>{t('detail.batchLotUpper')}</Text>
              <Text numberOfLines={1} ellipsizeMode="tail" maxFontSizeMultiplier={1.25}
                style={{ color: insp.batch_lot?.trim() ? C.text : C.muted, fontFamily: FONT.monoSemibold, fontSize: 13.5, lineHeight: 18, marginTop: 4, fontVariant: ['tabular-nums'], includeFontPadding: false }}>
                {insp.batch_lot?.trim() || t('summary.notEntered')}
              </Text>
            </View>
            <View accessible accessibilityLabel={t('detail.surfaceGradeA11y', { grade: gradePill.label.replace('• ', '') })} style={{ flex: 1, padding: 12 }}>
              <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, letterSpacing: 1, includeFontPadding: false }}>{t('detail.surfaceGradeUpper')}</Text>
              <View style={{ alignSelf: 'flex-start', marginTop: 4, backgroundColor: gradePill.bg, borderWidth: 1, borderColor: gradePill.bd, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                <Text numberOfLines={1} maxFontSizeMultiplier={1.25} style={{ color: gradePill.fg, fontFamily: FONT.semibold, fontSize: 11.5, lineHeight: 15, includeFontPadding: false }}>{gradePill.label}</Text>
              </View>
            </View>
          </View>
          <View style={{ flexDirection: 'row', borderTopWidth: 1, borderTopColor: C.border }}>
            {([
              { label: t('detail.createdIst'), value: formatDateTimeShortIST(insp.created_at) || '—' },
              { label: t('detail.updatedIst'), value: formatDateTimeShortIST(insp.updated_at) || '—' },
            ]).map((cell, i) => (
              <View key={cell.label} accessible accessibilityLabel={`${cell.label}: ${cell.value}`}
                style={{ flex: 1, padding: 12, borderRightWidth: i ? 0 : 1, borderRightColor: C.border }}>
                <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, letterSpacing: 1, includeFontPadding: false }}>{cell.label}</Text>
                <Text numberOfLines={1} maxFontSizeMultiplier={1.25}
                  style={{ color: C.text, fontFamily: FONT.monoSemibold, fontSize: 13.5, lineHeight: 18, marginTop: 4, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{cell.value}</Text>
              </View>))}
          </View>
          {([
            insp.submitted_at ? { label: t('detail.submittedIst'), value: formatDateTimeShortIST(insp.submitted_at) } : null,
            insp.closed_at ? { label: t('detail.closedIst'), value: formatDateTimeShortIST(insp.closed_at) } : null,
            insp.grade_note ? { label: t('detail.gradeNote'), value: insp.grade_note } : null,
          ].filter(Boolean) as { label: string; value: string }[]).map((row) => (
            <View key={row.label} accessible accessibilityLabel={`${row.label}: ${row.value}`}
              style={{ paddingHorizontal: 12, paddingVertical: 10, borderTopWidth: 1, borderTopColor: C.border }}>
              <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, letterSpacing: 1, includeFontPadding: false }}>{row.label}</Text>
              <Text maxFontSizeMultiplier={1.25} style={{ color: C.text, fontFamily: FONT.body, fontSize: 13, lineHeight: 18, marginTop: 3, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{row.value}</Text>
            </View>))}
        </View>
        {/* Inspection readiness card — data-first industrial redesign. */}
        <View style={{ marginTop: S.md, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, padding: 12 }}>
          {/* Machined segmented track with embedded live counts. */}
          <View style={{ flexDirection: 'row', gap: 3, backgroundColor: isDaylight ? '#EEF1EC' : '#101210', borderWidth: 1, borderColor: C.border, borderRadius: 10, padding: 3 }}>
            {TABS.map((tabItem) => {
              const active = tab === tabItem.key;
              return (
                <Pressable key={tabItem.key} accessibilityRole="button" accessibilityLabel={t('detail.showTabA11y', { label: t(tabItem.labelKey), count: tabCounts[tabItem.key] })}
                  accessibilityState={{ selected: active }} onPress={() => setTab(tabItem.key)}
                  style={({ pressed }) => ({
                    flex: tabItem.key === 'checkpoints' ? 1.3 : 1, minHeight: 48, borderRadius: 8, paddingHorizontal: 4,
                    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 5,
                    backgroundColor: active ? (isDaylight ? '#121412' : '#DCFF00') : 'transparent',
                    opacity: pressed ? 0.8 : 1,
                  })}>
                  <Text numberOfLines={1} style={{ color: active ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted, fontFamily: FONT.semibold, fontSize: 11, lineHeight: 14, includeFontPadding: false }}>{t(tabItem.labelKey)}</Text>
                  <View style={{ borderRadius: 5, paddingHorizontal: 5, paddingVertical: 1, backgroundColor: active ? (isDaylight ? '#DCFF00' : '#121412') : C.surfaceMuted }}>
                    <Text style={{ color: active ? (isDaylight ? '#121412' : '#DCFF00') : C.muted, fontFamily: FONT.monoSemibold, fontSize: 10.5, lineHeight: 14, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{tabCounts[tabItem.key]}</Text>
                  </View>
                </Pressable>);
            })}
          </View>
          {/* Segmented pass-rate gauge — one segment per enabled checkpoint. */}
          <View accessible accessibilityLabel={t('detail.verificationA11y', { rate: passRate, summary: passSummary, ok: okCount, ng: ngCount, codes: ngCodes.length ? t('detail.codesSuffix', { codes: ngCodes.join(', ') }) : '', pending: pendingCount })}
            style={{ marginTop: 10, backgroundColor: isDaylight ? '#F7F9F5' : '#111311', borderWidth: 1, borderColor: C.border, borderRadius: 11, padding: 12 }}>
            <View style={{ flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8 }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 10, lineHeight: 13, letterSpacing: 1.1, includeFontPadding: false }}>{t('detail.checkpointVerification')}</Text>
                <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: 6, flexWrap: 'wrap', marginTop: 3 }}>
                  <Text style={{ color: C.text, fontFamily: FONT.monoSemibold, fontSize: 22, lineHeight: 28, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{passRate}</Text>
                  <Text style={{ color: C.muted, fontFamily: FONT.body, fontSize: 12, lineHeight: 16, includeFontPadding: false }}>{passSummary}</Text>
                </View>
              </View>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, borderWidth: 1, borderColor: gaugePill.bd, backgroundColor: gaugePill.bg, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 4, flexShrink: 0 }}>
                <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: gaugePill.fg }} />
                <Text style={{ color: gaugePill.fg, fontFamily: FONT.semibold, fontSize: 11, lineHeight: 14, includeFontPadding: false }}>{gaugePill.label}</Text>
              </View>
            </View>
            {enabled.length ? <>
              <View style={{ flexDirection: 'row', gap: 3, marginTop: 10 }}>
                {enabled.map((c) => {
                  const st = c.result_value === 'OK' ? 'ok' : c.result_value === 'NG' ? 'ng' : 'pending';
                  return <View key={c.checkpoint_id} style={{ flex: 1, height: 14, borderRadius: 3,
                    backgroundColor: st === 'ok' ? C.ok : st === 'ng' ? C.ng : C.surfaceMuted,
                    borderWidth: st === 'ng' ? 1.5 : 1,
                    borderColor: st === 'ng' ? C.ngDark : C.border }} />;
                })}
              </View>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8, marginTop: 6 }}>
                <Text style={{ color: C.faint, fontFamily: FONT.mono, fontSize: 10, lineHeight: 13, includeFontPadding: false }}>{formatCheckpointRow(enabled[0]!.code, enabled[0]!.label).code}</Text>
                <Text numberOfLines={1} style={{ flex: 1, textAlign: 'center', color: ngCount ? C.ngDark : C.muted, fontFamily: FONT.monoSemibold, fontSize: 10.5, lineHeight: 14, fontVariant: ['tabular-nums'], includeFontPadding: false }}>
                  {t('detail.countsLine', { ok: okCount, ng: ngCount, codes: ngCodes.length ? t('detail.codesSuffix', { codes: ngCodes.join(', ') }) : '', pending: pendingCount ? t('detail.pendingSuffix', { count: pendingCount }) : '' })}
                </Text>
                <Text style={{ color: C.faint, fontFamily: FONT.mono, fontSize: 10, lineHeight: 13, includeFontPadding: false }}>{formatCheckpointRow(enabled[enabled.length - 1]!.code, enabled[enabled.length - 1]!.label).code}</Text>
              </View>
            </> : <Text style={{ color: C.muted, fontFamily: FONT.body, fontSize: 12.5, lineHeight: 17, marginTop: 8, includeFontPadding: false }}>{t('detail.noCheckpointsYet')}</Text>}
          </View>
          {/* Labelled 4-column evidence strip (2x2 on narrow screens). */}
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 }}>
            {stripTiles.map((tile) => (
              <Pressable key={tile.label} accessibilityRole="button" accessibilityLabel={tile.a11y} onPress={tile.onPress}
                style={({ pressed }) => ({
                  flexBasis: narrowStrip ? '48%' : '23%', flexGrow: 1, minHeight: 52, borderRadius: 10,
                  borderWidth: 1, borderColor: C.border, backgroundColor: C.card,
                  paddingHorizontal: 7, paddingVertical: 8, opacity: pressed ? 0.8 : 1,
                })}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                  <Icon name={tile.icon} size={13} color={C.neutralIcon} />
                  <Text numberOfLines={1} style={{ color: C.text, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{tile.value}</Text>
                </View>
                <Text numberOfLines={1} style={{ color: C.muted, fontFamily: FONT.body, fontSize: 11, lineHeight: 14, marginTop: 2, includeFontPadding: false }}>{tile.label}</Text>
              </Pressable>))}
          </View>
          {/* 3-column tabular KPI row. */}
          <View style={{ flexDirection: 'row', marginTop: 12, borderTopWidth: 1, borderTopColor: C.border, paddingTop: 10 }}>
            {([
              { label: t('detail.totalChecks'), value: enabled.length, color: C.text },
              { label: t('detail.okPassedUpper'), value: okCount, color: C.okDark },
              { label: t('detail.ngFoundUpper'), value: ngCount, color: ngCount ? C.ngDark : C.muted },
            ]).map((k, i) => (
              <View key={k.label} accessible accessibilityLabel={`${k.label}: ${k.value}`}
                style={{ flex: 1, paddingLeft: i ? 12 : 0, borderLeftWidth: i ? 1 : 0, borderLeftColor: C.border }}>
                <Text style={{ color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9.5, lineHeight: 13, letterSpacing: 1, includeFontPadding: false }}>{k.label}</Text>
                <Text style={{ color: k.color, fontFamily: FONT.monoSemibold, fontSize: 24, lineHeight: 31, marginTop: 2, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{k.value}</Text>
              </View>))}
          </View>
          {/* Bottom action tiles — NG alert louder than evidence. */}
          <View style={{ flexDirection: 'row', gap: 10, marginTop: 12 }}>
            <Pressable accessibilityRole="button" accessibilityLabel={t('detail.evidenceA11y', { count: evidenceCount })}
              onPress={() => setTab('evidence')}
              style={({ pressed }) => ({ flex: 1, minHeight: 96, borderRadius: 12, padding: 12, borderWidth: 1, borderColor: C.border, backgroundColor: isDaylight ? '#F7F9F5' : '#1D211D', opacity: pressed ? 0.85 : 1 })}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <Text numberOfLines={1} style={{ flex: 1, color: C.muted, fontFamily: FONT.monoSemibold, fontSize: 9, lineHeight: 12, letterSpacing: 0.6, includeFontPadding: false }}>{t('detail.evidencePhotosUpper')}</Text>
                <View style={{ width: 28, height: 28, borderRadius: 8, borderWidth: 1, borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center' }}>
                  <Icon name="arrowRight" size={14} color={C.text} />
                </View>
              </View>
              <Text style={{ color: C.text, fontSize: 28, fontFamily: FONT.monoSemibold, lineHeight: 36, marginTop: 6, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{evidenceCount}</Text>
              <Text style={{ color: C.muted, fontFamily: FONT.body, fontSize: 11.5, lineHeight: 15, includeFontPadding: false }}>{t('detail.viewGallery')}</Text>
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel={t('detail.ngNotesA11y', { count: ngNotes })}
              onPress={() => { setTab('checkpoints'); setCpFilter('NG'); }}
              style={({ pressed }) => ({ flex: 1, minHeight: 96, borderRadius: 12, padding: 12, borderWidth: 1,
                borderColor: ngNotes ? (isDaylight ? '#FCA5A5' : 'rgba(255,59,48,0.38)') : C.border,
                backgroundColor: ngNotes ? (isDaylight ? '#FEF2F2' : 'rgba(255,59,48,0.11)') : (isDaylight ? '#F7F9F5' : '#1D211D'),
                opacity: pressed ? 0.85 : 1 })}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <Text numberOfLines={1} style={{ flex: 1, color: ngNotes ? C.ngDark : C.muted, fontFamily: FONT.monoSemibold, fontSize: 8.5, lineHeight: 11, letterSpacing: 0.4, includeFontPadding: false }}>{t('detail.ngNotesUpper')}</Text>
                <View style={{ width: 28, height: 28, borderRadius: 8, borderWidth: 1, borderColor: ngNotes ? C.ng : C.border, backgroundColor: ngNotes ? C.ng : C.card, alignItems: 'center', justifyContent: 'center' }}>
                  <Icon name="arrowRight" size={14} color={ngNotes ? C.onNg : C.text} />
                </View>
              </View>
              <Text style={{ color: ngNotes ? C.ngDark : C.text, fontSize: 28, fontFamily: FONT.monoSemibold, lineHeight: 36, marginTop: 6, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{ngNotes}</Text>
              <Text numberOfLines={1} style={{ color: ngNotes ? C.ngDark : C.muted, fontFamily: FONT.semibold, fontSize: 11.5, lineHeight: 15, includeFontPadding: false }}>
                {ngNotes ? t('detail.fixInspect', { code: ngCodes[0] ?? '' }).trim() : t('detail.noDefectsFlagged')}
              </Text>
            </Pressable>
          </View>
        </View>
        {tab === 'barcodes' ? ((insp.barcodes ?? []).length ? <Card style={{ marginTop: S.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <Icon name="barcode" size={19} color={C.neutralIcon} />
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>{t('detail.tabBarcodes')}</Text>
          </View>
          {(insp.barcodes ?? []).map((b, i) => <Text key={i} style={{ color: C.muted, marginTop: 4, lineHeight: 19, fontVariant: ['tabular-nums'] }}>{enumLabel(t, 'flow.barcodeType', b.barcode_type)}: {b.value} ({enumLabel(t, 'flow.scanSource', b.scan_source)}){b.validation_status ? ` · ${enumLabel(t, 'flow.barcodeValidation', b.validation_status)}` : ''}</Text>)}
        </Card> : <EmptyState icon="barcode" title={t('detail.noBarcodes')} />) : null}
        {tab === 'evidence' ? ((insp.photos ?? []).length ? <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: S.md }}>
          {(insp.photos ?? []).map((p) => {
            const uri = p.url ? (p.url.startsWith('http') ? p.url : `${base}${p.url}`) : `${base}/photos/${p.id}/content`;
            return <Pressable key={p.id} accessibilityRole="button" accessibilityLabel={t('detail.openPhotoA11y', { type: enumLabel(t, 'flow.photoType', p.photo_type) })} style={{ width: '31.5%', minWidth: 48, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri, title: enumLabel(t, 'flow.photoType', p.photo_type) } })}>
              <AuthImage uri={uri} style={{ width: '100%', aspectRatio: 1, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} /></Pressable>;
          })}
        </View> : <EmptyState icon="image" title={t('detail.noEvidencePhotos')} />) : null}
        {tab === 'checkpoints' ? <View style={{ marginTop: S.lg, marginBottom: S.sm }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm }}>
            <Text style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700' }}>{t('detail.tabCheckpoints')}</Text>
            <View accessible accessibilityLabel={t('detail.checkedA11y', { checked: checkedCount, total: enabled.length })}
              style={{ borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, borderWidth: 1,
                backgroundColor: enabled.length > 0 && checkedCount === enabled.length ? C.okBg : C.surfaceMuted,
                borderColor: enabled.length > 0 && checkedCount === enabled.length ? (isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)') : C.border }}>
              <Text maxFontSizeMultiplier={1.25} style={{ color: enabled.length > 0 && checkedCount === enabled.length ? C.okDark : C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], includeFontPadding: false }}>
                {t('detail.checkedCount', { checked: checkedCount, total: enabled.length })}
              </Text>
            </View>
          </View>
          {/* Stacked OK/NG progress — widths straight from API counts. */}
          <View accessible accessibilityLabel={t('detail.progressA11y', { ok: okCount, ng: ngCount, pending: pendingCount })}
            style={{ height: 4, borderRadius: 999, backgroundColor: C.border, marginTop: 10, flexDirection: 'row', overflow: 'hidden' }}>
            {enabled.length > 0 && okCount > 0 ? <View style={{ width: `${(okCount / enabled.length) * 100}%`, backgroundColor: C.ok }} /> : null}
            {enabled.length > 0 && ngCount > 0 ? <View style={{ width: `${(ngCount / enabled.length) * 100}%`, backgroundColor: C.ng }} /> : null}
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginTop: 10 }} contentContainerStyle={{ gap: 8, paddingRight: 4 }}>
            {cpFilters.map((f) => {
              const active = cpFilter === f.key;
              return (
                <Pressable key={f.key} accessibilityRole="button" accessibilityLabel={t('detail.filterA11y', { label: f.label, count: f.count })}
                  accessibilityState={{ selected: active }} onPress={() => setCpFilter(f.key)} hitSlop={6}
                  style={({ pressed }) => ({
                    height: 32, paddingHorizontal: 13, borderRadius: 999, flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 0,
                    borderWidth: 1, opacity: pressed ? 0.8 : 1,
                    backgroundColor: active ? (isDaylight ? '#121412' : C.white) : C.card,
                    borderColor: active ? (isDaylight ? '#121412' : C.white) : C.border,
                  })}>
                  <Text maxFontSizeMultiplier={1.25} style={{ color: active ? (isDaylight ? '#FFFFFF' : '#121412') : C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{f.label}</Text>
                  <Text maxFontSizeMultiplier={1.25} style={{ color: active ? (isDaylight ? '#DCFF00' : '#3F6212') : C.muted, fontSize: 12, fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{f.count}</Text>
                </Pressable>);
            })}
          </ScrollView>
        </View> : null}
      </>}
      ListEmptyComponent={tab === 'checkpoints'
        ? (enabled.length === 0
          ? <EmptyState icon="template" title={t('detail.noCheckpointsRecorded')} />
          : <EmptyState icon="template" title={cpFilter === 'NG' ? t('detail.noNgCheckpoints') : cpFilter === 'OK' ? t('detail.noOkCheckpoints') : t('detail.noPendingCheckpoints')} />)
        : null}
      ListFooterComponent={<>
        {tab === 'checkpoints' && hasUnapproved && filteredCheckpoints.length > 0 ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 10, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, borderRadius: 12, paddingHorizontal: 12, paddingVertical: 9 }}>
            <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: C.amber }} />
            <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1 }}>{t('detail.amberTagNote')}</Text>
          </View>) : null}
        {(insp.reviews ?? []).length ? <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}><Icon name="review" size={19} color={C.neutralIcon} /><Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>{t('detail.reviews')}</Text></View>
        {(insp.reviews ?? []).map((r) => <Text key={r.id} style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{enumLabel(t, 'flow.reviewAction', r.action)} — {r.reviewer_name || ''}{r.created_at ? ` · ${formatDateTimeIST(r.created_at)}` : ''}{r.comment ? `: “${r.comment}”` : ''}</Text>)}
      </Card> : null}
      </>}
      renderItem={renderItem} /></Screen>
  );
}
