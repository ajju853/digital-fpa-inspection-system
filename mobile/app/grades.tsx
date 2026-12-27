/** Screen 16 — Surface reference gallery A/B/C + grade select (PATCH inspection) */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Grade } from '../src/lib/types';
import { Card, ErrorBox, IconTile, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { GRADE_COLORS, GRADE_TINTS } from '../src/lib/grades';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { AuthImage } from '../src/components/AuthImage';

// A green / B amber / C violet — see src/lib/grades.ts
export default function Grades() {
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [grades, setGrades] = useState<Grade[]>([]); const [tab, setTab] = useState('A');
  const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [base, setBase] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError(''); setBase(await getBase());
    try {
      const d = await api<any>('/surface-grades');
      const list = d.data ?? d ?? []; setGrades(list);
      // Cache (encrypted) so grade selection works offline; the grade is
      // pushed to the server by sync. Reference photos need connection.
      try { await setJSON(KEYS.gradesCache, list); }
      catch (e: any) { setError(`Grades could not be cached for offline use: ${e?.message ?? e}`); }
    } catch (e: any) {
      const cached = await getJSON<Grade[]>(KEYS.gradesCache, []);
      if (cached.length) { setGrades(cached); setError('Offline — showing cached grades. Your selection syncs later; not approved offline.'); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const current = grades.find((g) => g.code?.toUpperCase() === tab);
  const photos = current?.reference_photos ?? [];
  const proceed = async () => {
    if (!draft) return router.push('/camera');
    if (!draft.gradeId) return showAlert('Select surface grade', 'Tap Grade A, B or C to record the observed surface grade.');
    if (!draft.serverId) return router.push('/camera');
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}`, { method: 'PATCH', body: { surface_grade_id: draft.gradeId, expected_version: draft.version } });
      setDraft({ ...draft, version: d.version ?? draft.version }); router.push('/camera');
    } catch (e: any) {
      if (isNetworkError(e)) showAlert('Offline — grade saved locally', 'Will sync later; not approved offline.',
        [{ text: 'Continue', onPress: () => router.push('/camera') }]);
      else showAlert('Grade save failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <View style={{ padding: S.md, paddingBottom: 0 }}>
        {/* No in-page heading: the nav header already says
            "Surface grade references". */}
        <Text style={{ color: C.muted, marginTop: 2, marginBottom: 6, lineHeight: 19 }}>Compare the part surface with reference grades. Reference only — grade never auto-decides approval.</Text>
        <View style={{ flexDirection: 'row', gap: S.sm, marginVertical: S.sm, alignItems: 'stretch' }}>
          {['A', 'B', 'C'].map((code) => {
            const g = grades.find((x) => x.code?.toUpperCase() === code);
            const selected = draft?.gradeId && g && draft.gradeId === g.id;
            return (
              <Pressable key={code} accessibilityRole="button" accessibilityLabel={`View Grade ${code} references`} accessibilityState={{ selected: tab === code }} onPress={() => setTab(code)}
                style={{ flex: 1, height: 72, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: tab === code ? GRADE_TINTS[code] : C.card, borderWidth: tab === code ? 2 : 1, borderColor: tab === code ? GRADE_COLORS[code] : C.border }}>
                <Text style={{ color: GRADE_COLORS[code], fontSize: 22, fontWeight: '700' }}>Grade {code}</Text>
                {/* Fixed-height slot so all three cards stay equal height
                    whether or not one shows SELECTED. Grade C uses the
                    violet GRADE_COLORS.C, distinct from amber B. */}
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 2, height: 16 }}>
                  {selected ? <><Icon name="check" size={13} color={GRADE_COLORS[code]} strokeWidth={2.6} /><Text style={{ color: GRADE_COLORS[code], fontWeight: '700', fontSize: 11, letterSpacing: 0.5 }}>SELECTED</Text></> : null}
                </View>
              </Pressable>);
          })}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {current?.description ? <Card style={{ marginBottom: S.sm }}><Text style={{ color: C.muted, lineHeight: 20 }}>{current.description}</Text></Card> : null}
        {draft && current ? (draft.gradeId === current.id
          ? <Text style={{ color: GRADE_COLORS[tab], fontWeight: '700', marginBottom: S.sm }}>Grade {tab} selected for this inspection</Text>
          : <View style={{ marginBottom: S.sm }}><PrimaryButton title={`Select Grade ${tab} for this inspection`} icon="check" onPress={() => setDraft({ ...draft, gradeId: current.id })} /></View>)
          : draft ? <Text style={{ color: C.muted, marginBottom: S.sm }}>Grade {tab} is not configured yet — QE setup pending.</Text> : null}
      </View>
      <FlatList data={photos} keyExtractor={(p) => p.id} numColumns={2} contentContainerStyle={{ padding: S.md, paddingTop: S.sm }}
        ListEmptyComponent={loading ? <Skeleton height={120} /> : (
          /* Compact, top-aligned empty state — no huge blank block
             when QE has not uploaded reference photos yet. */
          <Card style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, padding: 12 }}>
            <IconTile name="layers" size={40} iconSize={20} radius={12} bg={GRADE_TINTS[tab]} color={GRADE_COLORS[tab]} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.text, fontSize: 15, fontWeight: '800' }}>No Grade {tab} reference photos yet</Text>
              <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, marginTop: 2 }}>QE can upload reference photos from the web portal.</Text>
            </View>
          </Card> )}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`Open Grade ${tab} reference photo`} style={{ flex: 1, margin: 4, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.url ? (item.url.startsWith('http') ? item.url : `${base}${item.url}`) : '', title: `Grade ${tab} reference` } })}>
            <AuthImage uri={item.url?.startsWith('http') ? item.url : `${base}${item.url ?? ''}`} style={{ height: 150, borderRadius: 16, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} resizeMode="cover" />
          </Pressable>)} />
      {draft ? <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.card }}>
        <PrimaryButton title="Save grade & capture photos" icon="camera" onPress={proceed} loading={busy} />
      </View> : null}
    </Screen>
  );
}
