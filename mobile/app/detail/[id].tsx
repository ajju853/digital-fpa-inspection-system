/** Screen 24 — Inspection detail: checkpoints, barcodes, photos, reviews.
 * Obsidian & Acid-Lime Orbital: batch header, lime-outline tabs, SVG
 * lime-ellipse orbital with 4 live nodes, real stats, lime Evidence +
 * white NG Notes bento. All counts from the API record. */
import React, { memo, useCallback, useMemo, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import Svg, { Ellipse } from 'react-native-svg';
import { api, getBase } from '../../src/lib/api';
import { Checkpoint, Inspection } from '../../src/lib/types';
import { Card, EmptyState, ErrorBox, Screen, ScreenHeader, Skeleton, StatusPill } from '../../src/components/ui';
import { useTheme } from '../../src/lib/themeContext';
import { formatCheckpointRow } from '../../src/lib/checkpointLabel';
import { Icon, IconName } from '../../src/components/icons';
import { C, FONT, R, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import { AuthImage } from '../../src/components/AuthImage';
import { validUuidParam } from '../../src/lib/deeplink';
import { formatDateTimeIST } from '../../src/lib/dates';

type Tab = 'checkpoints' | 'barcodes' | 'evidence';
type CpFilter = 'ALL' | 'OK' | 'PENDING' | 'NG';
const TABS: { key: Tab; label: string; icon: IconName }[] = [
  { key: 'checkpoints', label: 'Checkpoints', icon: 'template' },
  { key: 'barcodes', label: 'Barcodes', icon: 'barcode' },
  { key: 'evidence', label: 'Evidence', icon: 'image' },
];

const keyExtractor = (c: Checkpoint) => c.checkpoint_id;

/** Memoised checkpoint row: switching tab/filter re-renders only rows
 * whose position/result/theme props changed. The checkpoint object
 * itself carries result_value/remark (QA-06), so no per-row lookup. */
const CheckpointRow = memo(function CheckpointRow({ item, first, last, isDaylight }: {
  item: Checkpoint; first: boolean; last: boolean; isDaylight: boolean;
}) {
  const { code, title, isUnapproved } = formatCheckpointRow(item.code, item.label);
  const isOk = item.result_value === 'OK'; const isNg = item.result_value === 'NG';
  return (
    <View accessible accessibilityLabel={`${code} ${title}${isUnapproved ? ', criteria unapproved' : ''}, ${item.result_value || 'Not checked'}`}
      style={{
        flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingVertical: 10.5, paddingHorizontal: 12,
        backgroundColor: C.card,
        borderLeftWidth: 1, borderRightWidth: 1, borderColor: C.border,
        borderTopWidth: first ? 1 : 0, borderBottomWidth: last ? 1 : 0,
        borderTopLeftRadius: first ? 18 : 0, borderTopRightRadius: first ? 18 : 0,
        borderBottomLeftRadius: last ? 18 : 0, borderBottomRightRadius: last ? 18 : 0,
        borderBottomColor: C.border,
      }}>
      {!last ? <View style={{ position: 'absolute', left: 12, right: 12, bottom: 0, height: 1, backgroundColor: C.border }} /> : null}
      <View style={{
        width: 32, height: 32, borderRadius: 10, alignItems: 'center', justifyContent: 'center', flexShrink: 0,
        backgroundColor: isOk ? C.okBg : isNg ? C.ngBg : C.surfaceMuted,
        borderWidth: 1,
        borderColor: isOk ? (isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)')
          : isNg ? (isDaylight ? '#FECACA' : 'rgba(255,122,112,0.28)') : C.border,
      }}>
        <Icon name={isOk ? 'checkCircle' : isNg ? 'xCircle' : 'circle'} size={17}
          color={isOk ? C.okDark : isNg ? C.ngDark : C.faint} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
          <View style={{ backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 1, flexShrink: 0 }}>
            <Text maxFontSizeMultiplier={1.25} style={{ color: C.muted, fontSize: 10.5, fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{code}</Text>
          </View>
          <Text style={{ color: C.text, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{title}</Text>
        </View>
        {isUnapproved ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 3 }}>
            <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: C.amber }} />
            <Text style={{ color: C.amberDark, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500' }}>Criteria unapproved</Text>
          </View>) : null}
        {item.remark ? <Text style={{ color: C.muted, fontSize: 11.5, marginTop: 3, lineHeight: 16 }} numberOfLines={2}>“{item.remark}”</Text> : null}
      </View>
      <View style={{ flexShrink: 0 }}>
        <StatusPill status={item.result_value || 'NOT_CHECKED'} />
      </View>
    </View>);
});

export default function Detail() {
  const params = useLocalSearchParams<{ id: string }>(); const router = useRouter();
  // SEC-FPA-030: id is interpolated into the API path — UUID only.
  const id = validUuidParam(params.id);
  const [insp, setInsp] = useState<Inspection | null>(null); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [base, setBase] = useState('');
  const [tab, setTab] = useState<Tab>('checkpoints');
  const [cpFilter, setCpFilter] = useState<CpFilter>('ALL');
  const { isDaylight } = useTheme();
  const [gradeCode, setGradeCode] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError(''); setBase(await getBase());
    if (!id) { setError('Invalid inspection link.'); setLoading(false); return; }
    try {
      const [rec, grades] = await Promise.all([
        api<Inspection>(`/inspections/${id}`),
        // Detail payload carries only surface_grade_id — resolve the
        // real code from /surface-grades; failure leaves it unresolved,
        // never invented.
        api<any>('/surface-grades').catch(() => []),
      ]);
      setInsp(rec);
      const list = Array.isArray(grades) ? grades : grades?.data ?? [];
      setGradeCode(list.find((g: any) => g?.id === rec.surface_grade_id)?.code ?? '');
    }
    catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Backend returns result_value/remark on each checkpoint (no separate
  // results[] array) — read them from the checkpoint itself (QA-06).
  // Counts/filter memoised on the record + filter: tab switches and
  // refreshes no longer re-scan checkpoints several times per render.
  const derived = useMemo(() => {
    const enabled = (insp?.checkpoints ?? []).filter((c) => c.is_enabled !== false);
    let okCount = 0; let ngCount = 0; let ngNotes = 0;
    for (const c of enabled) {
      if (c.result_value === 'OK') okCount += 1;
      else if (c.result_value === 'NG') { ngCount += 1; if (c.remark) ngNotes += 1; }
    }
    const checkedCount = okCount + ngCount;
    const pendingCount = enabled.length - checkedCount;
    const filteredCheckpoints = cpFilter === 'ALL' ? enabled : enabled.filter((c) =>
      cpFilter === 'OK' ? c.result_value === 'OK'
        : cpFilter === 'NG' ? c.result_value === 'NG'
          : c.result_value !== 'OK' && c.result_value !== 'NG');
    return {
      enabled, okCount, ngCount, checkedCount, pendingCount, filteredCheckpoints, ngNotes,
      hasUnapproved: enabled.some((c) => /\[UNAPPROVED\]/i.test(c.label || '')),
      cpFilters: [
        { key: 'ALL' as CpFilter, label: 'All', count: enabled.length },
        { key: 'OK' as CpFilter, label: 'OK', count: okCount },
        { key: 'PENDING' as CpFilter, label: 'Pending', count: pendingCount },
        { key: 'NG' as CpFilter, label: 'NG', count: ngCount },
      ],
    };
  }, [insp, cpFilter]);
  const filteredLength = derived.filteredCheckpoints.length;
  const renderItem = useCallback(({ item, index }: { item: Checkpoint; index: number }) => (
    <CheckpointRow item={item} first={index === 0} last={index === filteredLength - 1} isDaylight={isDaylight} />
  ), [filteredLength, isDaylight]);
  if (loading && !insp) return <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title="Inspection detail" /><View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}><Skeleton height={120} /><Skeleton /><Skeleton /></View></Screen>;
  if (!insp) return <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title="Inspection detail" /><View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}>{error ? <ErrorBox message={error} onRetry={load} /> : null}<EmptyState icon="inspections" title="Inspection not found" /></View></Screen>;
  const { enabled, okCount, ngCount, checkedCount, pendingCount, filteredCheckpoints, hasUnapproved, cpFilters, ngNotes } = derived;
  const evidenceCount = (insp.photos ?? []).length;
  const inspectorName = insp.inspector?.full_name || insp.inspector_name || '';
  const initials = inspectorName.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || 'FPA';
  // 4 orbital nodes — each is a live control for its section.
  const nodes: { icon: IconName; label: string; onPress: () => void; style: object; dark?: boolean }[] = [
    { icon: 'barcode', label: `Barcodes, ${(insp.barcodes ?? []).length} recorded`, onPress: () => setTab('barcodes'), style: { left: 18, top: 26 } },
    { icon: 'review', label: `Reviews, ${(insp.reviews ?? []).length} recorded`, onPress: () => setTab('checkpoints'), style: { right: 18, top: 26 }, dark: true },
    { icon: 'template', label: `Checkpoints, ${enabled.length} recorded`, onPress: () => setTab('checkpoints'), style: { left: 18, bottom: 26 }, dark: true },
    { icon: 'image', label: `Evidence photos, ${evidenceCount} recorded`, onPress: () => setTab('evidence'), style: { right: 18, bottom: 26 } },
  ];
  const stat = (label: string, value: number, color: string) => (
    <View accessible accessibilityLabel={`${label}: ${value}`} style={{ flex: 1 }}>
      <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{label}</Text>
      <Text style={{ color, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', marginTop: 2, fontVariant: ['tabular-nums'] }}>{value}</Text>
    </View>);
  return (
    <Screen><Stack.Screen options={{ headerShown: false }} /><ScreenHeader title="Inspection detail" /><FlatList data={tab === 'checkpoints' ? filteredCheckpoints : []} keyExtractor={keyExtractor}
      initialNumToRender={10} maxToRenderPerBatch={10} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
      ListHeaderComponent={<>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
          <View accessible accessibilityLabel={inspectorName ? `Inspector ${inspectorName}` : 'Inspector'}
            style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center' }}>
            <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }}>{initials}</Text>
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6 }}>Batch Number</Text>
            <Text style={{ color: C.text, fontSize: 18, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3, lineHeight: 23, fontVariant: ['tabular-nums'] }} numberOfLines={2} ellipsizeMode="tail">
              {insp.batch_lot || insp.inspection_number || 'Inspection'}
            </Text>
          </View>
          <StatusPill status={insp.status} />
        </View>
        <Text style={{ color: C.muted, marginTop: 6, lineHeight: 20 }} numberOfLines={3}>
          {insp.inspection_number || 'Draft inspection'}
          {insp.machine?.name || insp.machine_name ? ` · ${insp.machine?.name || insp.machine_name}` : ''}
          {insp.area_name ? ` · ${insp.area_name}` : ''}
          {inspectorName ? ` · ${inspectorName}` : ''}
        </Text>
        {(insp.status_reasons ?? []).map((r, i) => (
          <View key={`${r.code}-${i}`} style={{ flexDirection: 'row', gap: 7, marginTop: 6, alignItems: 'flex-start' }}>
            <Icon name="alertTriangle" size={16} color={C.amberDark} />
            <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', flex: 1, lineHeight: 19 }}>{r.message}</Text>
          </View>))}
        {/* Part / grade / dates — only fields the API actually returns. */}
        <Card style={{ marginTop: S.md }}>
          {[
            ['Part', insp.part?.part_number ? `${insp.part.part_number}${insp.part.name ? ` · ${insp.part.name}` : ''}${insp.part.revision_code ? ` · ${/^rev/i.test(insp.part.revision_code) ? insp.part.revision_code : `Rev ${insp.part.revision_code}`}` : ''}` : ''],
            ['Surface grade', gradeCode ? `Grade ${gradeCode}` : insp.surface_grade_id ? 'Selected (code unavailable)' : 'Not selected'],
            ['Grade note', insp.grade_note || ''],
            ['Created', insp.created_at ? formatDateTimeIST(insp.created_at) : ''],
            ['Submitted', insp.submitted_at ? formatDateTimeIST(insp.submitted_at) : ''],
            ['Closed', insp.closed_at ? formatDateTimeIST(insp.closed_at) : ''],
            ['Last updated', insp.updated_at ? formatDateTimeIST(insp.updated_at) : ''],
          ].filter(([, v]) => v).map(([k, v], i, arr) => (
            <View key={k} accessible accessibilityLabel={`${k}: ${v}`}
              style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.md, paddingVertical: 7, borderTopWidth: i ? 1 : 0, borderTopColor: C.border }}>
              <Text style={{ color: C.muted, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600' }}>{k}</Text>
              <Text style={{ color: C.text, fontSize: 14, fontFamily: FONT.heading, fontWeight: '700', flex: 1, textAlign: 'right', lineHeight: 19, fontVariant: ['tabular-nums'] }}>{v}</Text>
            </View>))}
        </Card>
        {/* Tabs — white active pill (lime restraint). */}
        <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }}>
          {TABS.map((t) => {
            const active = tab === t.key;
            return (
              <Pressable key={t.key} accessibilityRole="button" accessibilityLabel={`Show ${t.label}`}
                accessibilityState={{ selected: active }} onPress={() => setTab(t.key)}
                style={({ pressed }) => ({
                  minHeight: 48, justifyContent: 'center', borderRadius: R.pill, paddingHorizontal: 16,
                  borderWidth: 1.5, borderColor: active ? C.text : C.border,
                  backgroundColor: active ? C.text : C.card, opacity: pressed ? 0.8 : 1,
                })}>
                <Text style={{ color: active ? C.bg : C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{t.label}</Text>
              </Pressable>);
          })}
        </View>
        {/* Orbital centrepiece — neutral ellipses + 4 live nodes. */}
        <View style={{ height: 210, marginTop: S.sm, alignItems: 'center', justifyContent: 'center' }}>
          <Svg width={230} height={190} viewBox="0 0 230 190">
            {[0, 60, 120].map((deg) => (
              <Ellipse key={deg} cx={115} cy={95} rx={92} ry={38}
                fill={C.text} fillOpacity={0.05} stroke={C.neutralIcon} strokeOpacity={0.45} strokeWidth={1.5}
                transform={`rotate(${deg} 115 95)`} />
            ))}
          </Svg>
          {nodes.map((n) => (
            <Pressable key={n.label} accessibilityRole="button" accessibilityLabel={n.label} onPress={n.onPress}
              style={({ pressed }) => ({
                position: 'absolute', width: 48, height: 48, minHeight: 48, borderRadius: 24,
                alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1,
                backgroundColor: n.dark ? C.card : C.surfaceMuted,
                borderWidth: 1, borderColor: C.border,
                ...n.style,
              })}>
              <Icon name={n.icon} size={21} color={C.text} />
            </Pressable>))}
        </View>
        <View style={{ flexDirection: 'row', gap: S.md }}>
          {stat('Checkpoints', enabled.length, C.text)}
          {stat('OK Passed', okCount, C.text)}
          {stat('NG Found', ngCount, ngCount ? C.ng : C.text)}
        </View>
        {/* Evidence / NG Notes bento — real counts, tap to open the section. */}
        <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }}>
          <Pressable accessibilityRole="button" accessibilityLabel={`Evidence, ${evidenceCount} photos. Show evidence.`}
            onPress={() => setTab('evidence')}
            style={({ pressed }) => ({ flex: 1, minHeight: 96, borderRadius: 24, padding: S.md, backgroundColor: C.primary, opacity: pressed ? 0.9 : 1 })}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <Text style={{ color: C.onPrimary, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }}>Evidence</Text>
              <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="arrowRight" size={15} color={C.lime} />
              </View>
            </View>
            <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', marginTop: 8, fontVariant: ['tabular-nums'] }}>{evidenceCount}</Text>
          </Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel={`NG notes, ${ngNotes} remarks. Show checkpoints.`}
            onPress={() => setTab('checkpoints')}
            style={({ pressed }) => ({ flex: 1, minHeight: 96, borderRadius: 24, padding: S.md, backgroundColor: C.card, opacity: pressed ? 0.9 : 1 })}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 14 }}>NG Notes</Text>
              <View style={{ width: 30, height: 30, borderRadius: 15, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="arrowRight" size={15} color={C.text} />
              </View>
            </View>
            <Text style={{ color: C.text, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', marginTop: 8, fontVariant: ['tabular-nums'] }}>{ngNotes}</Text>
          </Pressable>
        </View>
        {tab === 'barcodes' ? ((insp.barcodes ?? []).length ? <Card style={{ marginTop: S.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <Icon name="barcode" size={19} color={C.neutralIcon} />
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>Barcodes</Text>
          </View>
          {(insp.barcodes ?? []).map((b, i) => <Text key={i} style={{ color: C.muted, marginTop: 4, lineHeight: 19, fontVariant: ['tabular-nums'] }}>{b.barcode_type}: {b.value} ({b.scan_source}){b.validation_status ? ` · ${b.validation_status}` : ''}</Text>)}
        </Card> : <EmptyState icon="barcode" title="No barcodes recorded" />) : null}
        {tab === 'evidence' ? ((insp.photos ?? []).length ? <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: S.md }}>
          {(insp.photos ?? []).map((p) => {
            const uri = p.url ? (p.url.startsWith('http') ? p.url : `${base}${p.url}`) : `${base}/photos/${p.id}/content`;
            return <Pressable key={p.id} accessibilityRole="button" accessibilityLabel={`Open photo, ${p.photo_type}`} style={{ width: '31.5%', minWidth: 48, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri, title: p.photo_type } })}>
              <AuthImage uri={uri} style={{ width: '100%', aspectRatio: 1, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} /></Pressable>;
          })}
        </View> : <EmptyState icon="image" title="No evidence photos" />) : null}
        {tab === 'checkpoints' ? <View style={{ marginTop: S.lg, marginBottom: S.sm }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm }}>
            <Text style={{ color: C.text, fontSize: 17, fontFamily: FONT.heading, fontWeight: '700' }}>Checkpoints</Text>
            <View accessible accessibilityLabel={`${checkedCount} of ${enabled.length} checkpoints checked`}
              style={{ borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, borderWidth: 1,
                backgroundColor: enabled.length > 0 && checkedCount === enabled.length ? C.okBg : C.surfaceMuted,
                borderColor: enabled.length > 0 && checkedCount === enabled.length ? (isDaylight ? '#BBF7D0' : 'rgba(74,222,128,0.28)') : C.border }}>
              <Text maxFontSizeMultiplier={1.25} style={{ color: enabled.length > 0 && checkedCount === enabled.length ? C.okDark : C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], includeFontPadding: false }}>
                {checkedCount} / {enabled.length} checked
              </Text>
            </View>
          </View>
          {/* Stacked OK/NG progress — widths straight from API counts. */}
          <View accessible accessibilityLabel={`Progress: ${okCount} OK, ${ngCount} NG, ${pendingCount} pending`}
            style={{ height: 4, borderRadius: 999, backgroundColor: C.border, marginTop: 10, flexDirection: 'row', overflow: 'hidden' }}>
            {enabled.length > 0 && okCount > 0 ? <View style={{ width: `${(okCount / enabled.length) * 100}%`, backgroundColor: C.ok }} /> : null}
            {enabled.length > 0 && ngCount > 0 ? <View style={{ width: `${(ngCount / enabled.length) * 100}%`, backgroundColor: C.ng }} /> : null}
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginTop: 10 }} contentContainerStyle={{ gap: 8, paddingRight: 4 }}>
            {cpFilters.map((f) => {
              const active = cpFilter === f.key;
              return (
                <Pressable key={f.key} accessibilityRole="button" accessibilityLabel={`Filter checkpoints: ${f.label}, ${f.count}`}
                  accessibilityState={{ selected: active }} onPress={() => setCpFilter(f.key)} hitSlop={6}
                  style={({ pressed }) => ({
                    height: 32, paddingHorizontal: 13, borderRadius: 999, flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 0,
                    borderWidth: 1, opacity: pressed ? 0.8 : 1,
                    backgroundColor: active ? (isDaylight ? '#121412' : C.white) : C.card,
                    borderColor: active ? (isDaylight ? '#121412' : C.white) : C.border,
                  })}>
                  <Text maxFontSizeMultiplier={1.25} style={{ color: active ? (isDaylight ? '#FFFFFF' : '#121412') : C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{f.label}</Text>
                  <Text maxFontSizeMultiplier={1.25} style={{ color: active ? (isDaylight ? '#DCFF00' : '#3F6212') : C.muted, fontSize: 12, fontFamily: FONT.monoSemibold, fontVariant: ['tabular-nums'], includeFontPadding: false }}>{f.count}</Text>
                </Pressable>);
            })}
          </ScrollView>
        </View> : null}
      </>}
      ListEmptyComponent={tab === 'checkpoints'
        ? (enabled.length === 0
          ? <EmptyState icon="template" title="No checkpoints recorded" />
          : <EmptyState icon="template" title={cpFilter === 'NG' ? 'No NG checkpoints' : cpFilter === 'OK' ? 'No OK checkpoints' : 'No pending checkpoints'} />)
        : null}
      ListFooterComponent={<>
        {tab === 'checkpoints' && hasUnapproved && filteredCheckpoints.length > 0 ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 10, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, borderRadius: 12, paddingHorizontal: 12, paddingVertical: 9 }}>
            <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: C.amber }} />
            <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.medium, fontWeight: '500', flex: 1 }}>Amber tag marks criteria awaiting QE/QM approval.</Text>
          </View>) : null}
        {(insp.reviews ?? []).length ? <Card style={{ marginTop: S.md }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 }}><Icon name="review" size={19} color={C.neutralIcon} /><Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700' }}>Reviews</Text></View>
        {(insp.reviews ?? []).map((r) => <Text key={r.id} style={{ color: C.muted, marginTop: 4, lineHeight: 20 }}>{r.action} — {r.reviewer_name || ''}{r.created_at ? ` · ${formatDateTimeIST(r.created_at)}` : ''}{r.comment ? `: “${r.comment}”` : ''}</Text>)}
      </Card> : null}
      </>}
      renderItem={renderItem} /></Screen>
  );
}
