/** Incoming Inspection (IQC) — SQM Phase 2 stack route (5 tabs kept).
 * Scan lot QR (MAT-YYYY-XXXX) or pick a pending lot -> checklist
 * (OK/NG/NA + numeric spec) -> packaging/COA/defect photos ->
 * submit. Receiver != inspector (backend 403, audited); Store/Admin
 * cannot inspect. No connection at submit: the whole submission is
 * queued on-device (encrypted) and replayed idempotently. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto } from '../src/lib/photoCompress';
import { useApp } from '../src/lib/store';
import { canInspectIqc } from '../src/lib/roles';
import { isNetworkError } from '../src/lib/api';
import {
  Card, EmptyState, ErrorBox, Field, PrimaryButton, Screen,
  ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Scanner } from '../src/components/scanner';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import type { TranslationKey } from '../src/i18n';
import {
  DEFAULT_IQC_CHECKS, createIqc,
  fetchBatchByLotCode, fetchPendingBatches, flushIqcQueue,
  loadIqcQueue, parseLotCode, previewVerdict, putIqcResults,
  queueIqcOffline, submitIqc, uploadIqcPhoto,
  type IqcPhotoKind, type IqcResultRow, type MaterialBatch,
} from '../src/lib/sqm';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
const num = (v: string): number | null => {
  const n = Number(v);
  return v.trim() === '' || Number.isNaN(n) ? null : n;
};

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
  const modeLabel = (m: string) =>
    t(`iqc.mode.${m}` as TranslationKey);
  const kindLabel = (k: string) =>
    t(`iqc.photoKind.${k}` as TranslationKey);
  const insets = useSafeAreaInsets();
  const [pending, setPending] = useState<MaterialBatch[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [batch, setBatch] = useState<MaterialBatch | null>(null);
  const [rows, setRows] = useState<IqcResultRow[]>(DEFAULT_IQC_CHECKS);
  const [qtys, setQtys] = useState({ sample: '10', inspected: '10',
                                     rejected: '0' });
  const [photos, setPhotos] = useState<
    { kind: IqcPhotoKind; uri: string }[]>([]);
  const [photoKind, setPhotoKind] =
    useState<IqcPhotoKind>('PACKAGING');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);

  const load = useCallback(async () => {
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
  }, [user?.id, t]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickBatch = (b: MaterialBatch) => {
    setBatch(b); setDone(null); setPhotos([]);
    setRows(DEFAULT_IQC_CHECKS);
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
      } else if (found.iqc_status !== 'PENDING_IQC') {
        showAlert(t('iqc.lotDecided'),
          t('iqc.lotDecidedBody', { lot, status: found.iqc_status }));
      } else pickBatch(found);
    } catch (e: any) {
      showAlert(t('iqc.couldNotLoadLot'), safeErrorMessage(e));
    }
  }, [t]);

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
    photoCount: photos.length,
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
        subtitle={t('iqc.subtitle')} />
      <ScrollView contentContainerStyle={{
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
                  <EmptyState icon="clipboard"
                    title={t('iqc.noLots')}
                    hint={t('iqc.noLotsHint')} />
                ) : (pending ?? []).map((b) => (
                  <Card key={b.id}
                    accessibilityLabel={t('iqc.inspectLotA11y',
                      { lot: b.internal_lot_code })}
                    onPress={() => pickBatch(b)}>
                    <Text style={{ color: C.text,
                      fontFamily: FONT.heading, fontWeight: '700',
                      ...text(16, 20) }}>
                      {b.internal_lot_code} · {b.part_number}
                    </Text>
                    <Text style={{ color: C.muted, ...text(13, 17) }}>
                      {b.part_name} · {b.supplier_name ?? ''}
                      {' '}· {b.qty_received} {b.unit}
                      {' '}· {modeLabel(b.inspection_mode)}
                      {b.coa_present ? ` · ${t('iqc.coaAttached')}`
                        : ` · ${t('iqc.coaMissing')}`}
                      {b.expired ? ` · ${t('iqc.expired')}` : ''}
                    </Text>
                  </Card>
                ))}
              </>
            ) : (
              <>
                <Card>
                  <Text style={{ color: C.text,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(17, 21) }}>
                    {batch.internal_lot_code} · {batch.part_number}
                  </Text>
                  <Text style={{ color: C.muted, ...text(13, 18) }}>
                    {batch.part_name} · {batch.supplier_name ?? ''}
                    {' '}· {t('iqc.supplierBatchLine',
                      { batch: batch.supplier_batch_no })}
                    {' '}· {batch.qty_received} {batch.unit}
                    {' '}· {modeLabel(batch.inspection_mode)}
                    {' '}· {batch.coa_present ? t('iqc.coaAttached')
                      : t('iqc.coaMissing')}
                    {batch.expiry_date
                      ? ` · ${t('iqc.expiryLine',
                          { date: batch.expiry_date })}` : ''}
                  </Text>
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
                                  ? '#fff' : C.text,
                                fontFamily: FONT.heading,
                                fontWeight: '700', ...text(15, 19) }}>
                                {v}</Text>
                            </Pressable>
                          ))}
                        </View>
                        <View style={{ flexDirection: 'row', gap: 8 }}>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.specMin')}
                              keyboardType="decimal-pad"
                              value={r.spec_min?.toString() ?? ''}
                              onChangeText={(v: string) =>
                                set({ spec_min: num(v) })} />
                          </View>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.specMax')}
                              keyboardType="decimal-pad"
                              value={r.spec_max?.toString() ?? ''}
                              onChangeText={(v: string) =>
                                set({ spec_max: num(v) })} />
                          </View>
                          <View style={{ flex: 1 }}>
                            <Field label={t('iqc.measured')}
                              keyboardType="decimal-pad"
                              value={r.measured_value?.toString()
                                ?? ''}
                              onChangeText={(v: string) =>
                                set({ measured_value: num(v) })} />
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
                  icon="check" loading={busy} onPress={submit} />
              </>
            )}
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
