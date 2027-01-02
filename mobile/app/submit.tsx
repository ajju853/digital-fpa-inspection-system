/** Screen 20 — Submit confirmation: Idempotency-Key, 422 missing[], offline queue.
 * Obsidian & Acid-Lime: lime send squircle, Lock & Submit, dark detail
 * card with real counts, lime Submit, outline back. */
import React, { useRef, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { hardMissingItems } from '../src/lib/completeness';
import { safeErrorMessage } from '../src/lib/validate';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { blockerAction } from '../src/lib/submitBlocker';
import { goBackOrHome } from '../src/lib/navigation';
import type { Translator } from '../src/i18n';
/** Localized barcode title by canonical barcode type. */
const barcodeTitle = (t: Translator, type: string): string =>
  t(type === 'EXTERNAL' ? 'flow.barcodeType.EXTERNAL'
    : type === 'BIN_CARD' ? 'flow.barcodeType.BIN_CARD' : 'flow.barcodeType.INTERNAL');
const barcodeTitleLower = (t: Translator, type: string): string =>
  t(type === 'EXTERNAL' ? 'flow.barcodeTypeLower.EXTERNAL'
    : type === 'BIN_CARD' ? 'flow.barcodeTypeLower.BIN_CARD' : 'flow.barcodeTypeLower.INTERNAL');

/** Localized display for a canonical missingItems() string (the English
 * original stays the submit-gate/filter key; unknown strings pass through). */
const localizeMissing = (t: Translator, m: string): string => {
  const barcodeTitle = (title: string): string =>
    title === 'External barcode' ? t('flow.barcodeType.EXTERNAL')
      : title === 'Bin card barcode' ? t('flow.barcodeType.BIN_CARD')
      : t('flow.barcodeType.INTERNAL');
  let g: RegExpMatchArray | null;
  if (m === 'No active inspection') return t('checklist.noActive');
  if (m === 'Machine not selected') return t('flow.missing.machineNotSelected');
  if (m === 'Part / revision not selected') return t('flow.missing.partRevisionNotSelected');
  if (m === 'Batch / lot missing') return t('flow.missing.batchLotMissing');
  if (m === 'Batch / lot has invalid characters') return t('flow.validation.batchLotInvalidChars');
  if ((g = m.match(/^(Internal barcode|External barcode|Bin card barcode) missing$/)))
    return t('flow.missing.barcodeMissing', { title: barcodeTitle(g[1]) });
  if ((g = m.match(/^(Internal barcode|External barcode|Bin card barcode) is invalid — re-scan$/)))
    return t('flow.missing.barcodeInvalid', { title: barcodeTitle(g[1]) });
  if ((g = m.match(/^(Internal barcode|External barcode|Bin card barcode): manual-entry reason required$/)))
    return t('flow.missing.manualReasonRequired', { title: barcodeTitle(g[1]) });
  if ((g = m.match(/^(\d+) required checkpoint\(s\) not marked$/)))
    return t('flow.missing.requiredNotMarked', { count: g[1] });
  if ((g = m.match(/^Calibrated gauge required for checkpoint\(s\): (.+) \(select\/scan in checkpoint detail\)$/)))
    return t('flow.missing.gaugeRequired', { codes: g[1] });
  if ((g = m.match(/^(\d+) NG checkpoint\(s\) need remarks$/)))
    return t('flow.missing.ngRemarks', { count: g[1] });
  if ((g = m.match(/^Photo required for checkpoint\(s\): (.+?) (?:\(capture in checkpoint detail\)|photo not uploaded yet \(reconnect to upload\))$/)))
    return t('flow.missing.photoRequired', { codes: g[1] });
  if ((g = m.match(/^NG defect photo required for checkpoint\(s\): (.+) \(open checkpoint detail and capture\)$/)))
    return t('flow.missing.ngPhotoRequired', { codes: g[1] });
  if ((g = m.match(/^(Internal barcode|External barcode|Bin card barcode) photo missing \(capture barcode label photo\)$/)))
    return t('flow.missing.barcodePhotoMissing', { title: barcodeTitle(g[1]) });
  if ((g = m.match(/^(Internal barcode|External barcode|Bin card barcode) photo not uploaded yet \(reconnect to upload\)$/)))
    return t('flow.missing.barcodePhotoNotUploaded', { title: barcodeTitle(g[1]) });
  if (m === 'Surface grade not selected') return t('flow.missing.gradeNotSelected');
  if (m === 'No evidence photo captured') return t('flow.missing.noEvidencePhoto');
  if (m === 'Not created on server yet (offline)') return t('flow.missing.notCreatedServer');
  return m;
};


export default function Submit() {
  const { draft, queueSubmit, submitDraft, t } = useApp(); const router = useRouter(); const [busy, setBusy] = useState(false);
  const submittingRef = useRef(false); // synchronous double-tap guard (busy state lags a tick)
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  // Items sync itself resolves (server creation, photo uploads) are not
  // "missing" — the complete sync sequence handles them before submit.
  const missing = hardMissingItems(draft);
  const ng = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG');
  const okCount = draft.checkpoints.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'OK').length;
  // Unmarked checkpoints are pending — never claim "All OK" while any
  // checkpoint has no verdict (0 OK · 0 NG is not all-OK).
  const pendingCount = draft.checkpoints.length - okCount - ng.length;
  const confirmSubmit = () => {
    const photoSteps = barcodePhotoStatus(draft.photoUris);
    const photoMissing = photoSteps.filter((s) => !s.present);
    if (photoMissing.length) return showAlert(t('submit.barcodePhotosRequired'),
      t('submit.barcodePhotosRequiredBody', { titles: photoMissing.map((x) => barcodeTitle(t, x.barcodeType)).join(', ') }),
      [{ text: t('submit.captureNow'), onPress: () => router.push('/barcode-photos') }, { text: t('common.cancel'), style: 'cancel' }]);
    // Captured-but-not-uploaded barcode photos no longer block: the sync
    // sequence uploads them before submitting (online now, or queued
    // offline). Only never-captured photos block above.
    // Hard gate (completeness.ts): missing items sync cannot resolve
    // must never offer a "submit anyway" bypass — the server 422s an
    // incomplete submit. The footer Submit is already disabled while
    // blocked; this keeps confirmSubmit itself bypass-free if it is
    // ever reached with blockers present.
    if (missing.length) showAlert(t('submit.stillMissing'),
      t('submit.stillMissingBody', { items: missing.map((m) => localizeMissing(t, m)).join('\n') }),
      [{ text: t('submit.goBackComplete'), style: 'cancel' }]);
    else doSubmit();
  };
  const doSubmit = async () => {
    if (submittingRef.current) return;
    submittingRef.current = true; setBusy(true);
    try {
      // Same complete sequence as offline sync: create (if offline-created)
      // → checkpoints → barcodes → grade → photos → submit. Server alone
      // decides APPROVED / REJECTED / UNDER REVIEW.
      const res = await submitDraft(draft);
      // NG list travels in params: submitDraft already removed the
      // draft from the store, so the rejection screen cannot read it
      // back from `draft` (it rendered an empty NG list). Bounded
      // one line per NG checkpoint; rejection re-bounds on read.
      const ngParam = ng.map((c) => {
        const remark = draft.results[c.checkpoint_id]?.remark?.trim();
        return `${c.code} — ${c.label}${remark ? `: “${remark}”` : ''}`.slice(0, 240);
      }).join('\n');
      const params = { number: res.inspectionNumber || '', status: res.serverStatus || '', reasons: (res.statusReasons ?? []).map((r: any) => (typeof r === 'string' ? r : r.message || r.code || '')).join('\n'), ng: ngParam,
        // Phase 2 containment prefill: rejected lot identity travels
        // to rejection.tsx -> containment.tsx (bounded on read).
        inspectionId: res.draft?.serverId || draft.serverId || draft.clientInspectionId || '',
        machineId: draft.machine?.id || '', machineCode: draft.machine?.code || '',
        partId: draft.part?.id || '', partNumber: draft.part?.part_number || '',
        partRevisionId: draft.revision?.id || '', batchLot: draft.batchLot || '' };
      if ((res.serverStatus || '').toUpperCase() === 'REJECTED') router.replace({ pathname: '/rejection', params });
      else router.replace({ pathname: '/success', params });
    } catch (e: any) {
      if (isNetworkError(e)) {
        queueSubmit(draft);
        showAlert(t('submit.queuedTitle'), t('submit.queuedBody'), [
          { text: t('submit.viewSyncQueue'), onPress: () => router.replace('/offline-drafts') }]);
      } else if (e?.status === 409) {
        showAlert(t('submit.syncConflict'), t('submit.syncConflictBody', { message: safeErrorMessage(e) }),
          [{ text: t('submit.viewOfflineDrafts'), onPress: () => router.replace('/offline-drafts') }, { text: 'OK', style: 'cancel' }]);
      } else if (e?.status === 422) {
        const miss: string[] = e.details?.missing ?? [];
        showAlert(t('submit.incompleteTitle'), miss.length ? t('submit.incompleteBody', { items: miss.map((m) => localizeMissing(t, m)).join('\n• ') }) : safeErrorMessage(e));
      } else showAlert(t('submit.submitFailed'), safeErrorMessage(e));
    } finally { submittingRef.current = false; setBusy(false); }
  };
  const photoMissing = barcodePhotoStatus(draft.photoUris).filter((s) => !s.present);
  const blockedReason = photoMissing.length
    ? t('submit.blockedCapture', { titles: photoMissing.map((x) => barcodeTitleLower(t, x.barcodeType)).join(', ') })
    : missing.length ? t('submit.stillMissingReason', { items: missing.map((m) => localizeMissing(t, m)).join(' · ') }) : '';
  // Never a dead end: the footer leads with the direct fix for the
  // first blocker instead of only a disabled Submit.
  const fix = blockerAction(photoMissing.map((x) => x.title), missing);
  const fixTitle = !fix ? '' : fix.route === '/barcode-photos' ? t('submit.fixCaptureBarcodePhotos')
    : fix.route === '/grades' ? t('grades.selectGradeTitle')
    : fix.route === '/checklist' ? t('submit.fixCompleteChecklist')
    : fix.route === '/barcode-verify' ? t('submit.fixBarcodes')
    : fix.route === '/camera' ? t('submit.fixCaptureEvidence')
    : fix.route === '/machines' ? t('submit.fixSelectMachine')
    : fix.route === '/part-info' ? t('submit.fixCompletePartInfo')
    : t('submit.backToSummary');
  const detailRow = (k: string, v: string) => (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.md, paddingVertical: 8 }}>
      <Text style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{k}</Text>
      <Text style={{ color: C.text, fontSize: 14, fontFamily: FONT.heading, fontWeight: '700', flex: 1, textAlign: 'right', lineHeight: 19, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{v}</Text>
    </View>);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 32, alignItems: 'center' }}>
      <IconTile name="send" size={68} iconSize={32} radius={18} bg={C.surfaceMuted} color={C.text} />
      <Text style={{ color: C.text, fontSize: 28, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, lineHeight: 37, marginTop: S.md, textAlign: 'center' }}>{t('submit.lockSubmit')}</Text>
      <Text style={{ color: C.muted, marginTop: 6, lineHeight: 21, textAlign: 'center' }}>{t('submit.lockNote')}</Text>
      <Card style={{ marginTop: S.lg, alignSelf: 'stretch' }}>
        {detailRow(t('summary.machine'), draft.machine?.name || '—')}
        {detailRow(t('submit.partLot'), t('submit.partLotValue', { part: draft.part?.part_number || '—', lot: draft.batchLot || '—' }))}
        {detailRow(t('summary.checkpoints'), t('submit.checkpointsValue', { ok: okCount, ng: ng.length, pending: pendingCount ? t('submit.pendingSuffix', { count: pendingCount }) : '' }))}
        {detailRow(t('submit.evidence'), t('submit.evidenceValue', { barcodes: draft.barcodes.length, photos: draft.photoUris.length }))}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 8, borderTopWidth: 1, borderTopColor: C.border, paddingTop: 12 }}>
          <Icon name={ng.length ? 'xCircle' : pendingCount ? 'clock' : 'checkCircle'} size={18} color={ng.length ? C.ng : pendingCount ? C.amberDark : C.ok} />
          <Text style={{ color: ng.length ? C.ngDark : pendingCount ? C.amberDark : C.okDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{ng.length ? t('submit.ngLikely', { count: ng.length }) : pendingCount ? t('submit.notMarked', { count: pendingCount }) : t('submit.allOk')}</Text>
        </View>
      </Card>
      {missing.length ? <Card style={{ marginTop: S.md, alignSelf: 'stretch', borderColor: C.amber, backgroundColor: C.amberBg }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="alertTriangle" size={19} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>{t('submit.stillMissing')}</Text></View>
        {missing.map((m) => <Text key={m} style={{ color: C.amberDark, marginTop: 6, lineHeight: 19 }}>• {localizeMissing(t, m)}</Text>)}
      </Card> : null}
    </ScrollView>
    {/* Sticky footer: submit action + blocked reason always visible. */}
    <StickyFooter>
      {blockedReason ? (
        <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13, lineHeight: 18, marginBottom: 8 }}>{blockedReason}</Text>
      ) : null}
      <View style={{ gap: S.sm }}>
        {blockedReason && fix ? <PrimaryButton title={fixTitle} icon={fix.icon as any} onPress={() => router.push(fix.route as any)} /> : null}
        <PrimaryButton title={t('submit.submitNow')} icon="send" onPress={confirmSubmit} loading={busy} disabled={!!blockedReason} />
        <GhostButton title={t('submit.backToSummary')} icon="arrowLeft" onPress={() => goBackOrHome(router, '/summary')} />
      </View>
    </StickyFooter>
    </Screen>
  );
}
