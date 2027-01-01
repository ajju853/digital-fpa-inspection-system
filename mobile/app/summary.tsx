/** Screen 19 — Inspection summary with missing-items list.
 * Obsidian & Acid-Lime: lime stats hero (real counts + ready progress),
 * collapsible missing summary, grouped checklist card with Done/Fix ›
 * pills (incomplete rows tap straight to their screen), sticky submit. */
import React, { useEffect, useMemo, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Inspection } from '../src/lib/types';
import { Card, EmptyState, PrimaryButton, Screen, StatusPill, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { hardMissingItems, missingItems } from '../src/lib/completeness';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { cleanMachineDisplayName } from '../src/lib/machines';
import { formatRevisionLabel } from '../src/lib/parts';
import { validateBatchLot } from '../src/lib/validate';
import type { Translator } from '../src/i18n';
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


// Hero text is C.onPrimary (on lime); checklist card follows the live theme.

type ChecklistItem = {
  id: string; label: string; value: string; done: boolean;
  /** Route an incomplete row taps to (Fix ›). */
  href?: string;
  /** Server-generated value (Inspection no.) — neutral Auto pill, never
   * an amber user action, and excluded from the ready count. */
  auto?: boolean;
};

export default function Summary() {
  const { draft, t } = useApp(); const router = useRouter();
  const [server, setServer] = useState<Inspection | null>(null);
  const [missingOpen, setMissingOpen] = useState(false);
  useEffect(() => { if (draft?.serverId) api<Inspection>(`/inspections/${draft.serverId}`).then(setServer).catch(() => {}); }, [draft?.serverId]);
  // All derived state memoised on draft/server: toggling the missing
  // details (or any local state) no longer re-runs missingItems and
  // the checkpoint/photo scans. Submit blockers are unchanged.
  const derived = useMemo(() => {
    if (!draft) return null;
    let ok = 0; let ng = 0;
    for (const c of draft.checkpoints) {
      const v = draft.results[c.checkpoint_id]?.result_value;
      if (v === 'OK') ok += 1; else if (v === 'NG') ng += 1;
    }
    const pending = draft.checkpoints.length - ok - ng;
    // 0 checkpoints loaded is NOT done — pending === 0 alone marked an
    // empty 0/0/0 draft green Done.
    const hasCheckpoints = draft.checkpoints.length > 0;
    const missing = missingItems(draft);
    // Only items that actually block submit disable the button. Sync itself
    // resolves server creation / photo uploads (same filter as submit.tsx),
    // so a complete-but-offline draft can still reach Review & submit and
    // queue. Everything else missing => button greyed/disabled.
    const submitBlockers = hardMissingItems(draft);
    const bcPhotos = barcodePhotoStatus(draft.photoUris);
    const cleanMachine = cleanMachineDisplayName(draft.machine?.name);
    const machineLabel = draft.machine
      ? [draft.machine.code, cleanMachine.name].filter(Boolean).join(' · ') || t('summary.machine')
      : '—';
    const revisionLabel = formatRevisionLabel(draft.revision?.revision_code);
    const uploadedPhotos = draft.photoUris.filter((p) => p.serverPhotoId).length;
    const checklist: ChecklistItem[] = [
      { id: 'machine', label: t('summary.machine'), value: machineLabel, done: !!draft.machine },
      { id: 'part', label: t('summary.part'), value: draft.part ? [draft.part.part_number, revisionLabel].filter(Boolean).join(' · ') : '—', done: !!draft.part },
      { id: 'batchLot', label: t('summary.batchLot'), value: draft.batchLot || t('summary.notEntered'), done: validateBatchLot(draft.batchLot ?? '').ok, href: '/part-info' },
      { id: 'barcodes', label: t('summary.barcodes'), value: t('summary.capturedCount', { count: draft.barcodes.length }), done: draft.barcodes.length >= 3, href: '/barcode/1' },
      { id: 'barcodePhotos', label: t('summary.barcodePhotos'), value: t('summary.barcodePhotosValue', { present: bcPhotos.filter((x) => x.present).length, uploaded: bcPhotos.filter((x) => x.uploaded).length }), done: bcPhotos.every((x) => x.present), href: '/barcode-photos' },
      { id: 'checkpoints', label: t('summary.checkpoints'), value: hasCheckpoints ? t('summary.checkpointsValue', { ok, ng, pending }) : t('summary.noCheckpointsLoaded'), done: hasCheckpoints && pending === 0, href: '/checklist' },
      { id: 'surfaceGrade', label: t('summary.surfaceGrade'), value: draft.gradeId ? t('summary.selected') : t('summary.notSelected'), done: !!draft.gradeId, href: '/grades' },
      { id: 'evidencePhotos', label: t('summary.evidencePhotos'), value: t('summary.attached', { count: draft.photoUris.length, uploaded: uploadedPhotos ? t('summary.uploadedSuffix', { count: uploadedPhotos }) : '' }), done: draft.photoUris.length > 0, href: '/camera' },
      { id: 'inspectionNo', label: t('summary.inspectionNo'), value: server?.inspection_number || t('summary.assignedOnSubmit'), done: !!server?.inspection_number, auto: !server?.inspection_number },
    ];
    // Ready progress excludes the server-generated Inspection no. row.
    const requiredItems = checklist.filter((item) => item.id !== 'inspectionNo');
    return {
      ok, ng, pending, missing, submitBlockers,
      submitBlocked: submitBlockers.length > 0,
      machineLabel, checklist,
      readyCount: requiredItems.filter((item) => item.done).length,
      requiredCount: requiredItems.length,
    };
  }, [draft, server, t]);
  if (!draft || !derived) return <Screen><EmptyState icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const { ok, ng, pending, missing, submitBlockers, submitBlocked, machineLabel, checklist, readyCount, requiredCount } = derived;
  const stat = (label: string, value: number) => (
    <View accessible accessibilityLabel={`${label}: ${value}`} style={{ flex: 1 }}>
      <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>{value}</Text>
      <Text style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', opacity: 0.75 }}>{label}</Text>
    </View>);
  const pill = (item: ChecklistItem) => (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: item.auto ? C.slateBg : item.done ? C.okBg : C.amberBg, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 5, marginTop: 2 }}>
      {item.done && !item.auto ? <Icon name="check" size={12} color={C.okDark} /> : null}
      <Text style={{ color: item.auto ? C.slate : item.done ? C.okDark : C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>
        {item.auto ? t('summary.auto') : item.done ? t('common.done') : t('summary.fix')}
      </Text>
    </View>);
  return (
    <Screen>
      <ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 24 }}>
        {/* Lime stats hero — real checkpoint counts from the draft. */}
        <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.sm }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>{t('summary.readyCheck')}</Text>
              <Text style={{ color: C.onPrimary, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 24, marginTop: 4 }} numberOfLines={1} ellipsizeMode="tail">
                {draft.machine ? machineLabel : t('summary.machine')}
              </Text>
            </View>
            <StatusPill status={draft.queuedSubmit ? 'QUEUED' : server?.status || 'DRAFT'} />
          </View>
          <View style={{ flexDirection: 'row', gap: S.md, marginTop: S.md }}>
            {stat(t('summary.okPassed'), ok)}{stat(t('summary.ngFound'), ng)}{stat(t('status.PENDING'), pending)}
          </View>
          {/* Ready progress — required rows done, Inspection no. excluded. */}
          <View accessible accessibilityLabel={t('summary.readyA11y', { ready: readyCount, required: requiredCount })}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 12 }}>
            <View style={{ flex: 1, height: 5, borderRadius: 999, backgroundColor: 'rgba(18,20,18,0.14)', overflow: 'hidden' }}>
              <View style={{ width: `${requiredCount ? Math.round((readyCount / requiredCount) * 100) : 0}%`, height: '100%', borderRadius: 999, backgroundColor: '#121412' }} />
            </View>
            <Text style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'] }}>{t('summary.readyCount', { ready: readyCount, required: requiredCount })}</Text>
          </View>
        </View>
        {draft.queuedSubmit ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 12, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, padding: S.md }}><Icon name="clock" size={17} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{t('summary.queuedNote')}</Text></View> : null}
        {/* Collapsible missing summary — one bar, exact bullets on tap. */}
        {missing.length ? (
          <View style={{ marginTop: 12, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, paddingHorizontal: S.md, paddingVertical: 10 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Icon name="alertTriangle" size={18} color={C.amberDark} />
              <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 19 }}>
                {submitBlocked
                  ? t(submitBlockers.length === 1 ? 'summary.itemsMissingOne' : 'summary.itemsMissingMany', { count: submitBlockers.length })
                  : t('summary.waitingSync')}
                {!draft.serverId || draft.queuedSubmit ? t('summary.offlineSuffix') : ''}
              </Text>
              <Pressable accessibilityRole="button" accessibilityLabel={missingOpen ? t('summary.hideMissing') : t('summary.showMissing')}
                accessibilityState={{ expanded: missingOpen }} hitSlop={6} onPress={() => setMissingOpen((open) => !open)}
                style={({ pressed }) => ({ backgroundColor: C.card, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 11, minHeight: 48, justifyContent: 'center', opacity: pressed ? 0.75 : 1 })}>
                <Text style={{ color: C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{missingOpen ? t('summary.detailsOpen') : t('summary.detailsClosed')}</Text>
              </Pressable>
            </View>
            {missingOpen ? missing.map((m) => <Text key={m} style={{ color: C.amberDark, marginTop: 6, lineHeight: 19 }}>• {localizeMissing(t, m)}</Text>) : null}
          </View>
        ) : <Card style={{ marginTop: 12, borderColor: C.ok, backgroundColor: C.okBg, flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="checkCircle" size={20} color={C.okDark} /><Text style={{ color: C.okDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>{t('summary.everythingComplete')}</Text></Card>}
        {/* Grouped checklist card — Done/Fix › pills from real draft state;
            incomplete rows tap straight to the screen that fixes them. */}
        <View style={{ marginTop: 12, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 18, paddingHorizontal: S.md }}>
          {checklist.map((item, i) => {
            const tappable = !item.done && !item.auto && !!item.href;
            const row = (
              <>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12 }}>{item.label}</Text>
                  <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 14, lineHeight: 19, flex: 1, fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{item.value}</Text>
                </View>
                {pill(item)}
              </>);
            const rowStyle = { flexDirection: 'row' as const, alignItems: 'center' as const, gap: S.md, paddingVertical: 7, minHeight: 48, borderBottomWidth: i === checklist.length - 1 ? 0 : 1, borderBottomColor: C.border };
            return tappable ? (
              <Pressable key={item.id} accessibilityRole="button"
                accessibilityLabel={t('summary.rowFixA11y', { label: item.label, value: item.value })}
                onPress={() => router.push(item.href as never)}
                style={({ pressed }) => [rowStyle, { opacity: pressed ? 0.7 : 1 }]}>
                {row}
              </Pressable>
            ) : (
              <View key={item.id} accessible
                accessibilityLabel={t('summary.rowA11y', { label: item.label, value: item.value, state: item.auto ? t('summary.assignedAuto') : item.done ? t('summary.doneLower') : t('summary.needsCheck') })}
                style={rowStyle}>
                {row}
              </View>);
          })}
        </View>
      </ScrollView>
      {/* Sticky submit — always reachable, camera shortcut beside it. */}
      <StickyFooter>
        {submitBlocked ? <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, textAlign: 'center', marginBottom: 8 }}>{t('summary.tapFixNote')}</Text> : null}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <View style={{ flex: 1, minWidth: 0 }}>
            {/* Greyed + disabled while missing items block submit; enabled
                only when complete (sync-resolvable items aside). */}
            <PrimaryButton title={t('summary.reviewSubmit')} icon="send" disabled={submitBlocked} onPress={() => router.push('/submit')} />
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={t('camera.capture')} onPress={() => router.push('/camera')}
            style={({ pressed }) => ({ width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.75 : 1 })}>
            <Icon name="camera" size={21} color={C.text} />
          </Pressable>
        </View>
      </StickyFooter>
    </Screen>
  );
}
