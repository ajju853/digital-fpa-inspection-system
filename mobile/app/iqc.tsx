/** Incoming Inspection (IQC) — SQM Phase 2 stack route (5 tabs kept).
 * Scan lot QR (MAT-YYYY-XXXX) or pick a pending lot -> checklist
 * (OK/NG/NA + numeric spec) -> packaging/COA/defect photos ->
 * submit. Receiver != inspector (backend 403, audited); Store/Admin
 * cannot inspect. No connection at submit: the whole submission is
 * queued on-device (encrypted) and replayed idempotently. */
import React, { useCallback, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto } from '../src/lib/photoCompress';
import { useApp } from '../src/lib/store';
import { canInspectIqc } from '../src/lib/roles';
import { isNetworkError } from '../src/lib/api';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Scanner } from '../src/components/scanner';
import { Icon } from '../src/components/icons';
import { cleanPartDisplayName } from '../src/lib/parts';
import { keyboardBehavior } from '../src/lib/layout';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { enumLabel } from '../src/i18n';
import { parseNumericText } from '../src/lib/numericInput';
import {
  DEFAULT_IQC_CHECKS, createIqc,
  fetchBatchByLotCode, fetchPendingBatches, flushIqcQueue,
  iqcQtysValid, loadIqcQueue, parseLotCode, previewVerdict,
  putIqcResults,
  queueIqcOffline, submitIqc, uploadIqcPhoto,
  type IqcPhotoKind, type IqcResultRow, type MaterialBatch,
} from '../src/lib/sqm';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
const num = parseNumericText;

export default function Iqc() {
  const { user, t } = useApp();
  // Display-only: known default check labels localize; the stored
  // check_label data submitted to the server never changes.
  const checkLabel = (label: string) => ({
    'Packaging intact / no damage': t('iqc.checkPackaging'),
    'Label & supplier batch match GRN': t('iqc.checkLabel'),
    'COA verified against specification': t('iqc.checkCoa'),
    'Visual / dimensional sample check': t('iqc.checkVisual'),
  } as Record<string, string>)[label] ?? label;
  const modeLabel = (m: string) => enumLabel(t, 'iqc.mode', m);
  const kindLabel = (k: string) => enumLabel(t, 'iqc.photoKind', k);
  const insets = useSafeAreaInsets();
  const [pending, setPending] = useState<MaterialBatch[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [batch, setBatch] = useState<MaterialBatch | null>(null);
  const [rows, setRows] = useState<IqcResultRow[]>(DEFAULT_IQC_CHECKS);
  // Raw spec/measured text per row+field: deriving the field value
  // from the parsed number eats the decimal point while typing.
  const [numericTexts, setNumericTexts] = useState<
    Record<string, string>>({});
  const [qtys, setQtys] = useState({ sample: '10', inspected: '10',
                                     rejected: '0' });
  const [photos, setPhotos] = useState<
    { kind: IqcPhotoKind; uri: string }[]>([]);
  const [photoKind, setPhotoKind] =
    useState<IqcPhotoKind>('PACKAGING');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    // Role gate BEFORE any flush/fetch: a non-inspector opening this
    // route must not replay queued IQCs or pull pending lots.
    if (!canInspectIqc(user)) return;
    try {
      // Explicit screen flush: own items + legacy unstamped ones;
      // another user's stamped items stay quarantined (global
      // auto-sync in the store flushes own items from anywhere).
      const flushed = await flushIqcQueue(
        { ownerId: user?.id, includeLegacy: true });
      if (flushed.done.length > 0) {
        showAlert(t('iqc.queuedSubmitted'),
          flushed.done.map((i) =>
            `${i.iqc_number} ${i.internal_lot_code}: ${i.verdict}`)
            .join('\n'));
      }
      for (const d of flushed.dropped) {
        showAlert(t('iqc.queuedRefused'),
          `${d.lot}: ${d.reason}`);
      }
      // Count only this user's (or legacy) queued items — another
      // user's quarantined items stay in storage but are not ours.
      setQueued((await loadIqcQueue().catch(() => []))
        .filter((q) => !q.owner_id || q.owner_id === user?.id)
        .length);
    } catch { /* queue stays; load below surfaces connectivity */ }
    try {
      setPending(await fetchPendingBatches());
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      setQueued((await loadIqcQueue().catch(() => []))
        .filter((q) => !q.owner_id || q.owner_id === user?.id)
        .length);
    }
  }, [user, t]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try { await load(); } finally { setRefreshing(false); }
  }, [load]);

  const pickBatch = (b: MaterialBatch) => {
    setBatch(b); setDone(null); setPhotos([]);
    setRows(DEFAULT_IQC_CHECKS); setNumericTexts({});
    // Quantities are per-lot: never carry the previous lot's
    // sample/inspected/rejected into this lot's submission.
    setQtys({ sample: '10', inspected: '10', rejected: '0' });
  };

  const onCode = useCallback(async (code: string) => {
    const lot = parseLotCode(code);
    setScanning(false);
    if (!lot) {
      showAlert(t('iqc.notLotTag'), t('iqc.notLotTagBody'));
      return;
    }
    try {
      const found = await fetchBatchByLotCode(lot);
      if (!found) {
        showAlert(t('iqc.lotNotFound'), t('iqc.lotNotFoundBody', { lot }));
      } else if (found.received_by
        && found.received_by === user?.id) {
        // Segregation up front, not a 403 after the checklist:
        // the receiver can never inspect their own lot.
        showAlert(t('iqc.ownReceivedLot'),
          t('iqc.ownReceivedLotBody', { lot }));
      } else if (found.iqc_status !== 'PENDING_IQC') {
        showAlert(t('iqc.lotDecided'),
          t('iqc.lotDecidedBody', { lot, status: found.iqc_status }));
      } else pickBatch(found);
    } catch (e: any) {
      showAlert(t('iqc.couldNotLoadLot'), safeErrorMessage(e));
    }
  }, [t, user?.id]);

  const addPhoto = async () => {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    const result = perm.granted
      ? await ImagePicker.launchCameraAsync({ quality: 0.85 })
      : await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'], quality: 0.85,
      });
    if (!result.canceled && result.assets[0]?.uri) {
      const uri = await compressEvidencePhoto(
        result.assets[0].uri, result.assets[0].width);
      setPhotos((prev) => [...prev, { kind: photoKind, uri }]);
    }
  };

  const preview = batch ? previewVerdict({
    mode: batch.inspection_mode, results: rows,
    rejectedQty: num(qtys.rejected) ?? 0,
    coaPresent: batch.coa_present
      || photos.some((p) => p.kind === 'COA'),
    // Server TIGHTENED evidence photo excludes COA kind.
    photoCount: photos.filter((p) => p.kind !== 'COA').length,
    expired: batch.expired,
    supplierBlocked: !!batch.supplier_status
      && batch.supplier_status !== 'APPROVED'
      && batch.supplier_status !== 'CONDITIONAL',
  }) : null;

  const submit = async () => {
    if (!batch) return;
    const payload = {
      client_event_id: `mobile-iqc-${Date.now()}-${Math.random()
        .toString(36).slice(2, 10)}`,
      internal_lot_code: batch.internal_lot_code,
      results: rows,
      sample_qty: num(qtys.sample) ?? 0,
      inspected_qty: num(qtys.inspected) ?? 0,
      rejected_qty: num(qtys.rejected) ?? 0,
      photos,
    };
    setBusy(true);
    try {
      const iqc = await createIqc({
        batch_id: batch.id,
        client_event_id: payload.client_event_id,
        sample_qty: payload.sample_qty,
      });
      await putIqcResults(iqc.id, payload);
      for (const photo of photos) {
        await uploadIqcPhoto(iqc.id, photo.kind, photo.uri);
      }
      const decided = await submitIqc(iqc.id);
      setDone(`${decided.iqc_number} — ${batch.internal_lot_code}: `
        + `${decided.verdict}`
        + (decided.quarantine_id ? t('iqc.doneQuarantine') : '')
        + (decided.draft_scar_prompt ? t('iqc.doneScar') : '')
        + (decided.verdict === 'ACCEPTED' ? t('iqc.doneAccepted') : ''));
      setBatch(null);
      load();
    } catch (e: any) {
      if (isNetworkError(e)) {
        try {
          const count = await queueIqcOffline(
            { ...payload, owner_id: user?.id ?? null,
              queued_at: Date.now() });
          setQueued(count);
          setDone(t('iqc.offlineDone',
            { lot: batch.internal_lot_code }));
          setBatch(null);
        } catch (storageError: any) {
          showAlert(t('iqc.couldNotQueue'),
            safeErrorMessage(storageError));
        }
      } else {
        showAlert(t('iqc.submitFailed'), safeErrorMessage(e));
      }
    } finally { setBusy(false); }
  };

  // Header count pill: neutral while loading (never a fake green
  // zero), amber above zero, green at zero. Theme tokens only.
  const pendingCount = pending?.length ?? null;
  const pendingPill = (
    <View accessible
      accessibilityLabel={pendingCount === null
        ? t('iqc.pendingLots')
        : t('offline.pendingCount', { count: pendingCount })}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 5,
        borderRadius: 999, borderWidth: 1, paddingHorizontal: 10,
        paddingVertical: 5, flexShrink: 0,
        backgroundColor: pendingCount === null ? C.surfaceMuted
          : pendingCount > 0 ? C.amberBg : C.okBg,
        borderColor: pendingCount === null ? C.border
          : pendingCount > 0 ? C.amber : C.ok }}>
      <View style={{ width: 6, height: 6, borderRadius: 3,
        backgroundColor: pendingCount === null ? C.muted
          : pendingCount > 0 ? C.amberDark : C.okDark }} />
      <Text style={{
        color: pendingCount === null ? C.muted
          : pendingCount > 0 ? C.amberDark : C.okDark,
        fontFamily: FONT.semibold, fontVariant: ['tabular-nums'],
        ...text(11.5, 15) }}>
        {t('offline.pendingCount',
          { count: pendingCount === null ? '—' : pendingCount })}
      </Text>
    </View>
  );
  // Amber Unapproved pill — the bracket tag cleanPartDisplayName
  // strips from the part name stays honestly flagged, never hidden.
  const unapprovedPill = (
    <View style={{ borderRadius: 999, borderWidth: 1, flexShrink: 0,
      borderColor: C.amber, backgroundColor: C.amberBg,
      paddingHorizontal: 7, paddingVertical: 2 }}>
      <Text maxFontSizeMultiplier={1.2} style={{ color: C.amberDark,
        fontFamily: FONT.semibold, fontWeight: '600',
        ...text(10, 14) }}>{t('partInfo.unapproved')}</Text>
    </View>
  );
  const pendingIqcPill = (
    <View style={{ borderRadius: 999, borderWidth: 1, flexShrink: 0,
      borderColor: C.amber, backgroundColor: C.amberBg,
      paddingHorizontal: 8, paddingVertical: 3 }}>
      <Text style={{ color: C.amberDark, fontFamily: FONT.mono,
        letterSpacing: 0.6, textTransform: 'uppercase',
        ...text(10, 14) }}>
        {t('status.PENDING') + ' IQC'}
      </Text>
    </View>
  );
  const chip = (label: string, tone: 'neutral' | 'amber' | 'ok' | 'ng',
                icon?: 'checkCircle' | 'alertTriangle') => (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4,
      maxWidth: '100%',
      borderRadius: 999, borderWidth: 1, paddingHorizontal: 8,
      paddingVertical: 3,
      backgroundColor: tone === 'amber' ? C.amberBg
        : tone === 'ok' ? C.okBg : tone === 'ng' ? C.ngBg
        : C.surfaceMuted,
      borderColor: tone === 'amber' ? C.amber
        : tone === 'ok' ? C.ok : tone === 'ng' ? C.ng : C.border }}>
      {icon ? <Icon name={icon} size={12}
        color={tone === 'ok' ? C.okDark
          : tone === 'ng' ? C.ngDark : C.amberDark} /> : null}
      <Text numberOfLines={1} style={{
        flexShrink: 1, minWidth: 0,
        color: tone === 'amber' ? C.amberDark
          : tone === 'ok' ? C.okDark : tone === 'ng' ? C.ngDark
          : C.muted,
        fontFamily: FONT.semibold, fontWeight: '600',
        fontVariant: ['tabular-nums'], ...text(11, 15) }}>
        {label}
      </Text>
    </View>
  );
  // Lot identity rows shared by the list card and the detail header:
  // row1 mono lot + PENDING IQC pill, row2 part + clean name
  // (+ Unapproved), row3 supplier.
  const lotIdentity = (b: MaterialBatch) => {
    const clean = cleanPartDisplayName(b.part_name);
    return (
      <>
        <View style={{ flexDirection: 'row', alignItems: 'center',
          gap: 8 }}>
          <Text numberOfLines={1} style={{ color: C.text, flex: 1,
            minWidth: 0, fontFamily: FONT.monoSemibold,
            fontVariant: ['tabular-nums'], ...text(15, 20) }}>
            {b.internal_lot_code}
          </Text>
          {pendingIqcPill}
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center',
          gap: 7, marginTop: 5 }}>
          <Text numberOfLines={1} style={{ color: C.text, flexShrink: 1,
            minWidth: 0,
            fontFamily: FONT.heading, fontWeight: '700',
            fontVariant: ['tabular-nums'], ...text(14.5, 19) }}>
            {b.part_number ?? '—'}
          </Text>
          {clean.name ? (
            <Text numberOfLines={1} style={{ color: C.muted, flex: 1,
              minWidth: 0, ...text(13, 17) }}>{clean.name}</Text>
          ) : null}
          {clean.isUnapproved ? unapprovedPill : null}
        </View>
        <Text numberOfLines={1} style={{ color: C.muted, marginTop: 3,
          ...text(12.5, 17) }}>
          {b.supplier_name ?? '—'}
        </Text>
      </>
    );
  };
  // Row4 chips: qty, inspection-mode priority, COA state (+ expiry).
  const lotChips = (b: MaterialBatch) => (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6,
      marginTop: 9 }}>
      {chip(`${b.qty_received} ${b.unit}`, 'neutral')}
      {chip(modeLabel(b.inspection_mode),
        b.inspection_mode === 'TIGHTENED' ? 'amber' : 'neutral')}
      {b.coa_present
        ? chip(t('iqc.coaAttached'), 'ok', 'checkCircle')
        : chip(t('iqc.coaMissing'), 'amber', 'alertTriangle')}
      {b.expired ? chip(t('iqc.expired'), 'ng', 'alertTriangle') : null}
    </View>
  );

  if (scanning) {
    return (
      <Screen>
        <ScreenHeader title={t('iqc.scanTitle')}
          subtitle={t('iqc.scanSubtitle')} />
        <Scanner hint={t('iqc.scannerHint')}
          manualLabel={t('iqc.scannerManualLabel')} onCode={onCode} />
        <View style={{ padding: S.md }}>
          <PrimaryButton title={t('iqc.cancelScan')}
            onPress={() => setScanning(false)} />
        </View>
      </Screen>
    );
  }

  return (
    <Screen>
      <ScreenHeader title={t('iqc.title')}
        subtitle={t('iqc.subtitle')} right={pendingPill} />
      <KeyboardAvoidingView style={{ flex: 1 }}
        behavior={keyboardBehavior(Platform.OS)}>
      <ScrollView keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        refreshControl={(
          <RefreshControl refreshing={refreshing}
            onRefresh={onRefresh} tintColor={C.muted} />
        )}
        contentContainerStyle={{
          padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
        }}>
        {!canInspectIqc(user) ? (
          <EmptyState icon="lock" title={t('iqc.notEnabled')}
            hint={t('iqc.notEnabledHint')} />
        ) : (
          <>
            {queued > 0 ? (
              <Card><Text style={{ color: C.text,
                fontFamily: FONT.semibold, fontWeight: '600',
                ...text(14, 19) }}>
                {t('iqc.queuedBanner', { count: queued })}
              </Text></Card>
            ) : null}
            {done ? (
              <Card><Text style={{ color: C.text,
                fontFamily: FONT.semibold, fontWeight: '600',
                ...text(15, 21) }}>{done}</Text></Card>
            ) : null}
            {loadError ? (
              <ErrorBox message={loadError} onRetry={load} />
            ) : null}

            {!batch ? (
              <>
                <PrimaryButton title={t('iqc.scanTitle')} icon="barcode"
                  onPress={() => setScanning(true)} />
                <SectionTitle>{t('iqc.pendingLots')}</SectionTitle>
                {pending === null && !loadError
                  ? <Skeleton height={120} /> : null}
                {pending !== null && pending.length === 0 ? (
                  <Card style={{ borderRadius: 16, padding: 16,
                    alignItems: 'center' }}>
                    <View style={{ width: 52, height: 52,
                      borderRadius: 14, backgroundColor: C.okBg,
                      borderWidth: 1, borderColor: C.ok,
                      alignItems: 'center',
                      justifyContent: 'center' }}>
                      <Icon name="checkCircle" size={26}
                        color={C.okDark} />
                    </View>
                    <Text style={{ color: C.text, marginTop: 12,
                      textAlign: 'center', fontFamily: FONT.heading,
                      fontWeight: '700',
                      ...text(17, 22) }}>{t('iqc.allCaughtUp')}</Text>
                    <Text style={{ color: C.muted, marginTop: 5,
                      textAlign: 'center',
                      ...text(13, 18) }}>{t('iqc.noLotsHint')}</Text>
                    <View style={{ marginTop: 16, alignSelf: 'stretch' }}>
                      <GhostButton title={t('iqc.refresh')} icon="sync"
                        onPress={onRefresh} />
                    </View>
                    <View style={{ flexDirection: 'row', gap: 8,
                      alignItems: 'flex-start', marginTop: 14,
                      alignSelf: 'stretch', borderRadius: 12,
                      borderWidth: 1, borderColor: C.border,
                      backgroundColor: C.surfaceMuted,
                      paddingHorizontal: 11, paddingVertical: 9 }}>
                      <Icon name="info" size={15} color={C.muted} />
                      <Text style={{ flex: 1, minWidth: 0,
                        color: C.muted, ...text(12, 16) }}>
                        {t('iqc.fourEyesNote')}
                      </Text>
                    </View>
                  </Card>
                ) : (pending ?? []).map((b) => {
                  const ownLot = !!b.received_by
                    && b.received_by === user?.id;
                  return (
                  <Card key={b.id}
                    accessibilityLabel={ownLot
                      ? t('iqc.ownReceivedLot')
                      : t('iqc.inspectLotA11y',
                        { lot: b.internal_lot_code })}
                    onPress={ownLot ? undefined
                      : () => pickBatch(b)}>
                    {lotIdentity(b)}
                    {lotChips(b)}
                    <View style={{ flexDirection: 'row',
                      alignItems: 'center', justifyContent: 'flex-end',
                      gap: 8, marginTop: 11, paddingTop: 10,
                      borderTopWidth: 1, borderTopColor: C.border }}>
                      <Text style={{ color: C.text,
                        fontFamily: FONT.semibold, fontWeight: '600',
                        ...text(13.5, 18) }}>
                        {ownLot ? t('iqc.ownReceivedLot')
                          : t('changeover.start') + ' IQC'}
                      </Text>
                      <View style={{ width: 28, height: 28,
                        borderRadius: 14, backgroundColor: C.lime,
                        alignItems: 'center', justifyContent: 'center' }}>
                        <Icon name="arrowRight" size={15}
                          color={C.onPrimary} />
                      </View>
                    </View>
                  </Card>
                  );
                })}
              </>
            ) : (
              <>
                <Card>
                  {lotIdentity(batch)}
                  <Text style={{ color: C.muted, marginTop: 3,
                    ...text(12.5, 17) }}>
                    {t('iqc.supplierBatchLine',
                      { batch: batch.supplier_batch_no })}
                    {batch.expiry_date
                      ? ` · ${t('iqc.expiryLine',
                          { date: batch.expiry_date })}` : ''}
                  </Text>
                  {lotChips(batch)}
                  <Pressable accessibilityRole="button"
                    accessibilityLabel={t('iqc.chooseDifferent')}
                    onPress={() => setBatch(null)}
                    style={{ minHeight: 48, justifyContent: 'center' }}>
                    <Text style={{ color: C.text,
                      fontFamily: FONT.semibold, fontWeight: '600',
                      ...text(14, 18) }}>{t('iqc.chooseDifferent')}</Text>
                  </Pressable>
                </Card>

                <Card>
                  <SectionTitle>{t('iqc.sampleQtys')}</SectionTitle>
                  {(['sample', 'inspected', 'rejected'] as const)
                    .map((k) => (
                      <Field key={k}
                        label={t(k === 'sample' ? 'iqc.sampleQty'
                          : k === 'inspected' ? 'iqc.inspectedQty'
                          : 'iqc.rejectedQty', { unit: batch.unit })}
                        value={qtys[k]} keyboardType="decimal-pad"
                        onChangeText={(v: string) =>
                          setQtys({ ...qtys, [k]: v })} />
                    ))}
                </Card>

                <Card>
                  <SectionTitle>{t('checklist.title')}</SectionTitle>
                  {rows.map((r, idx) => {
                    const set = (patch: Partial<IqcResultRow>) =>
                      setRows(rows.map((x, i) =>
                        i === idx ? { ...x, ...patch } : x));
                    return (
                      <View key={idx} style={{ marginBottom: 14 }}>
                        <Text style={{ color: C.text,
                          fontFamily: FONT.semibold,
                          fontWeight: '600', ...text(14, 18) }}>
                          {checkLabel(r.check_label)}
                          {r.is_mandatory ? ' *' : ''}
                        </Text>
                        <View style={{ flexDirection: 'row', gap: 8,
                          marginVertical: 6 }}>
                          {(['OK', 'NG', 'NA'] as const).map((v) => (
                            <Pressable key={v}
                              accessibilityRole="button"
                              accessibilityLabel={`${checkLabel(r.check_label)} ${v}`}
                              accessibilityState={{
                                selected: r.verdict === v }}
                              onPress={() => set({ verdict: v })}
                              style={{ minHeight: 48, flex: 1,
                                alignItems: 'center',
                                justifyContent: 'center',
                                borderRadius: 10, borderWidth: 1,
                                borderColor: C.border,
                                backgroundColor: r.verdict === v
                                  ? (v === 'OK' ? C.ok
                                    : v === 'NG' ? C.ng
                                      : C.surfaceMuted)
                                  : C.card }}>
                              <Text style={{
                                color: r.verdict === v && v !== 'NA'
                                  ? C.white : C.text,
                                fontFamily: FONT.heading,
                                fontWeight: '700', ...text(15, 19) }}>
                                {v}</Text>
                            </Pressable>
                          ))}
                        </View>
                        <View style={{ flexDirection: 'row', gap: 8 }}>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.specMin')}
                              keyboardType="numbers-and-punctuation"
                              value={numericTexts[`${idx}:spec_min`]
                                ?? r.spec_min?.toString() ?? ''}
                              onChangeText={(v: string) => {
                                setNumericTexts((prev) => ({
                                  ...prev, [`${idx}:spec_min`]: v }));
                                set({ spec_min: num(v) });
                              }} />
                          </View>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.specMax')}
                              keyboardType="numbers-and-punctuation"
                              value={numericTexts[`${idx}:spec_max`]
                                ?? r.spec_max?.toString() ?? ''}
                              onChangeText={(v: string) => {
                                setNumericTexts((prev) => ({
                                  ...prev, [`${idx}:spec_max`]: v }));
                                set({ spec_max: num(v) });
                              }} />
                          </View>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.measured')}
                              keyboardType="numbers-and-punctuation"
                              value={numericTexts[`${idx}:measured`]
                                ?? r.measured_value?.toString() ?? ''}
                              onChangeText={(v: string) => {
                                setNumericTexts((prev) => ({
                                  ...prev, [`${idx}:measured`]: v }));
                                set({ measured_value: num(v) });
                              }} />
                          </View>
                        </View>
                      </View>
                    );
                  })}
                  <Text style={{ color: C.muted, ...text(12, 16) }}>
                    {t('iqc.specNote')}
                  </Text>
                </Card>

                <Card>
                  <SectionTitle>{t('iqc.evidencePhotos')}</SectionTitle>
                  <View style={{ flexDirection: 'row', gap: 8,
                    flexWrap: 'wrap', marginBottom: 8 }}>
                    {(['PACKAGING', 'LABEL', 'COA', 'DEFECT',
                      'SAMPLE'] as IqcPhotoKind[]).map((k) => (
                      <Pressable key={k} accessibilityRole="button"
                        accessibilityLabel={t('iqc.photoKindA11y', { kind: kindLabel(k) })}
                        accessibilityState={{
                          selected: photoKind === k }}
                        onPress={() => setPhotoKind(k)}
                        style={{ minHeight: 48, paddingHorizontal: 12,
                          justifyContent: 'center', borderRadius: 10,
                          borderWidth: 1, borderColor: C.border,
                          backgroundColor: photoKind === k
                            ? C.surfaceMuted : C.card }}>
                        <Text style={{ color: C.text,
                          fontFamily: FONT.semibold,
                          fontWeight: '600', ...text(13, 17) }}>
                          {kindLabel(k)}</Text>
                      </Pressable>
                    ))}
                  </View>
                  <PrimaryButton title={t('iqc.addPhoto', { kind: kindLabel(photoKind) })}
                    icon="camera" onPress={addPhoto} />
                  {photos.map((p, i) => (
                    <Text key={i} style={{ color: C.muted,
                      marginTop: 6, ...text(13, 17) }}>
                      {t('iqc.photoAttached', { kind: kindLabel(p.kind) })}
                    </Text>
                  ))}
                </Card>

                <Card>
                  <Text style={{ color: C.text,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(16, 20) }}>
                    {t('iqc.expectedVerdict', { verdict: preview ?? '' })}
                  </Text>
                  <Text style={{ color: C.muted, ...text(12, 16) }}>
                    {t('iqc.verdictNote')}
                  </Text>
                </Card>
                <PrimaryButton title={t('iqc.submitVerdict')}
                  icon="check" loading={busy} onPress={submit}
                  disabled={!iqcQtysValid(qtys, batch.qty_received,
                    batch.inspection_mode)} />
              </>
            )}
          </>
        )}
      </ScrollView>
      </KeyboardAvoidingView>
    </Screen>
  );
}
