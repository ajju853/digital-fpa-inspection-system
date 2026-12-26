/** Screen 16 — Surface reference gallery A/B/C + grade select (PATCH inspection) */
import React, { useCallback, useState } from 'react';
import { Alert, FlatList, Image, Pressable, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Grade } from '../src/lib/types';
import { Card, EmptyState, ErrorBox, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

const GRADE_COLORS: Record<string, string> = { A: C.okDark, B: C.amberDark, C: C.orangeDark }; // AA text variants
export default function Grades() {
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [grades, setGrades] = useState<Grade[]>([]); const [tab, setTab] = useState('A');
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [base, setBase] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError(''); setBase(await getBase());
    try { const d = await api<any>('/surface-grades'); setGrades(d.data ?? d ?? []); }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const current = grades.find((g) => g.code?.toUpperCase() === tab);
  const photos = current?.reference_photos ?? [];
  const proceed = async () => {
    if (!draft) return router.push('/camera');
    if (!draft.gradeId) return Alert.alert('Select surface grade', 'Tap Grade A, B or C to record the observed surface grade.');
    if (!draft.serverId) return router.push('/camera');
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}`, { method: 'PATCH', body: { surface_grade_id: draft.gradeId, expected_version: draft.version } });
      setDraft({ ...draft, version: d.version ?? draft.version }); router.push('/camera');
    } catch (e: any) {
      if (isNetworkError(e)) Alert.alert('Offline — grade saved locally', 'Will sync later; not approved offline.',
        [{ text: 'Continue', onPress: () => router.push('/camera') }]);
      else Alert.alert('Grade save failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <View style={{ padding: S.md, paddingBottom: 0 }}>
        <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4 }}>Surface grade references</Text>
        <Text style={{ color: C.muted, marginVertical: 6, lineHeight: 20 }}>Compare the part surface with reference grades. Reference only — grade never auto-decides approval.</Text>
        <View style={{ flexDirection: 'row', gap: S.sm, marginVertical: S.sm }}>
          {['A', 'B', 'C'].map((code) => {
            const g = grades.find((x) => x.code?.toUpperCase() === code);
            const selected = draft?.gradeId && g && draft.gradeId === g.id;
            return (
              <Pressable key={code} accessibilityRole="button" accessibilityLabel={`View Grade ${code} references`} accessibilityState={{ selected: tab === code }} onPress={() => setTab(code)}
                style={{ flex: 1, minHeight: 68, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: tab === code ? GRADE_COLORS[code] + '1F' : C.card, borderWidth: tab === code ? 2 : 1, borderColor: tab === code ? GRADE_COLORS[code] : C.border }}>
                <Text style={{ color: GRADE_COLORS[code], fontSize: 22, fontWeight: '900' }}>Grade {code}</Text>
                {selected ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 2 }}><Icon name="check" size={13} color={GRADE_COLORS[code]} strokeWidth={2.6} /><Text style={{ color: GRADE_COLORS[code], fontWeight: '900', fontSize: 11, letterSpacing: 0.5 }}>SELECTED</Text></View> : null}
              </Pressable>);
          })}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {current?.description ? <Card style={{ marginBottom: S.sm }}><Text style={{ color: C.muted, lineHeight: 20 }}>{current.description}</Text></Card> : null}
        {draft && current ? (draft.gradeId === current.id
          ? <Text style={{ color: GRADE_COLORS[tab], fontWeight: '900', marginBottom: S.sm }}>Grade {tab} selected for this inspection</Text>
          : <View style={{ marginBottom: S.sm }}><PrimaryButton title={`Select Grade ${tab} for this inspection`} icon="check" onPress={() => setDraft({ ...draft, gradeId: current.id })} /></View>)
          : draft ? <Text style={{ color: C.muted, marginBottom: S.sm }}>Grade {tab} is not configured yet — QE setup pending.</Text> : null}
      </View>
      <FlatList data={photos} keyExtractor={(p) => p.id} numColumns={2} contentContainerStyle={{ padding: S.md }}
        ListEmptyComponent={loading ? <Skeleton height={160} /> : <EmptyState icon="layers" title={`No Grade ${tab} reference photos yet`} hint="QE can upload reference photos from the web portal." />}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`Open Grade ${tab} reference photo`} style={{ flex: 1, margin: 4, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.url ? (item.url.startsWith('http') ? item.url : `${base}${item.url}`) : '', title: `Grade ${tab} reference` } })}>
            <Image source={{ uri: item.url?.startsWith('http') ? item.url : `${base}${item.url ?? ''}` }} style={{ height: 150, borderRadius: 16, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} resizeMode="cover" />
          </Pressable>)} />
      {draft ? <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.card }}>
        <PrimaryButton title="Save grade & capture photos" icon="camera" onPress={proceed} loading={busy} />
      </View> : null}
    </Screen>
  );
}
