/** Screens 10–12 — Barcode scanners ×3 (duplicate warning, manual+reason) */
import React, { useState } from 'react';
import { Alert, ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useApp } from '../../src/lib/store';
import { BARCODE_STEPS } from '../../src/lib/barcodes';
import { Scanner } from '../../src/components/scanner';
import { Card, EmptyState, Field, GhostButton, ProgressBar, Screen } from '../../src/components/ui';
import { C, S } from '../../src/theme';
import { validateBarcode } from '../../src/lib/validate';

export default function BarcodeStep() {
  const { step } = useLocalSearchParams<{ step: string }>();
  const idx = Math.min(2, Math.max(0, parseInt(step || '1', 10) - 1));
  const def = BARCODE_STEPS[idx];
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [reason, setReason] = useState('');
  if (!draft) return <Screen><EmptyState glyph="📋" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const existing = draft.barcodes.find((b) => b.barcode_type === def.type);
  const onCode = (raw: string, source: 'CAMERA' | 'MANUAL') => {
    const v = validateBarcode(raw);
    if (!v.ok) return Alert.alert('Invalid barcode', v.error);
    if (source === 'MANUAL' && !reason.trim()) return Alert.alert('Reason required', 'Manual barcode entry needs a reason (audit trail). Type it below, then submit the code again.');
    const dup = draft.barcodes.find((b) => b.value === v.value && b.barcode_type !== def.type);
    const save = () => {
      const barcodes = [...draft.barcodes.filter((b) => b.barcode_type !== def.type),
        { barcode_type: def.type, value: v.value, scan_source: source, manual_reason: source === 'MANUAL' ? reason.trim() : undefined }];
      setDraft({ ...draft, barcodes, updatedAt: Date.now() });
      if (idx < 2) router.push({ pathname: '/barcode/[step]', params: { step: String(idx + 2) } });
      else router.push('/barcode-verify');
    };
    if (dup) Alert.alert('Duplicate barcode', `This code is already used for ${dup.barcode_type.replace('_', ' ')}. Use it anyway?`, [
      { text: 'Re-scan', style: 'cancel' }, { text: 'Use anyway', onPress: save }]);
    else save();
  };
  return (
    <Screen><ScrollView>
      <View style={{ paddingHorizontal: S.md, paddingTop: S.md }}>
        <Text style={{ color: C.cyan, fontWeight: '900', letterSpacing: 1 }}>BARCODE {idx + 1} OF 3</Text>
        <View style={{ marginTop: 8 }}><ProgressBar done={idx} total={3} /></View>
        {existing ? <Card style={{ marginTop: S.md, borderColor: C.ok + '66' }}><Text style={{ color: C.ok, fontWeight: '800' }}>✓ Current: {existing.value} ({existing.scan_source})</Text></Card> : null}
      </View>
      <Scanner title={def.title} hint={def.hint} manualLabel={def.title} onCode={onCode} />
      <View style={{ paddingHorizontal: S.md, paddingBottom: S.lg }}>
        <Field label="Manual-entry reason (required if typing)" value={reason} onChangeText={setReason} placeholder="e.g. label damaged, unreadable" />
        {idx > 0 ? <GhostButton title="← Previous barcode" onPress={() => router.back()} /> : null}
      </View>
    </ScrollView></Screen>
  );
}
