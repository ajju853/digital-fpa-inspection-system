/** Screen 15 — Checkpoint detail: Grade A/B/C refs, big OK/NG, remarks, photo, Prev/Next */
import React, { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { Grade } from '../../src/lib/types';
import { OkNg } from '../../src/components/okng';
import { Card, EmptyState, Field, GhostButton, PrimaryButton, ProgressBar, Screen } from '../../src/components/ui';
import { Icon } from '../../src/components/icons';
import { C, S } from '../../src/theme';

const GRADE_COLORS: Record<string, string> = { A: C.okDark, B: C.amberDark, C: C.orangeDark }; // AA text variants
export default function CheckpointDetail() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [grades, setGrades] = useState<Grade[]>([]);
  useEffect(() => { api<any>('/surface-grades').then((d) => setGrades(d.data ?? d ?? [])).catch(() => {}); }, []);
  if (!draft) return <Screen><EmptyState icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const idx = draft.checkpoints.findIndex((c) => c.checkpoint_id === id);
  const cp = draft.checkpoints[idx];
  if (!cp) return <Screen><EmptyState icon="file" title="Checkpoint not found" actionTitle="Back to checklist" onAction={() => router.replace('/checklist')} /></Screen>;
  const result = draft.results[cp.checkpoint_id] ?? { checkpoint_id: cp.checkpoint_id, result_value: null };
  const patch = (p: Partial<typeof result>) => setDraft({ ...draft, results: { ...draft.results, [cp.checkpoint_id]: { ...result, ...p } }, updatedAt: Date.now() });
  const go = (next: number) => {
    const target = draft.checkpoints[next];
    if (target) router.replace({ pathname: '/checkpoint/[id]', params: { id: target.checkpoint_id } });
    else router.replace('/checklist');
  };
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
        <Text style={{ color: C.primary, fontWeight: '900', fontSize: 12, letterSpacing: 1.3 }}>{cp.code}</Text>
        <Text style={{ color: C.muted, fontWeight: '800', fontVariant: ['tabular-nums'] }}>{idx + 1} / {draft.checkpoints.length}</Text>
      </View>
      <View style={{ marginVertical: 8 }}><ProgressBar done={idx + 1} total={draft.checkpoints.length} /></View>
      <Text style={{ color: C.text, fontSize: 24, fontWeight: '900', letterSpacing: -0.4, lineHeight: 31 }}>{cp.label}</Text>
      {cp.is_required ? <View style={{ flexDirection: 'row', marginTop: 8 }}><View style={{ backgroundColor: C.amberBg, borderWidth: 1, borderColor: '#FEDF89', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}><Text style={{ color: C.amberDark, fontWeight: '800', fontSize: 11, letterSpacing: 0.5 }}>REQUIRED CHECKPOINT</Text></View></View> : null}

      <Text style={{ color: C.muted, fontWeight: '800', fontSize: 12, marginTop: S.lg, marginBottom: S.sm, letterSpacing: 1 }}>SURFACE GRADE REFERENCE</Text>
      <View style={{ flexDirection: 'row', gap: S.sm }}>
        {['A', 'B', 'C'].map((code) => {
          const g = grades.find((x) => x.code?.toUpperCase() === code);
          const selected = draft.gradeId && g && draft.gradeId === g.id;
          return (
            <Card key={code} accessibilityLabel={g ? `Select surface grade ${code}` : `Grade ${code} not configured yet`} accessibilityState={{ selected: !!selected, disabled: !g }} onPress={() => g && setDraft({ ...draft, gradeId: g.id })} style={{ flex: 1, alignItems: 'center', borderColor: selected ? GRADE_COLORS[code] : C.border, opacity: g ? 1 : 0.55 }}>
              <View style={{ width: 52, height: 52, borderRadius: 26, backgroundColor: GRADE_COLORS[code] + '2A', alignItems: 'center', justifyContent: 'center' }}>
                <Text style={{ color: GRADE_COLORS[code], fontSize: 24, fontWeight: '900' }}>{code}</Text>
              </View>
              <Text style={{ color: C.muted, fontSize: 12, marginTop: 6, textAlign: 'center' }} numberOfLines={2} ellipsizeMode="tail">{g ? (g.name || `Grade ${code}`) : 'Not configured'}</Text>
              {selected ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 4 }}><Icon name="check" size={13} color={GRADE_COLORS[code]} strokeWidth={2.6} /><Text style={{ color: GRADE_COLORS[code], fontWeight: '900', fontSize: 11, letterSpacing: 0.5 }}>SELECTED</Text></View> : null}
            </Card>);
        })}
      </View>
      <View style={{ marginTop: S.sm }}><GhostButton title="Open grade reference gallery" icon="layers" onPress={() => router.push('/grades')} /></View>

      <View style={{ marginTop: S.lg }}><OkNg value={result.result_value} onChange={(v) => patch({ result_value: v })} /></View>
      <View style={{ marginTop: S.md }}>
        <Field label="Remarks" value={result.remark || ''} onChangeText={(t: string) => patch({ remark: t })} placeholder={result.result_value === 'NG' ? 'Describe the defect (required for NG)…' : 'Optional remark…'} multiline
          error={result.result_value === 'NG' && !result.remark?.trim() ? 'Remark is required for NG — submit will be blocked without it.' : undefined} />
        <Field label="Measured value (if applicable)" value={result.numeric_value != null ? String(result.numeric_value) : ''} keyboardType="decimal-pad"
          onChangeText={(t: string) => { const v = Number(t); patch({ numeric_value: t.trim() === '' || Number.isNaN(v) ? null : v }); }} placeholder="e.g. 12.45" />
      </View>
      <GhostButton title={`Capture photo (${draft.photoUris.length} attached)`} icon="camera" onPress={() => router.push({ pathname: '/camera', params: { photoType: 'CHECKPOINT', checkpointId: cp.checkpoint_id } })} />
      <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.lg }}>
        <View style={{ flex: 1 }}><GhostButton title="Previous" icon="arrowLeft" onPress={() => go(idx - 1)} /></View>
        <View style={{ flex: 1 }}><PrimaryButton title={idx + 1 < draft.checkpoints.length ? 'Next' : 'Done'} icon={idx + 1 < draft.checkpoints.length ? 'arrowRight' : 'check'} onPress={() => go(idx + 1)} /></View>
      </View>
    </ScrollView></Screen>
  );
}
