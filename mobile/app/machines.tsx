/** Screen 7 — Machine selection with search.
 * Obsidian Lime: dark search pill, lime Scan QR CTA (black text),
 * grouped charcoal rows with real status pills. */
import React, { memo, useCallback, useMemo, useState } from 'react';
import { FlatList, Pressable, RefreshControl, Text, TextInput, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../src/lib/store';
import { newUuid } from '../src/lib/offlineSync';
import { Inspection, Machine } from '../src/lib/types';
import { EmptyState, ErrorBox, Screen, ScreenHeader, Skeleton, StatusPill } from '../src/components/ui';
import { Icon, areaIcon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { safeParamText, validUuidParam } from '../src/lib/deeplink';
import { cleanMachineDisplayName, filterMachinesForArea, latestInspectionByMachine, machineFpaStatus } from '../src/lib/machines';
import { fetchAllPages } from '../src/lib/pagination';
import { EmptyState as BlockedState } from '../src/components/ui';
import { inspectBlockedCopy } from '../src/lib/roles';
import { ReleaseGate, fetchReleaseStatus } from '../src/lib/fpaTriggers';
import { ReleaseGateBadge } from '../src/components/release-gate-badge';
import { statusLabelI18n, type Locale, type Translator } from '../src/i18n';
import { WEB_NO_OUTLINE } from '../src/lib/layout';

/** Localized FPA caption (lib/machines caption stays canonical English). */
const fpaCaption = (t: Translator, fpa: ReturnType<typeof machineFpaStatus>): string =>
  fpa.kind === 'today' ? t('machines.today')
    : fpa.kind === 'latest' ? t('machines.latest', { date: fpa.caption.split('·')[1]?.trim() ?? '' })
    : t('machines.noRecentFpa');

const keyExtractor = (m: Machine) => m.id;

/** Memoised row: a search keystroke re-renders only rows whose own
 * props changed, not every visible station card. */
const MachineRow = memo(function MachineRow({ item, first, last, cleanName, areaName, statusKnown, fpa, gate, onPick, t, lang }: {
  item: Machine; first: boolean; last: boolean; cleanName: string;
  areaName?: string; statusKnown: boolean;
  fpa: ReturnType<typeof machineFpaStatus>;
  gate?: ReleaseGate | null; onPick: (m: Machine) => void; t: Translator; lang: Locale;
}) {
  const zone = areaIcon({ code: item.area?.code ?? item.code, name: item.area?.name ?? areaName });
  return (
    <Pressable accessibilityRole="button"
      accessibilityLabel={t('machines.selectA11y', { name: cleanName })
        + (item.code ? t('machines.codeSuffix', { code: item.code }) : '')
        + (fpa.status ? t('machines.fpaSuffix', { caption: fpaCaption(t, fpa), status: statusLabelI18n(lang, fpa.status) }) : '')}
      onPress={() => onPick(item)}
      style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.92 : 1 })}>
      <View style={{
        backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
        borderTopWidth: first ? 1 : 0, borderBottomWidth: last ? 1 : 0,
        borderTopLeftRadius: first ? 20 : 0, borderTopRightRadius: first ? 20 : 0,
        borderBottomLeftRadius: last ? 20 : 0, borderBottomRightRadius: last ? 20 : 0,
        paddingHorizontal: 12, paddingVertical: 10.5, minHeight: 48,
      }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Icon name={zone === 'area' ? 'machine' : zone} size={18} color={C.neutralIcon} />
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: C.text, fontSize: 15, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{item.code || cleanName}</Text>
            <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', marginTop: 1 }} numberOfLines={1} ellipsizeMode="tail">
              {item.code ? cleanName : (item.area?.name || item.area_name || '')}
            </Text>
          </View>
          <View style={{ alignItems: 'flex-end', gap: 2.5, flexShrink: 0 }}>
            {fpa.status ? <>
              <StatusPill status={fpa.status} />
              <Text style={{ color: fpa.kind === 'today' ? C.text : C.faint, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{fpaCaption(t, fpa)}</Text>
            </> : (
              <View style={{ backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2.5 }}>
                <Text maxFontSizeMultiplier={1.25} style={{ color: C.faint, fontSize: 10, fontFamily: FONT.semibold, fontWeight: '600', lineHeight: 13, includeFontPadding: false }}>{statusKnown ? t('machines.noRecentFpa') : t('machines.unavailable')}</Text>
              </View>)}
            {gate ? <ReleaseGateBadge gate={gate} compact /> : null}
          </View>
          <Icon name="chevronRight" size={16} color={C.faint} />
        </View>
        {!last ? <View style={{ position: 'absolute', bottom: 0, left: 12, right: 12, height: 1, backgroundColor: C.border }} /> : null}
      </View>
    </Pressable>);
});

export default function Machines() {
  const params = useLocalSearchParams<{ areaId?: string; areaName?: string }>();
  // SEC-FPA-030: area filter id is UUID-only; label is bounded text.
  const areaId = validUuidParam(params.areaId) ?? undefined;
  const areaName = safeParamText(params.areaName, 80) || undefined;
  const router = useRouter(); const { setDraft, canInspect, user, t, lang } = useApp();
  const [machines, setMachines] = useState<Machine[]>([]); const [q, setQ] = useState('');
  const [latestByMachine, setLatestByMachine] = useState<Record<string, Inspection>>({});
  const [statusKnown, setStatusKnown] = useState(false);
  const [gateByMachine, setGateByMachine] = useState<Record<string, ReleaseGate>>({});
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      // Server-side area + active filter; client filter as regression guard
      // (machine_out has area:{id}, no area_id — see lib/machines.ts).
      // Walk every page: a single page_size=200 fetch silently hid
      // machines beyond the first 200 from the picker.
      const all = await fetchAllPages<Machine>((page, pageSize) => {
        const q = new URLSearchParams({
          page: String(page), page_size: String(pageSize), is_active: 'true',
        });
        if (areaId) q.set('area_id', areaId);
        return api<any>(`/machines?${q.toString()}`);
      });
      setMachines(filterMachinesForArea(all, areaId));
      // Today's / latest FPA status per machine, derived from real
      // inspection rows (area-filtered when an area is selected).
      // Failure here must not block machine selection — status then
      // reads "unavailable", never a fabricated value.
      try {
        const iq = new URLSearchParams({ limit: '100' });
        if (areaId) iq.set('area_id', areaId);
        const insp = await api<any>(`/inspections?${iq.toString()}`);
        setLatestByMachine(latestInspectionByMachine(insp.data ?? insp ?? []));
        setStatusKnown(true);
      } catch { setStatusKnown(false); }
      // FPA validity / release-gate badge per machine (one bulk call).
      // Failure only hides the badge — never blocks machine selection
      // and never fabricates a validity state.
      try {
        const rows = await fetchReleaseStatus();
        setGateByMachine(Object.fromEntries(rows.map((r) => [r.machine_id, r])));
      } catch { setGateByMachine({}); }
    } catch (e: any) { setError(safeErrorMessage(e)); } finally { setLoading(false); }
  }, [areaId]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  // Hooks must run before any conditional return (React #310 when canInspect
  // flips after auth loads — caught in live screenshot flow 2026-12-26).
  // Search index built once per machine load: a keystroke then only
  // runs includes() over ready lowercase strings instead of rebuilding
  // + lowercasing a haystack (and re-cleaning names) for every machine.
  const searchIndex = useMemo(() => {
    const index = new Map<string, { haystack: string; cleanName: string; needsConfirm: boolean }>();
    for (const m of machines) {
      const clean = cleanMachineDisplayName(m.name);
      index.set(m.id, {
        haystack: `${m.name} ${m.code ?? ''}`.toLowerCase(),
        cleanName: clean.name, needsConfirm: clean.needsConfirm,
      });
    }
    return index;
  }, [machines]);
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return machines;
    return machines.filter((m) => searchIndex.get(m.id)?.haystack.includes(needle));
  }, [machines, q, searchIndex]);
  const summary = useMemo(() => {
    if (!statusKnown) return '';
    // Localized form of machineFpaSummary buckets (same counting rules
    // and order; unknown server statuses keep their canonical token).
    const counts: Record<string, number> = {
      approved: 0, rejected: 0, review: 0, draft: 0, noRecent: 0,
    };
    const unknown = new Map<string, number>();
    for (const m of filtered) {
      const { status } = machineFpaStatus(m.id, latestByMachine);
      if (!status) counts.noRecent += 1;
      else if (status === 'APPROVED') counts.approved += 1;
      else if (status === 'REJECTED') counts.rejected += 1;
      else if (status === 'DRAFT') counts.draft += 1;
      else if (status === 'UNDER_REVIEW' || status === 'PENDING' || status === 'SUBMITTED') counts.review += 1;
      else {
        const label = status.toLowerCase().replace(/_/g, ' ');
        unknown.set(label, (unknown.get(label) ?? 0) + 1);
      }
    }
    const parts = [
      counts.approved ? t('machines.summaryApproved', { count: counts.approved }) : '',
      counts.rejected ? t('machines.summaryRejected', { count: counts.rejected }) : '',
      counts.review ? t('machines.summaryReview', { count: counts.review }) : '',
      counts.draft ? t('machines.summaryDraft', { count: counts.draft }) : '',
      counts.noRecent ? t('machines.summaryNoRecent', { count: counts.noRecent }) : '',
      ...[...unknown.entries()].map(([label, n]) => `${n} ${label}`),
    ];
    return parts.filter(Boolean).join(' · ');
  }, [statusKnown, filtered, latestByMachine, t]);
  const namesNeedConfirm = useMemo(
    () => machines.some((m) => searchIndex.get(m.id)?.needsConfirm),
    [machines, searchIndex]);
  // Per-machine FPA status resolved once per inspection load, not per
  // row per render (machineFpaStatus formats IST dates each call).
  const fpaByMachine = useMemo(() => {
    const map = new Map<string, ReturnType<typeof machineFpaStatus>>();
    for (const m of machines) map.set(m.id, machineFpaStatus(m.id, latestByMachine));
    return map;
  }, [machines, latestByMachine]);
  const pick = useCallback((m: Machine) => {
    setDraft({ localId: newId('draft'), machine: m, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), clientInspectionId: newUuid(), updatedAt: Date.now() });
    router.push('/part-info');
  }, [router, setDraft]);
  const filteredLength = filtered.length;
  const renderItem = useCallback(({ item, index }: { item: Machine; index: number }) => (
    <MachineRow item={item} first={index === 0} last={index === filteredLength - 1}
      cleanName={searchIndex.get(item.id)?.cleanName ?? item.name}
      areaName={areaName} statusKnown={statusKnown}
      fpa={fpaByMachine.get(item.id) ?? { kind: 'none' as const, status: null, caption: 'No recent FPA' }}
      gate={gateByMachine[item.id] ?? null}
      onPick={pick} t={t} lang={lang} />
  ), [filteredLength, searchIndex, areaName, statusKnown, fpaByMachine, gateByMachine, pick, t, lang]);
  if (!canInspect) { const blocked = inspectBlockedCopy(user); return <Screen><BlockedState icon="lock" title={t(blocked.kind === 'admin' ? 'flow.blockedAdminTitle' : 'flow.blockedRestrictedTitle')} hint={t(blocked.kind === 'admin' ? 'flow.blockedAdminHint' : 'flow.blockedRestrictedHint')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>; }
  return (
    <Screen><ScreenHeader title={t('machines.title')} right={
      <View accessible accessibilityLabel={t('machines.stationsShown', { count: filtered.length })}
        style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6, flexShrink: 0 }}>
        <Text maxFontSizeMultiplier={1.2} style={{ color: C.text, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'] }}>{t('machines.stations', { count: filtered.length })}</Text>
      </View>} /><FlatList data={filtered} keyExtractor={keyExtractor}
      keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      initialNumToRender={12} maxToRenderPerBatch={10} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={C.muted} />}
      ListHeaderComponent={<>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 16, minHeight: 52, marginBottom: S.sm }}>
          <Icon name="search" size={19} color={C.muted} />
          <TextInput accessibilityLabel={t('machines.searchA11y')} value={q} onChangeText={setQ}
            placeholder={t('machines.searchPlaceholder')} placeholderTextColor={C.faint}
            autoCapitalize="none" autoCorrect={false} returnKeyType="search"
            style={[{ flex: 1, color: C.text, fontSize: 15.5, minHeight: 48, paddingVertical: 0 }, WEB_NO_OUTLINE]} />
          {q ? (
            <Pressable accessibilityRole="button" accessibilityLabel={t('flow.clearSearch')} onPress={() => setQ('')}
              style={({ pressed }) => ({ minHeight: 48, minWidth: 48, alignItems: 'center', justifyContent: 'center', marginRight: -12, opacity: pressed ? 0.8 : 1 })}>
              <Icon name="x" size={18} color={C.muted} />
            </Pressable>) : null}
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel={t('flow.scanMachineQr')} onPress={() => router.push('/(tabs)/scan')}
          style={({ pressed }) => ({ minHeight: 48, borderRadius: 999, backgroundColor: C.primary, flexDirection: 'row', alignItems: 'center', gap: 10, paddingLeft: 20, paddingRight: 6, marginBottom: S.sm, opacity: pressed ? 0.9 : 1 })}>
          <Icon name="qr" size={22} color={C.onPrimary} />
          <Text style={{ color: C.onPrimary, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600', flex: 1 }}>{t('flow.scanMachineQr')}</Text>
          <View style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="arrowRight" size={18} color={C.lime} />
          </View>
        </Pressable>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, marginBottom: S.sm, paddingHorizontal: 2 }}>
          <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', flex: 1, minWidth: 0 }} numberOfLines={2}>{areaName || t('machines.allAreas')}</Text>
          {summary ? <Text style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], flex: 1, minWidth: 0, textAlign: 'right' }} numberOfLines={2}>{summary}</Text> : null}
        </View>
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
      </>}
      ListFooterComponent={namesNeedConfirm && filtered.length ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, borderRadius: 14, paddingHorizontal: 14, paddingVertical: 11, marginTop: S.sm }}>
          <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C.amber, flexShrink: 0 }} />
          <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', flex: 1 }}>{t('machines.amberDotNote')}</Text>
        </View>) : null}
      ListEmptyComponent={loading ? <><Skeleton height={76} /><Skeleton height={76} /></> : error ? null : <EmptyState icon="machine" title={t('machines.emptyTitle')} hint={t('machines.emptyHint')} actionTitle={t('common.retry')} onAction={load} />}
      renderItem={renderItem} /></Screen>
  );
}
