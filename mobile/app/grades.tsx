/** Screen 16 — Surface reference gallery A/B/C + grade select (PATCH inspection) */
import React, { memo, useCallback, useMemo, useState } from 'react';
import { FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useFocusEffect, useRouter } from 'expo-router';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Grade } from '../src/lib/types';
import { Card, ErrorBox, IconTile, PrimaryButton, Screen, ScreenHeader, Skeleton, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { GRADE_COLORS, GRADE_COLORS_ON_DARK } from '../src/lib/grades';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { AuthImage } from '../src/components/AuthImage';
import { useTheme } from '../src/lib/themeContext';

// Obsidian & Lime: segmented grade track (obsidian active in Daylight,
// white active in Obsidian), lime hero, balanced reference gallery.
type ReferencePhoto = NonNullable<Grade['reference_photos']>[number];
const keyExtractor = (p: ReferencePhoto) => p.id;

/** Memoised gallery cell: tab/grade-selection changes don't re-render
 * every reference photo (AuthImage) already on screen. */
const ReferencePhotoCell = memo(function ReferencePhotoCell({ item, base, tab, onOpen }: {
  item: ReferencePhoto; base: string; tab: string;
  onOpen: (uri: string, title: string) => void;
}) {
  const uri = item.url ? (item.url.startsWith('http') ? item.url : `${base}${item.url}`) : '';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Open Grade ${tab} reference photo`} style={{ flex: 1, maxWidth: '48%', margin: 4, minHeight: 48 }} onPress={() => onOpen(uri, `Grade ${tab} reference`)}>
      <AuthImage uri={item.url?.startsWith('http') ? item.url : `${base}${item.url ?? ''}`} style={{ height: 150, borderRadius: 20, backgroundColor: C.card, borderWidth: 1, borderColor: C.border }} resizeMode="cover" />
    </Pressable>);
});

export default function Grades() {
  const { draft, setDraft } = useApp(); const router = useRouter();
  const { isDaylight } = useTheme();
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
  // Grade lookup by code built once per load instead of a find() in the
  // segmented track, hero and footer on every render.
  const gradeByCode = useMemo(() => {
    const map = new Map<string, Grade>();
    for (const g of grades) if (g.code) map.set(g.code.toUpperCase(), g);
    return map;
  }, [grades]);
  const current = gradeByCode.get(tab);
  const photos = current?.reference_photos ?? [];
  const openPhoto = useCallback((uri: string, title: string) => {
    router.push({ pathname: '/image-preview', params: { uri, title } });
  }, [router]);
  const renderItem = useCallback(({ item }: { item: ReferencePhoto }) => (
    <ReferencePhotoCell item={item} base={base} tab={tab} onOpen={openPhoto} />
  ), [base, tab, openPhoto]);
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
        <Text style={{ color: C.muted, marginTop: 2, marginBottom: 6, lineHeight: 19 }}>Compare the part surface with official A / B / C reference standards.</Text>
        {/* Segmented pill track — active tab is obsidian in Daylight and
            white in Obsidian, never white-on-white. */}
        <View style={{ flexDirection: 'row', gap: 4, marginVertical: S.sm, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border, borderRadius: 999, padding: 4 }}>
          {['A', 'B', 'C'].map((code) => {
            const g = gradeByCode.get(code);
            const selected = draft?.gradeId && g && draft.gradeId === g.id;
            const active = tab === code;
            const activeText = isDaylight ? C.white : C.onNested;
            return (
              <Pressable key={code} accessibilityRole="button"
                accessibilityLabel={`View Grade ${code} references${selected ? ', selected for this inspection' : ''}`}
                accessibilityState={{ selected: active }} onPress={() => setTab(code)} hitSlop={4}
                style={{ flex: 1, minHeight: 40, borderRadius: 999, alignItems: 'center', justifyContent: 'center', backgroundColor: active ? (isDaylight ? C.obsidian : C.white) : 'transparent' }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                  <View style={{ width: 8, height: 8, borderRadius: 4, flexShrink: 0,
                    backgroundColor: active ? (isDaylight ? GRADE_COLORS_ON_DARK[code] : GRADE_COLORS[code]) : GRADE_COLORS[code] }} />
                  <Text style={{ color: active ? activeText : C.muted, fontSize: 14.5, fontFamily: FONT.heading, fontWeight: '700', includeFontPadding: false }} numberOfLines={1}>Grade {code}</Text>
                  {selected ? <Icon name="check" size={14} color={active ? activeText : C.neutralIcon} /> : null}
                </View>
              </Pressable>);
          })}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {/* Selected-grade hero — acid-lime, black text, black check orb.
            Backend decides final status. */}
        {current ? (
          <View style={{ backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Text style={{ color: C.onPrimary, opacity: 0.68, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2 }}>
                    {draft && draft.gradeId === current.id ? 'SELECTED FOR INSPECTION' : 'REFERENCE GRADE'}
                  </Text>
                  {!draft ? (
                    <View style={{ backgroundColor: 'rgba(18,20,18,0.14)', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 }}>
                      <Text style={{ color: C.onPrimary, fontSize: 9.5, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.8, includeFontPadding: false }}>READ-ONLY</Text>
                    </View>) : null}
                </View>
                <Text style={{ color: C.onPrimary, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, marginTop: 2, lineHeight: 30 }} numberOfLines={2} ellipsizeMode="tail">
                  Grade {tab}{current.name ? ` · ${current.name}` : ''}
                </Text>
                <Text style={{ color: C.onPrimary, opacity: 0.75, marginTop: 3, lineHeight: 20, fontFamily: FONT.semibold, fontWeight: '600' }}>
                  {current.description || 'No criteria description configured yet — QE adds details on the Web Portal.'}
                </Text>
              </View>
              <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                {draft && draft.gradeId === current.id
                  ? <Icon name="check" size={21} color={C.lime} />
                  : <Text style={{ color: C.lime, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', includeFontPadding: false }}>{tab}</Text>}
              </View>
            </View>
            {draft && current ? (draft.gradeId === current.id
              ? <Text style={{ color: C.onPrimary, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm }}>Grade {tab} selected for this inspection</Text>
              : <Pressable accessibilityRole="button" accessibilityLabel={`Select Grade ${tab} for this inspection`}
                  onPress={() => setDraft({ ...draft, gradeId: current.id })}
                  style={({ pressed }) => ({
                    marginTop: S.md, minHeight: 54, borderRadius: R.pill, backgroundColor: C.obsidian,
                    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10,
                    paddingLeft: S.lg, paddingRight: 8, opacity: pressed ? 0.88 : 1,
                  })}>
                  <Text style={{ color: C.white, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1, lineHeight: 19 }} numberOfLines={2}>Select Grade {tab} for this inspection</Text>
                  <View style={{ width: 38, height: 38, borderRadius: 19, backgroundColor: C.white, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                    <Icon name="check" size={18} color={C.onPrimary} />
                  </View>
                </Pressable>)
              : null}
          </View>
        ) : draft ? <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>Grade {tab} is not configured yet — QE setup pending.</Text> : null}
      </View>
      <FlatList data={photos} keyExtractor={keyExtractor} numColumns={2}
        initialNumToRender={6} maxToRenderPerBatch={6} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ padding: S.md, paddingTop: S.sm, paddingBottom: 32 }}
        ListHeaderComponent={loading ? null : (
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.sm }}>
            <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 1.1 }}>REFERENCE PHOTOS</Text>
            <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
              <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], includeFontPadding: false }}>{photos.length} uploaded</Text>
            </View>
          </View>)}
        ListEmptyComponent={loading ? <Skeleton height={120} /> : error ? null : (
          /* Balanced empty gallery: 2 dashed slots + web-upload hint,
             never fabricated photos. */
          <View style={{ width: '100%' }}>
            <View style={{ flexDirection: 'row', gap: S.sm }}>
              {[1, 2].map((slot) => (
                <View key={slot} accessibilityLabel={`Photo slot ${slot}, awaiting QE upload`}
                  style={{ flex: 1, height: 82, borderRadius: 14, borderWidth: 1.5, borderStyle: 'dashed', borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', gap: 3, paddingHorizontal: 8 }}>
                  <Icon name="image" size={20} color={C.neutralIcon} />
                  <Text style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600' }} numberOfLines={1}>Photo slot {slot}</Text>
                  <Text style={{ color: C.faint, fontSize: 11 }} numberOfLines={1}>Awaiting QE upload</Text>
                </View>))}
            </View>
            <Card style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, padding: 12, backgroundColor: C.card, marginTop: S.sm }}>
              <IconTile name="tv" size={40} iconSize={20} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 14.5, fontFamily: FONT.heading, fontWeight: '700' }}>Upload via Web Portal</Text>
                <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 17, marginTop: 2 }}>QE adds golden Grade A/B/C reference photos from Web → Grades.</Text>
              </View>
            </Card>
          </View> )}
        ListFooterComponent={grades.length ? (
          <View style={{ marginTop: S.md }}>
            {/* Live A/B/C overview — real reference_photos counts only. */}
            <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 18, overflow: 'hidden' }}>
              {['A', 'B', 'C'].map((code, i) => {
                const g = gradeByCode.get(code);
                const count = g?.reference_photos?.length ?? 0;
                const viewing = tab === code;
                return (
                  <Pressable key={code} accessibilityRole="button" accessibilityLabel={`View Grade ${code}, ${count} photos`} accessibilityState={{ selected: viewing }}
                    onPress={() => setTab(code)}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, minHeight: 48, borderTopWidth: i ? 1 : 0, borderTopColor: C.border }}>
                    <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: GRADE_COLORS[code], flexShrink: 0 }} />
                    <Text style={{ color: C.text, fontSize: 13.5, fontFamily: FONT.heading, fontWeight: '700', width: 58 }}>Grade {code}</Text>
                    <Text style={{ flex: 1, color: C.muted, fontSize: 12.5, fontVariant: ['tabular-nums'] }} numberOfLines={1}>
                      {count} photos{viewing ? ' · active view' : ''}
                    </Text>
                    {viewing ? (
                      <View style={{ backgroundColor: C.obsidian, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                        <Text style={{ color: C.lime, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>Viewing</Text>
                      </View>) : (
                      <View style={{ backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                        <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>Tap ›</Text>
                      </View>)}
                  </Pressable>);
              })}
            </View>
            <Text style={{ color: C.faint, fontSize: 11.5, textAlign: 'center', marginTop: S.sm }}>
              Reference only — backend decides final inspection status.
            </Text>
          </View>) : null}
        renderItem={renderItem}  />
      {draft ? <StickyFooter>
        {!draft.gradeId ? (
          <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, lineHeight: 18, textAlign: 'center', marginBottom: 8 }}>
            Select Grade A, B or C above to save — viewing a tab does not select it.
          </Text>) : null}
        <PrimaryButton title="Save grade & capture photos" icon="camera" onPress={proceed} loading={busy} disabled={!draft.gradeId} />
      </StickyFooter> : null}
    </Screen>
  );
}
