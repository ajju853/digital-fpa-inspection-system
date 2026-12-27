/** Screens 10–12 — Barcode scanners ×3 (duplicate warning, manual+reason).
 *
 * Manual-entry reason visibility: the reason field is NOT rendered up
 * front. Scanning is the primary flow; the reason card only appears
 * after the inspector chooses "Enter code manually" in the scanner and
 * submits a typed code (manual mode). It sits below the barcode
 * heading/manual entry, and the code is only saved once a reason is
 * typed (audit trail). */
import React, { useEffect, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../../src/lib/store';
import { BARCODE_STEPS } from '../../src/lib/barcodes';
import { goBackOrHome } from '../../src/lib/navigation';
import { Scanner } from '../../src/components/scanner';
import { Card, EmptyState, GhostButton, ManualBadge, Screen } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, R, S } from '../../src/theme';
import { validateBarcode } from '../../src/lib/validate';
import { validBarcodeStep } from '../../src/lib/deeplink';
import { keyboardBehavior } from '../../src/lib/layout';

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
  const scrollRef = useRef<ScrollView>(null); const reasonY = useRef(0);
  const scrollToReason = () => setTimeout(() => scrollRef.current?.scrollTo({ y: Math.max(0, reasonY.current - 24), animated: true }), 80);
  useEffect(() => { setReason(''); setPendingManual(null); }, [idx]);
  if (!draft) return <Screen><EmptyState icon="inspections" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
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
    <Screen><KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}>
    <ScrollView ref={scrollRef} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      automaticallyAdjustKeyboardInsets contentContainerStyle={{ paddingBottom: 32 }}>
      <View style={{ paddingHorizontal: S.md, paddingTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
          <Text style={{ color: C.neutralIcon, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 12, letterSpacing: 1.4, flex: 1 }}>BARCODE {idx + 1} OF 3</Text>
          <View accessible accessibilityLabel={`Barcode ${idx + 1} of 3`} style={{ borderWidth: 1.5, borderColor: C.hairline, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 3, flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 12, fontVariant: ['tabular-nums'] }}>{idx + 1}/3</Text>
          </View>
        </View>
        {/* Segmented lime progress — one segment per barcode step. */}
        <View accessible accessibilityLabel={`${idx} of 3 barcodes saved`} style={{ flexDirection: 'row', gap: 6, marginTop: 10 }}>
          {[0, 1, 2].map((i) => (
            <View key={i} style={{ flex: 1, height: 5, borderRadius: 3, backgroundColor: i <= idx ? C.primary : C.card2 }} />
          ))}
        </View>
        {existing ? <Card style={{ marginTop: S.md, borderColor: C.ok, backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', gap: S.sm }}><Icon name="checkCircle" size={20} color={C.okDark} /><Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flex: 1, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">Current: {existing.value}</Text>{existing.scan_source === 'MANUAL' ? <ManualBadge /> : null}</Card> : null}
      </View>
      <Scanner title={def.title} hint={def.hint} manualLabel={def.title} onCode={onCode} />
      {pendingManual ? (
        <View onLayout={(e) => { reasonY.current = e.nativeEvent.layout.y; scrollToReason(); }} style={{ paddingHorizontal: S.md, paddingBottom: S.md }}>
          {/* White manual-entry card — MANUAL amber pill, black Save & Next
              pill with a lime orb (design p.07). Reason gate unchanged. */}
          <View style={{ backgroundColor: C.nested, borderRadius: R.hero, padding: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Text style={{ color: C.onNested, opacity: 0.62, fontSize: 11, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: 1.1, flex: 1 }}>MANUAL ENTRY</Text>
              <ManualBadge />
            </View>
            <Text style={{ color: C.onNested, fontSize: 19, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', marginTop: 6, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">{pendingManual}</Text>
            <Text style={{ color: C.onNested, opacity: 0.72, marginTop: 4, lineHeight: 19 }}>
              This code was typed, not scanned. Add the reason for the audit trail, then save.
            </Text>
            <Text style={{ color: C.onNested, opacity: 0.62, fontSize: 11, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: 1.1, marginTop: S.md, marginBottom: 6 }}>REASON (REQUIRED)</Text>
            <TextInput accessibilityLabel="Manual-entry reason (required)" value={reason} onChangeText={setReason}
              placeholder="e.g. label damaged, unreadable" placeholderTextColor={C.onNestedMuted} autoFocus onFocus={scrollToReason} returnKeyType="done"
              style={{ backgroundColor: C.nested, borderWidth: 1.5, borderColor: 'rgba(18,20,18,0.18)', borderRadius: R.ctrl, color: C.onNested, fontSize: 16, paddingHorizontal: 16, minHeight: 56 }} />
            <Pressable accessibilityRole="button" accessibilityLabel="Save manual code"
              accessibilityState={{ disabled: !reason.trim() }} disabled={!reason.trim()}
              onPress={() => saveCode(pendingManual, 'MANUAL')}
              style={({ pressed }) => ({
                marginTop: S.md, minHeight: 58, borderRadius: R.pill, backgroundColor: C.obsidian,
                flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10,
                paddingLeft: S.lg, paddingRight: 9, opacity: !reason.trim() ? 0.4 : pressed ? 0.88 : 1,
              })}>
              <Text style={{ color: C.white, fontSize: 16, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flexShrink: 1 }} numberOfLines={1}>Save manual code</Text>
              <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: C.primary, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Icon name="arrowUpRight" size={17} color={C.onPrimary} />
              </View>
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel="Cancel manual entry"
              onPress={() => { setPendingManual(null); setReason(''); }}
              style={({ pressed }) => ({
                marginTop: S.sm, minHeight: 52, borderRadius: R.pill, borderWidth: 1,
                borderColor: 'rgba(18,20,18,0.25)', backgroundColor: pressed ? 'rgba(18,20,18,0.06)' : C.nested,
                flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, paddingHorizontal: S.md,
              })}>
              <Icon name="x" size={17} color={C.onNested} />
              <Text style={{ color: C.onNested, fontFamily: 'Inter_700Bold', fontWeight: '700', flexShrink: 1 }} numberOfLines={1}>Cancel manual entry</Text>
            </Pressable>
          </View>
        </View>
      ) : null}
      <View style={{ paddingHorizontal: S.md, paddingBottom: S.lg }}>
        {idx > 0 ? <GhostButton title="Previous barcode" icon="arrowLeft" onPress={() => goBackOrHome(router)} /> : null}
      </View>
    </ScrollView></KeyboardAvoidingView></Screen>
  );
}
