/** Screens 10–12 — Barcode scanners ×3 (duplicate warning, manual+reason).
 *
 * Manual-entry reason visibility: the reason field is NOT rendered up
 * front. Scanning is the primary flow; the reason card only appears
 * after the inspector chooses "Enter code manually" in the scanner and
 * submits a typed code (manual mode). It sits below the barcode
 * heading/manual entry, and the code is only saved once a reason is
 * typed (audit trail). */
import React, { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../../src/lib/store';
import { BARCODE_STEPS } from '../../src/lib/barcodes';
import { Scanner } from '../../src/components/scanner';
import { Card, EmptyState, Field, GhostButton, ManualBadge, PrimaryButton, ProgressBar, Screen } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, S } from '../../src/theme';
import { validateBarcode } from '../../src/lib/validate';
import { validBarcodeStep } from '../../src/lib/deeplink';

/** A typed (MANUAL) code needs a non-blank reason before it can save. */
const manualEntryNeedsReason = (source: 'SCAN' | 'MANUAL', reason: string): boolean =>
  source === 'MANUAL' && !reason.trim();

export default function BarcodeStep() {
  const { step } = useLocalSearchParams<{ step: string }>();
  // SEC-FPA-030: strictly steps 1..3 from any deep link.
  const idx = validBarcodeStep(step) - 1;
  const def = BARCODE_STEPS[idx];
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [reason, setReason] = useState('');
  // Typed code waiting on its manual-entry reason; null = not in manual
  // mode, so the reason field stays hidden.
  const [pendingManual, setPendingManual] = useState<string | null>(null);
  useEffect(() => { setReason(''); setPendingManual(null); }, [idx]);
  if (!draft) return <Screen><EmptyState icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const existing = draft.barcodes.find((b) => b.barcode_type === def.type);
  const saveCode = (value: string, source: 'SCAN' | 'MANUAL') => {
    const dup = draft.barcodes.find((b) => b.value === value && b.barcode_type !== def.type);
    const save = () => {
      const barcodes = [...draft.barcodes.filter((b) => b.barcode_type !== def.type),
        { barcode_type: def.type, value, scan_source: source, manual_reason: source === 'MANUAL' ? reason.trim() : undefined }];
      setPendingManual(null);
      setDraft({ ...draft, barcodes, updatedAt: Date.now() });
      if (idx < 2) router.push({ pathname: '/barcode/[step]', params: { step: String(idx + 2) } });
      else router.push('/barcode-verify');
    };
    if (dup) showAlert('Duplicate barcode', `This code is already used for ${dup.barcode_type.replace('_', ' ')}. Use it anyway?`, [
      { text: 'Re-scan', style: 'cancel', onPress: () => { setPendingManual(null); setReason(''); } },
      { text: 'Use anyway', onPress: save }]);
    else save();
  };
  const onCode = (raw: string, source: 'SCAN' | 'MANUAL') => {
    const v = validateBarcode(raw);
    if (!v.ok) return showAlert('Invalid barcode', v.error);
    // Manual mode without a reason yet: reveal the reason card (below)
    // instead of saving or alerting. The field never shows before this.
    if (manualEntryNeedsReason(source, reason)) { setPendingManual(v.value); return; }
    saveCode(v.value, source);
  };
  return (
    <Screen><ScrollView>
      <View style={{ paddingHorizontal: S.md, paddingTop: S.md }}>
        <Text style={{ color: C.primary, fontWeight: '700', fontSize: 12, letterSpacing: 1.4 }}>BARCODE {idx + 1} OF 3</Text>
        <View style={{ marginTop: 8 }}><ProgressBar done={idx} total={3} /></View>
        {existing ? <Card style={{ marginTop: S.md, borderColor: '#A6F4C5', backgroundColor: C.okBg, flexDirection: 'row', alignItems: 'center', gap: S.sm }}><Icon name="checkCircle" size={20} color={C.ok} /><Text style={{ color: C.okDark, fontWeight: '800', flex: 1, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">Current: {existing.value}</Text>{existing.scan_source === 'MANUAL' ? <ManualBadge /> : null}</Card> : null}
      </View>
      <Scanner title={def.title} hint={def.hint} manualLabel={def.title} onCode={onCode} />
      {pendingManual ? (
        <View style={{ paddingHorizontal: S.md, paddingBottom: S.md }}>
          <Card style={{ borderColor: '#FEDF89', backgroundColor: C.amberBg }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Icon name="keyboard" size={19} color={C.amberDark} />
              <Text style={{ color: C.amberDark, fontWeight: '700', flex: 1 }}>Manual entry — reason required</Text>
              <ManualBadge />
            </View>
            <Text style={{ color: C.muted, marginTop: 6, lineHeight: 19, fontVariant: ['tabular-nums'] }}>
              Code {pendingManual} was typed, not scanned. Add the reason for the audit trail, then save.
            </Text>
            <View style={{ marginTop: S.md }}>
              <Field label="Manual-entry reason (required)" value={reason} onChangeText={setReason}
                placeholder="e.g. label damaged, unreadable" autoFocus />
            </View>
            <PrimaryButton title="Save manual code" icon="check" disabled={!reason.trim()}
              onPress={() => saveCode(pendingManual, 'MANUAL')} />
            <View style={{ marginTop: S.sm }}>
              <GhostButton title="Cancel manual entry" icon="x"
                onPress={() => { setPendingManual(null); setReason(''); }} />
            </View>
          </Card>
        </View>
      ) : null}
      <View style={{ paddingHorizontal: S.md, paddingBottom: S.lg }}>
        {idx > 0 ? <GhostButton title="Previous barcode" icon="arrowLeft" onPress={() => router.back()} /> : null}
      </View>
    </ScrollView></Screen>
  );
}
