/** Screen 16 — Surface reference gallery A/B/C + grade select (PATCH inspection) */
import React, { useCallback, useState } from 'react';
import { FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Grade } from '../src/lib/types';
import { Card, ErrorBox, IconTile, PrimaryButton, Screen, ScreenHeader, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { GRADE_COLORS, GRADE_COLORS_ON_DARK } from '../src/lib/grades';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { AuthImage } from '../src/components/AuthImage';

// Obsidian & Lime: white selected pill, lime selected hero, dark refs.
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
      <ScreenHeader title="Surface grade references" />
      <View style={{ padding: S.md, paddingTop: 0, paddingBottom: 0 }}>
        <Text style={{ color: C.muted, marginTop: 2, marginBottom: 6, lineHeight: 19 }}>Compare the part surface with reference grades. Reference only — grade never auto-decides approval.</Text>
        <View style={{ flexDirection: 'row', gap: S.sm, marginVertical: S.sm, alignItems: 'stretch' }}>
          {['A', 'B', 'C'].map((code) => {
            const g = grades.find((x) => x.code?.toUpperCase() === code);
            const selected = draft?.gradeId && g && draft.gradeId === g.id;
            return (
              <Pressable key={code} accessibilityRole="button" accessibilityLabel={`View Grade ${code} references`} accessibilityState={{ selected: tab === code }} onPress={() => setTab(code)}
                style={{ flex: 1, height: 72, borderRadius: R.pill, paddingVertical: 10, alignItems: 'center', justifyContent: 'center', backgroundColor: tab === code ? C.nested : C.card, borderWidth: 1, borderColor: tab === code ? C.nested : C.border }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
                  <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: tab === code ? GRADE_COLORS[code] : GRADE_COLORS_ON_DARK[code], flexShrink: 0 }} />
                  <Text style={{ color: tab === code ? C.onNested : C.muted, fontSize: 17, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }} numberOfLines={1}>Grade {code}</Text>
                </View>
                {selected ? (
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 2 }}>
                    <Icon name="check" size={13} color={tab === code ? C.onNested : C.neutralIcon} />
                    <Text style={{ color: tab === code ? C.onNested : C.neutralIcon, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 11, letterSpacing: 0.5 }}>SELECTED</Text>
                  </View>
                ) : null}
              </Pressable>);
          })}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {/* Selected-grade hero — acid-lime, black text, black check orb.
            Reference only: the backend decides final status. */}
        {current ? (
          <View style={{ backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.onPrimary, opacity: 0.68, fontSize: 11, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: 1.2 }}>
                  {draft && draft.gradeId === current.id ? 'SELECTED FOR INSPECTION' : 'REFERENCE GRADE'}
                </Text>
                <Text style={{ color: C.onPrimary, fontSize: 24, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', letterSpacing: -0.4, marginTop: 2, lineHeight: 30 }} numberOfLines={2} ellipsizeMode="tail">
                  Grade {tab}{current.name ? ` · ${current.name}` : ''}
                </Text>
                <Text style={{ color: C.onPrimary, opacity: 0.75, marginTop: 3, lineHeight: 20, fontFamily: 'Inter_600SemiBold', fontWeight: '600' }}>
                  {current.description || 'Reference only — backend decides final status.'}
                </Text>
              </View>
              <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                {draft && draft.gradeId === current.id
                  ? <Icon name="check" size={21} color={C.white} />
                  : <Text style={{ color: C.white, fontSize: 19, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>{tab}</Text>}
              </View>
            </View>
            {draft && current ? (draft.gradeId === current.id
              ? <Text style={{ color: C.onPrimary, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', marginTop: S.sm }}>Grade {tab} selected for this inspection</Text>
              : <Pressable accessibilityRole="button" accessibilityLabel={`Select Grade ${tab} for this inspection`}
                  onPress={() => setDraft({ ...draft, gradeId: current.id })}
                  style={({ pressed }) => ({
                    marginTop: S.md, minHeight: 54, borderRadius: R.pill, backgroundColor: C.obsidian,
                    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10,
                    paddingLeft: S.lg, paddingRight: 8, opacity: pressed ? 0.88 : 1,
                  })}>
                  <Text style={{ color: C.white, fontSize: 15, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flexShrink: 1 }} numberOfLines={1}>Select Grade {tab} for this inspection</Text>
                  <View style={{ width: 38, height: 38, borderRadius: 19, backgroundColor: C.white, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <Icon name="check" size={18} color={C.onPrimary} />
                  </View>
                </Pressable>)
              : null}
          </View>
        ) : draft ? <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>Grade {tab} is not configured yet — QE setup pending.</Text> : null}
      </View>
      <FlatList data={photos} keyExtractor={(p) => p.id} numColumns={2} contentContainerStyle={{ padding: S.md, paddingTop: S.sm, paddingBottom: 32 }}
        ListEmptyComponent={loading ? <Skeleton height={120} /> : error ? null : (
          /* Compact, top-aligned empty state — no huge blank block
             when QE has not uploaded reference photos yet. */
          <Card style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, padding: 12, backgroundColor: C.card }}>
            <IconTile name="grade" size={40} iconSize={20} bg={C.surfaceMuted} color={C.neutralIcon} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.text, fontSize: 15, fontFamily: 'Inter_800ExtraBold', fontWeight: '800' }}>No Grade {tab} reference photos yet</Text>
              <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, marginTop: 2 }}>QE can upload reference photos from the web portal.</Text>
            </View>
          </Card> )}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`Open Grade ${tab} reference photo`} style={{ flex: 1, maxWidth: '48%', margin: 4, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.url ? (item.url.startsWith('http') ? item.url : `${base}${item.url}`) : '', title: `Grade ${tab} reference` } })}>
            <AuthImage uri={item.url?.startsWith('http') ? item.url : `${base}${item.url ?? ''}`} style={{ height: 150, borderRadius: 20, backgroundColor: C.card, borderWidth: 1, borderColor: C.border }} resizeMode="cover" />
          </Pressable>)} />
      {draft ? <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.obsidian }}>
        {!draft.gradeId ? (
          <Text accessibilityLiveRegion="polite" style={{ color: C.amber, fontFamily: 'Inter_700Bold', fontWeight: '700', fontSize: 13, lineHeight: 18, textAlign: 'center', marginBottom: 8 }}>
            Select Grade A, B or C above to save — viewing a tab does not select it.
          </Text>) : null}
        <PrimaryButton title="Save grade & capture photos" icon="camera" onPress={proceed} loading={busy} disabled={!draft.gradeId} />
      </View> : null}
    </Screen>
  );
}
