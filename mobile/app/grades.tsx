/** Screen 16 — Surface reference gallery A/B/C + grade select (PATCH inspection) */
import React, { memo, useCallback, useMemo, useState } from 'react';
import { FlatList, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { goBackOrHome } from '../src/lib/navigation';
import { Grade } from '../src/lib/types';
import { Card, ErrorBox, IconTile, PrimaryButton, Screen, Skeleton, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { GRADE_COLORS, GRADE_COLORS_ON_DARK } from '../src/lib/grades';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { AuthImage } from '../src/components/AuthImage';
import { useTheme } from '../src/lib/themeContext';
import type { Translator } from '../src/i18n';

// Industrial Obsidian + Acid-Lime + Daylight (PR #57 language):
// machined segmented grade track, obsidian semantic hero (A green /
// B amber / C red — never a loud lime empty card), balanced gallery.
// QM owns grades:manage; QE is view-only, so setup copy says QM.
const GRADE_BADGE: Record<string, { fg: string; bg: string; border: string }> = {
  A: { fg: '#4ADE80', bg: 'rgba(74,222,128,0.12)', border: 'rgba(74,222,128,0.55)' },
  B: { fg: '#FBBF24', bg: 'rgba(251,191,36,0.12)', border: 'rgba(251,191,36,0.55)' },
  C: { fg: '#F87171', bg: 'rgba(248,113,113,0.12)', border: 'rgba(248,113,113,0.55)' },
};
/** Dark semantic dots that stay legible on the lime active segment. */
const GRADE_DOT_ON_LIME: Record<string, string> = {
  A: '#15803D', B: '#B45309', C: '#B4232A',
};
const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
type ReferencePhoto = NonNullable<Grade['reference_photos']>[number];
const keyExtractor = (p: ReferencePhoto) => p.id;

/** Memoised gallery cell: tab/grade-selection changes don't re-render
 * every reference photo (AuthImage) already on screen. */
const ReferencePhotoCell = memo(function ReferencePhotoCell({ item, base, tab, onOpen, t, isDaylight }: {
  item: ReferencePhoto; base: string; tab: string;
  onOpen: (uri: string, title: string) => void; t: Translator;
  // Theme generation: cell reads global C tokens, so a theme flip
  // must change a prop or memo keeps stale card/border colours.
  isDaylight: boolean;
}) {
  const uri = item.url ? (item.url.startsWith('http') ? item.url : `${base}${item.url}`) : '';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={t('grades.openPhotoA11y', { grade: tab })} style={{ flex: 1, maxWidth: '48%', margin: 4, minHeight: 48 }} onPress={() => onOpen(uri, t('grades.photoTitle', { grade: tab }))}>
      <AuthImage uri={item.url?.startsWith('http') ? item.url : `${base}${item.url ?? ''}`} style={{ height: 150, borderRadius: 14, backgroundColor: C.card, borderWidth: 1, borderColor: C.border }} resizeMode="cover" />
    </Pressable>);
});

export default function Grades() {
  const { draft, setDraft, t } = useApp(); const router = useRouter();
  const insets = useSafeAreaInsets();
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
      catch (e: any) { setError(t('grades.cacheError', { message: String(e?.message ?? e) })); }
    } catch (e: any) {
      const cached = await getJSON<Grade[]>(KEYS.gradesCache, []);
      if (cached.length) { setGrades(cached); setError(t('grades.offlineCached')); }
      else setError(safeErrorMessage(e));
    } finally { setLoading(false); }
  }, [t]);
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
    <ReferencePhotoCell item={item} base={base} tab={tab} onOpen={openPhoto} t={t} isDaylight={isDaylight} />
  ), [base, tab, openPhoto, t, isDaylight]);
  const proceed = async () => {
    if (!draft) return router.push('/camera');
    if (!draft.gradeId) return showAlert(t('grades.selectGradeTitle'), t('grades.selectGradeHint'));
    if (!draft.serverId) return router.push('/camera');
    setBusy(true);
    try {
      const d = await api<any>(`/inspections/${draft.serverId}`, { method: 'PATCH', body: { surface_grade_id: draft.gradeId, expected_version: draft.version } });
      setDraft({ ...draft, version: d.version ?? draft.version }); router.push('/camera');
    } catch (e: any) {
      if (isNetworkError(e)) showAlert(t('grades.offlineSavedTitle'), t('grades.offlineSavedBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/camera') }]);
      else showAlert(t('grades.saveFailed'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      {/* Unified industrial header: 38x38 rounded-square back, tight
          left title + 1-line subtitle, VIEW pill when read-only. */}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: S.md, paddingTop: insets.top + 8, paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel={t('flow.goBack')}
          hitSlop={6} onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38, borderRadius: 12,
            backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
            alignItems: 'center', justifyContent: 'center',
            opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1} maxFontSizeMultiplier={1.3}
            style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700',
              letterSpacing: -0.35, ...text(19, 24) }}>
            {t('grades.title')}
          </Text>
          <Text numberOfLines={1} maxFontSizeMultiplier={1.3}
            style={{ color: C.muted, ...text(10.5, 14) }}>
            {t('grades.subtitle')}
          </Text>
        </View>
        {!draft ? (
          <View accessible accessibilityLabel={t('grades.readOnlyA11y')}
            style={{ backgroundColor: isDaylight ? '#121412' : '#DCFF00',
              borderRadius: 999, paddingHorizontal: 10, paddingVertical: 5, flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.2}
              style={{ color: isDaylight ? '#DCFF00' : '#121412',
                fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.8,
                ...text(10.5, 14) }}>{t('grades.viewBadge')}</Text>
          </View>) : null}
      </View>
      <View style={{ padding: S.md, paddingTop: 0, paddingBottom: 0 }}>
        {/* Machined segmented track (PR #57): sharp 12px recessed track,
            obsidian active in Daylight, lime active in Obsidian. */}
        <View style={{ flexDirection: 'row', gap: 3, marginVertical: S.sm,
          backgroundColor: isDaylight ? '#E7EBE3' : '#101210',
          borderWidth: 1, borderColor: C.border, borderRadius: 12, padding: 3 }}>
          {['A', 'B', 'C'].map((code) => {
            const g = gradeByCode.get(code);
            const selected = draft?.gradeId && g && draft.gradeId === g.id;
            const active = tab === code;
            const activeText = isDaylight ? '#FFFFFF' : '#121412';
            return (
              <Pressable key={code} accessibilityRole="button"
                accessibilityLabel={t('grades.viewRefsA11y', { grade: code, selected: selected ? t('grades.selectedSuffix') : '' })}
                accessibilityState={{ selected: active }} onPress={() => setTab(code)} hitSlop={6}
                style={{ flex: 1, minHeight: 36, borderRadius: 9, alignItems: 'center', justifyContent: 'center',
                  backgroundColor: active ? (isDaylight ? '#121412' : '#DCFF00') : 'transparent' }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                  <View style={{ width: 7, height: 7, borderRadius: 4, flexShrink: 0,
                    backgroundColor: active
                      ? (isDaylight ? GRADE_COLORS_ON_DARK[code] : GRADE_DOT_ON_LIME[code])
                      : GRADE_COLORS[code] }} />
                  <Text maxFontSizeMultiplier={1.3}
                    style={{ color: active ? activeText : C.muted, fontFamily: FONT.heading, fontWeight: '700', ...text(14, 18) }} numberOfLines={1}>{t('grades.gradeLabel', { grade: code })}</Text>
                  {selected ? <Icon name="check" size={14} color={active ? activeText : C.neutralIcon} /> : null}
                </View>
              </Pressable>);
          })}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {/* Obsidian semantic grade hero — A green / B amber / C red
            badge, live photo count, QM setup honesty. Backend decides
            final status; selecting here never auto-approves. */}
        {current ? (
          <View accessible
            accessibilityLabel={t('grades.heroA11y', { grade: tab, name: current.name ? t('grades.nameSuffix', { name: current.name }) : '', count: photos.length, criteria: current.description ? t('grades.criteriaConfiguredLower') : t('grades.criteriaPendingLower'), selected: draft && draft.gradeId === current.id ? t('grades.selectedSuffix') : '' })}
            style={{ backgroundColor: isDaylight ? '#121412' : '#171A17',
              borderWidth: 1, borderColor: isDaylight ? '#121412' : '#262B26',
              borderRadius: 16, paddingVertical: 14, paddingHorizontal: S.md, marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Text maxFontSizeMultiplier={1.3}
                    style={{ color: '#9CA39C', fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, ...text(10.5, 14) }}>
                    {draft && draft.gradeId === current.id ? t('grades.selectedUpper') : t('grades.referenceStandard')}
                  </Text>
                  {!draft ? (
                    <View style={{ backgroundColor: '#232823', borderWidth: 1, borderColor: '#2E332E', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 }}>
                      <Text maxFontSizeMultiplier={1.2} style={{ color: '#B0B5B0', fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.8, ...text(9.5, 12) }}>{t('grades.readOnlyBadge')}</Text>
                    </View>) : null}
                </View>
                <Text maxFontSizeMultiplier={1.3}
                  style={{ color: '#FFFFFF', fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, marginTop: 3, ...text(23, 28) }} numberOfLines={2} ellipsizeMode="tail">
                  {t('grades.gradeWithName', { grade: tab, name: current.name ? t('grades.gradeNameDot', { name: current.name }) : '' })}
                </Text>
                <Text maxFontSizeMultiplier={1.3}
                  style={{ color: '#9CA39C', marginTop: 3, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], ...text(12.5, 17) }} numberOfLines={1}>
                  {t('grades.photosCriteria', { count: photos.length, criteria: current.description ? t('grades.criteriaConfigured') : t('grades.criteriaPending') })}
                </Text>
              </View>
              <View style={{ width: 46, height: 46, borderRadius: 13, flexShrink: 0,
                backgroundColor: GRADE_BADGE[tab]?.bg ?? 'rgba(156,163,156,0.12)',
                borderWidth: 1.5, borderColor: GRADE_BADGE[tab]?.border ?? '#2E332E',
                alignItems: 'center', justifyContent: 'center' }}>
                {draft && draft.gradeId === current.id
                  ? <Icon name="check" size={22} color={GRADE_BADGE[tab]?.fg ?? '#FFFFFF'} />
                  : <Text maxFontSizeMultiplier={1.2} style={{ color: GRADE_BADGE[tab]?.fg ?? '#FFFFFF', fontFamily: FONT.heading, fontWeight: '700', ...text(20, 24) }}>{tab}</Text>}
              </View>
            </View>
            {current.description ? (
              <Text maxFontSizeMultiplier={1.3}
                style={{ color: '#D4DBD4', marginTop: S.sm, ...text(13.5, 19) }}>
                {current.description}
              </Text>
            ) : (
              <View style={{ marginTop: S.sm, borderRadius: 10,
                backgroundColor: 'rgba(251,191,36,0.12)',
                borderWidth: 1, borderColor: 'rgba(251,191,36,0.35)',
                paddingHorizontal: 11, paddingVertical: 9 }}>
                <Text maxFontSizeMultiplier={1.3} style={{ color: '#FBBF24', ...text(12.5, 17) }}>
                  <Text style={{ fontFamily: FONT.heading, fontWeight: '700' }}>{t('grades.qmSetupLabel')}</Text>
                  {t('grades.qmSetupBody')}
                </Text>
              </View>
            )}
            {draft && current ? (draft.gradeId === current.id
              ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: S.sm }}>
                  <Icon name="checkCircle" size={17} color="#4ADE80" />
                  <Text maxFontSizeMultiplier={1.3} style={{ color: '#FFFFFF', fontFamily: FONT.heading, fontWeight: '700', ...text(13.5, 18) }}>{t('grades.selectedForInspection')}</Text>
                </View>
              : <Pressable accessibilityRole="button" accessibilityLabel={t('grades.selectForInspection', { grade: tab })}
                  onPress={() => setDraft({ ...draft, gradeId: current.id })}
                  style={({ pressed }) => ({
                    marginTop: S.md, minHeight: 48, borderRadius: 12, backgroundColor: C.primary,
                    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
                    paddingHorizontal: S.md, opacity: pressed ? 0.88 : 1,
                  })}>
                  <Icon name="check" size={18} color={C.onPrimary} />
                  <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontFamily: FONT.heading, fontWeight: '700', flexShrink: 1, ...text(14.5, 19) }} numberOfLines={2}>{t('grades.selectForInspection', { grade: tab })}</Text>
                </Pressable>)
              : null}
          </View>
        ) : draft ? <Text style={{ color: C.muted, marginBottom: S.sm, lineHeight: 20 }}>{t('grades.notConfigured', { grade: tab })}</Text> : null}
      </View>
      <FlatList data={photos} keyExtractor={keyExtractor} numColumns={2}
        initialNumToRender={6} maxToRenderPerBatch={6} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
        contentContainerStyle={{ padding: S.md, paddingTop: S.sm, paddingBottom: 32 }}
        ListHeaderComponent={loading ? null : (
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, marginBottom: S.sm }}>
            <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 1.1 }}>{t('grades.referencePhotos')}</Text>
            <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
              <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], includeFontPadding: false }}>{t('grades.uploadedCount', { count: photos.length })}</Text>
            </View>
          </View>)}
        ListEmptyComponent={loading ? <Skeleton height={120} /> : error ? null : (
          /* Balanced empty gallery: 2 dashed slots + web-upload hint,
             never fabricated photos. */
          <View style={{ width: '100%' }}>
            <View style={{ flexDirection: 'row', gap: S.sm }}>
              {[1, 2].map((slot) => (
                <View key={slot} accessibilityLabel={t('grades.photoSlotA11y', { slot })}
                  style={{ flex: 1, height: 82, borderRadius: 14, borderWidth: 1.5, borderStyle: 'dashed', borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', gap: 3, paddingHorizontal: 8 }}>
                  <Icon name="image" size={20} color={C.neutralIcon} />
                  <Text style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600' }} numberOfLines={1}>{t('grades.photoSlot', { slot })}</Text>
                  <Text style={{ color: C.faint, fontSize: 11 }} numberOfLines={1}>{t('grades.awaitingQm')}</Text>
                </View>))}
            </View>
            <Card style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, padding: 12, backgroundColor: C.card, marginTop: S.sm }}>
              <IconTile name="tv" size={40} iconSize={20} bg={C.surfaceMuted} color={C.neutralIcon} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontSize: 14.5, fontFamily: FONT.heading, fontWeight: '700' }}>{t('grades.uploadWebTitle')}</Text>
                <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 17, marginTop: 2 }}>{t('grades.uploadWebHint')}</Text>
              </View>
            </Card>
          </View> )}
        ListFooterComponent={grades.length ? (
          <View style={{ marginTop: S.md }}>
            {/* Live A/B/C overview — real reference_photos counts only. */}
            <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 16, overflow: 'hidden' }}>
              {['A', 'B', 'C'].map((code, i) => {
                const g = gradeByCode.get(code);
                const count = g?.reference_photos?.length ?? 0;
                const viewing = tab === code;
                return (
                  <Pressable key={code} accessibilityRole="button" accessibilityLabel={t('grades.viewGradePhotosA11y', { grade: code, count })} accessibilityState={{ selected: viewing }}
                    onPress={() => setTab(code)}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, minHeight: 48, borderTopWidth: i ? 1 : 0, borderTopColor: C.border }}>
                    <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: GRADE_COLORS[code], flexShrink: 0 }} />
                    <Text style={{ color: C.text, fontSize: 13.5, fontFamily: FONT.heading, fontWeight: '700', width: 58 }}>{t('grades.gradeLabel', { grade: code })}</Text>
                    <Text style={{ flex: 1, color: C.muted, fontSize: 12.5, fontVariant: ['tabular-nums'] }} numberOfLines={1}>
                      {t('grades.photosCount', { count, active: viewing ? t('grades.activeViewSuffix') : '' })}
                    </Text>
                    {viewing ? (
                      <View style={{ backgroundColor: C.obsidian, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                        <Text style={{ color: C.lime, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{t('grades.viewing')}</Text>
                      </View>) : (
                      <View style={{ backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 9, paddingVertical: 3 }}>
                        <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{t('grades.tap')}</Text>
                      </View>)}
                  </Pressable>);
              })}
            </View>
            <Text style={{ color: C.faint, fontSize: 11.5, textAlign: 'center', marginTop: S.sm }}>
              {t('grades.referenceOnlyNote')}
            </Text>
          </View>) : null}
        renderItem={renderItem}  />
      {draft ? <StickyFooter>
        {!draft.gradeId ? (
          <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, lineHeight: 18, textAlign: 'center', marginBottom: 8 }}>
            {t('grades.selectAboveNote')}
          </Text>) : null}
        <PrimaryButton title={t('grades.saveGrade')} icon="camera" onPress={proceed} loading={busy} disabled={!draft.gradeId} />
      </StickyFooter> : null}
    </Screen>
  );
}
