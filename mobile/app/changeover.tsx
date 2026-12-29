/** Changeover Clearance (Phase 4) — stack route, 5 tabs unchanged.
 * 4-step wizard: 1 clear old line, 2 barcode guard (reuses the
 * existing Scanner; old-part/duplicate/unregistered/wrong-revision
 * scans show a bold red warning), 3 setup checks + proof photos
 * (camera), 4 four-eyes QE/QM sign-off. Clearing raises an FPA
 * requirement — it never approves the first piece. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto } from '../src/lib/photoCompress';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import {
  canClearChangeover, canCreateChangeover,
} from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, SectionTitle, Skeleton, StatusPill,
} from '../src/components/ui';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import { Icon } from '../src/components/icons';
import { Scanner } from '../src/components/scanner';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  ChangeoverRecord, MANDATORY_CHECKS, PhotoKind,
  blockChangeover, clearChangeover, createChangeover,
  fetchChangeovers, patchChecks, unblockChangeover,
  uploadChangeoverPhoto,
  verifyBarcode, wizardStep,
} from '../src/lib/changeover';
import type { TranslationKey, Translator } from '../src/i18n';

const CHECK_KEYS: Record<string, TranslationKey> = {
  old_stock_removed: 'changeover.check.old_stock_removed',
  bins_labels_purged: 'changeover.check.bins_labels_purged',
  mould_tool_verified: 'changeover.check.mould_tool_verified',
  material_verified: 'changeover.check.material_verified',
  poka_yoke_checked: 'changeover.check.poka_yoke_checked',
};
const PHOTO_KEYS: Record<PhotoKind, TranslationKey> = {
  EMPTY_LINE: 'changeover.photo.EMPTY_LINE',
  NEW_LABEL: 'changeover.photo.NEW_LABEL',
  TOOL_SETUP: 'changeover.photo.TOOL_SETUP',
};
/** Localized clear-blocker label (mirrors lib blockerLabel). */
function blockerText(blocker: string, t: Translator): string {
  if (blocker.startsWith('check:')) {
    const key = CHECK_KEYS[blocker.slice(6)];
    return key ? t(key) : blocker;
  }
  switch (blocker) {
    case 'barcode_match_ok': return t('changeover.blockerBarcode');
    case 'photo:EMPTY_LINE': return t('changeover.blockerEmptyLine');
    case 'photo:NEW_LABEL': return t('changeover.blockerNewLabel');
    case 'photos:min_2': return t('changeover.blockerMinPhotos');
    case 'status:BLOCKED': return t('changeover.blockerBlocked');
    default: return blocker;
  }
}

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
const PHOTO_KINDS: PhotoKind[] = [
  'EMPTY_LINE', 'NEW_LABEL', 'TOOL_SETUP',
];
const STEP_TITLE_KEYS: TranslationKey[] = [
  'changeover.step1', 'changeover.step2', 'changeover.step3',
  'changeover.step4',
];
/** Register filter buckets are disjoint: Open excludes Blocked
 * (server is_open includes BLOCKED), so KPI/segmented counts
 * partition the loaded records without double-counting. */
type RegisterFilter = 'ALL' | 'OPEN' | 'BLOCKED' | 'CLEARED';
const inBucket = (r: ChangeoverRecord, f: RegisterFilter) =>
  f === 'ALL' ? true
    : f === 'OPEN' ? r.is_open && r.status !== 'BLOCKED'
    : r.status === f;

interface MachineRow { id: string; code: string; name: string }
interface PartRow {
  id: string; part_number: string;
  revisions?: { id: string; revision_code: string }[];
}

export default function Changeover() {
  const { user, t } = useApp();
  const router = useRouter();
  const { isDaylight } = useTheme();
  const insets = useSafeAreaInsets();
  const [filter, setFilter] = useState<RegisterFilter>('ALL');
  const [records, setRecords] = useState<ChangeoverRecord[] | null>(
    null);
  const [detail, setDetail] = useState<ChangeoverRecord | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [barcodeError, setBarcodeError] = useState<string | null>(
    null);
  const [blockReason, setBlockReason] = useState('');
  const [creating, setCreating] = useState(false);
  const [machines, setMachines] = useState<MachineRow[]>([]);
  const [parts, setParts] = useState<PartRow[]>([]);
  const [form, setForm] = useState({
    machine_id: '', from_part_id: '', to_part_id: '',
  });

  const load = useCallback(async () => {
    try {
      const list = await fetchChangeovers();
      setRecords(list.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      if (records === null) setRecords([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openCreate = async () => {
    setCreating(true);
    try {
      const [m, p] = await Promise.all([
        api<{ data: MachineRow[] }>(
          '/machines?page_size=200&is_active=true'),
        api<{ data: PartRow[] }>('/parts?page_size=200'),
      ]);
      setMachines(m.data ?? []);
      setParts(p.data ?? []);
    } catch (e: any) {
      showAlert(t('changeover.couldNotLoadMasters'), safeErrorMessage(e));
    }
  };

  const create = async () => {
    const toPart = parts.find((p) => p.id === form.to_part_id);
    const fromPart = parts.find((p) => p.id === form.from_part_id);
    const toRev = toPart?.revisions?.[0];
    if (!form.machine_id || !toPart || !toRev) {
      showAlert(t('changeover.selectMachinePart'),
        t('changeover.selectMachinePartBody'));
      return;
    }
    setBusy(true);
    try {
      const record = await createChangeover({
        client_event_id: `co-${Date.now().toString(36)}-`
          + Math.random().toString(36).slice(2, 10),
        machine_id: form.machine_id,
        from_part_id: fromPart?.id ?? null,
        from_part_rev_id: fromPart?.revisions?.[0]?.id ?? null,
        to_part_id: toPart.id, to_part_rev_id: toRev.id,
      });
      setCreating(false);
      setDetail(record);
      load();
    } catch (e: any) {
      showAlert(t('changeover.couldNotStart'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const onBarcode = async (code: string) => {
    if (!detail || busy) return;
    setBusy(true);
    try {
      const record = await verifyBarcode(detail.id, code.trim());
      setDetail(record);
      setBarcodeError(null);
      showAlert(t('changeover.barcodeVerified'),
        t('changeover.barcodeVerifiedBody'));
    } catch (e: any) {
      // Bold red warning card stays on screen until a good scan.
      setBarcodeError(safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const toggleCheck = async (key: typeof MANDATORY_CHECKS[number],
                             value: boolean) => {
    if (!detail) return;
    try {
      setDetail(await patchChecks(detail.id, { [key]: value }));
    } catch (e: any) {
      showAlert(t('changeover.couldNotSaveCheck'), safeErrorMessage(e));
    }
  };

  const capturePhoto = async (kind: PhotoKind) => {
    if (!detail) return;
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    const result = perm.granted
      ? await ImagePicker.launchCameraAsync({ quality: 0.85 })
      : await ImagePicker.launchImageLibraryAsync({
          mediaTypes: ['images'], quality: 0.85 });
    if (result.canceled || !result.assets[0]) return;
    setBusy(true);
    try {
      const uri = await compressEvidencePhoto(
        result.assets[0].uri, result.assets[0].width);
      setDetail(await uploadChangeoverPhoto(detail.id, kind, uri));
    } catch (e: any) {
      showAlert(t('changeover.photoUploadFailed'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const clear = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      const record = await clearChangeover(detail.id);
      setDetail(record);
      showAlert(t('changeover.setupCleared'),
        t('changeover.setupClearedBody'));
      load();
    } catch (e: any) {
      showAlert(t('changeover.cannotClear'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const unblock = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      setDetail(await unblockChangeover(detail.id));
      load();
    } catch (e: any) {
      showAlert(t('changeover.couldNotUnblock'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const block = async () => {
    if (!detail || !blockReason.trim()) return;
    setBusy(true);
    try {
      setDetail(await blockChangeover(detail.id,
        blockReason.trim()));
      setBlockReason('');
      load();
    } catch (e: any) {
      showAlert(t('changeover.couldNotBlock'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const step = detail ? wizardStep(detail) : 1;
  const isRequester = !!detail && !!user
    && detail.requested_by === user.id;
  const canCreate = canCreateChangeover(user);
  // KPI + segmented counts come from the loaded records only —
  // never invented, never presented as a server total.
  const counts: Record<RegisterFilter, number> = {
    ALL: records?.length ?? 0,
    OPEN: (records ?? []).filter((r) => inBucket(r, 'OPEN')).length,
    BLOCKED: (records ?? [])
      .filter((r) => inBucket(r, 'BLOCKED')).length,
    CLEARED: (records ?? [])
      .filter((r) => inBucket(r, 'CLEARED')).length,
  };
  const visible = (records ?? [])
    .filter((r) => inBucket(r, filter));

  return (
    <Screen>
      {/* Shared industrial header: 38 back, title/subtitle, and the
          single lime +Start CTA (create roles, register view only). */}
      <View style={{ flexDirection: 'row', alignItems: 'center',
        gap: 10, paddingHorizontal: S.md,
        paddingTop: insets.top + 8, paddingBottom: 6 }}>
        <Pressable accessibilityRole="button"
          accessibilityLabel={t('qms.goBack')} hitSlop={6}
          onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38,
            borderRadius: 12, backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, alignItems: 'center',
            justifyContent: 'center', flexShrink: 0,
            opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1}
            style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', letterSpacing: -0.35,
              ...text(19, 24) }}>
            {t('changeover.title')}
          </Text>
          <Text numberOfLines={1}
            style={{ color: C.muted, ...text(10.5, 14) }}>
            {t('changeover.subtitle')}
          </Text>
        </View>
        {canCreate && !detail && !creating ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={t('changeover.startA11y')} hitSlop={6} onPress={openCreate}
            style={({ pressed }) => ({ flexDirection: 'row',
              alignItems: 'center', gap: 4, minHeight: 38,
              borderRadius: 12, paddingHorizontal: 12, flexShrink: 0,
              backgroundColor: '#DCFF00', borderWidth: 1,
              borderColor: '#DCFF00',
              opacity: pressed ? 0.85 : 1 })}>
            <Icon name="plus" size={15} color="#121412" />
            <Text style={{ color: '#121412',
              fontFamily: FONT.semibold, fontWeight: '600',
              ...text(13, 17) }}>{t('changeover.start')}</Text>
          </Pressable>
        ) : null}
      </View>
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
      }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}

        {!detail && !creating ? (
          <>
            {records === null ? <Skeleton height={120} /> : null}
            {records ? (
              <>
                {/* KPI strip — real counts from loaded records. */}
                <View accessible
                  accessibilityLabel={t('changeover.kpiA11y', {
                    open: counts.OPEN, blocked: counts.BLOCKED,
                    cleared: counts.CLEARED })}
                  style={{ flexDirection: 'row', backgroundColor: C.card,
                    borderWidth: 1, borderColor: C.border,
                    borderRadius: 16, paddingVertical: 12 }}>
                  {([
                    { label: t('changeover.kpiOpen'), value: counts.OPEN,
                      color: C.text, dot: C.amber },
                    { label: t('changeover.kpiBlocked'), value: counts.BLOCKED,
                      color: counts.BLOCKED ? C.ngDark : C.muted,
                      dot: C.ng },
                    { label: t('changeover.kpiCleared'), value: counts.CLEARED,
                      color: counts.CLEARED ? C.okDark : C.muted,
                      dot: C.ok },
                  ] as const).map((k, i) => (
                    <View key={k.label} style={{ flex: 1,
                      paddingHorizontal: 14,
                      borderLeftWidth: i ? 1 : 0,
                      borderLeftColor: C.border }}>
                      <View style={{ flexDirection: 'row',
                        alignItems: 'center', gap: 5 }}>
                        <View style={{ width: 6, height: 6,
                          borderRadius: 3, backgroundColor: k.dot }} />
                        <Text style={{ color: C.muted,
                          fontFamily: FONT.mono, letterSpacing: 0.8,
                          ...text(9.5, 13) }}>{k.label}</Text>
                      </View>
                      <Text style={{ color: k.color,
                        fontFamily: FONT.heading, fontWeight: '700',
                        fontVariant: ['tabular-nums'],
                        ...text(20, 25) }}>{k.value}</Text>
                    </View>
                  ))}
                </View>
                {/* Segmented filter — shared industrial track. */}
                <View style={{ flexDirection: 'row', borderRadius: 12,
                  backgroundColor: isDaylight ? '#E8ECE4' : '#101210',
                  borderWidth: 1, borderColor: C.border,
                  padding: 3, gap: 3 }}>
                  {([
                    { key: 'ALL', label: t('changeover.filterAll') },
                    { key: 'OPEN', label: t('changeover.filterOpen') },
                    { key: 'BLOCKED', label: t('changeover.filterBlocked') },
                    { key: 'CLEARED', label: t('changeover.filterCleared') },
                  ] as const).map((f) => {
                    const active = filter === f.key;
                    return (
                      <Pressable key={f.key} accessibilityRole="button"
                        accessibilityLabel={t('changeover.filterA11y', {
                          label: f.label, count: counts[f.key] })}
                        accessibilityState={{ selected: active }}
                        hitSlop={{ top: 6, bottom: 6 }}
                        onPress={() => setFilter(f.key)}
                        style={({ pressed }) => ({ flex: 1,
                          minHeight: 36, borderRadius: 9,
                          flexDirection: 'row', alignItems: 'center',
                          justifyContent: 'center', gap: 5,
                          paddingHorizontal: 4,
                          backgroundColor: active
                            ? (isDaylight ? '#121412' : '#DCFF00')
                            : 'transparent',
                          opacity: pressed ? 0.85 : 1 })}>
                        <Text numberOfLines={1}
                          maxFontSizeMultiplier={1.2}
                          style={{ color: active
                              ? (isDaylight ? '#FFFFFF' : '#121412')
                              : C.muted,
                            fontFamily: FONT.semibold,
                            fontWeight: '600', ...text(11.5, 15) }}>
                          {f.label}
                        </Text>
                        <View style={{ borderRadius: 5,
                          paddingHorizontal: 5, paddingVertical: 1,
                          flexShrink: 0, backgroundColor: active
                            ? (isDaylight ? '#DCFF00' : '#121412')
                            : C.surfaceMuted }}>
                          <Text numberOfLines={1}
                            maxFontSizeMultiplier={1.2}
                            style={{ color: active
                                ? (isDaylight ? '#121412' : '#DCFF00')
                                : C.muted,
                              fontFamily: FONT.heading,
                              fontWeight: '700',
                              fontVariant: ['tabular-nums'],
                              ...text(11, 14) }}>
                            {counts[f.key]}
                          </Text>
                        </View>
                      </Pressable>
                    );
                  })}
                </View>
              </>
            ) : null}
            {records && visible.length === 0 ? (
              records.length === 0 ? (
                <EmptyState icon="change4m"
                  title={t('changeover.emptyTitle')}
                  hint={canCreate
                    ? t('changeover.emptyHintCreate')
                    : t('changeover.emptyHintNone')} />
              ) : (
                <EmptyState icon="change4m"
                  title={t('changeover.emptyFilterTitle', {
                    filter: t(filter === 'OPEN'
                      ? 'changeover.filterOpen'
                      : filter === 'BLOCKED'
                        ? 'changeover.filterBlocked'
                        : 'changeover.filterCleared').toLowerCase() })}
                  hint={t('changeover.emptyFilterHint')} />
              )
            ) : null}
            {visible.map((r) => {
              const ws = wizardStep(r);
              const cleared = r.status === 'CLEARED';
              const blocked = r.status === 'BLOCKED';
              const checksDone = MANDATORY_CHECKS
                .filter((k) => r.checks?.[k]).length;
              // Revision dedupe: the lime chip carries the new-part
              // revision once; the old revision shows only if it
              // differs from it.
              const showFromRev = !!r.from_revision_code
                && r.from_revision_code !== r.to_revision_code;
              return (
                <Pressable key={r.id} accessibilityRole="button"
                  accessibilityLabel={t(r.is_open
                    ? 'changeover.resumeA11y' : 'changeover.viewA11y', {
                    number: r.clearance_number,
                    status: r.status.replace(/_/g, ' ')
                      .toLowerCase() })}
                  onPress={() => { setDetail(r);
                    setBarcodeError(null); }}
                  style={({ pressed }) => ({
                    opacity: pressed ? 0.92 : 1,
                    transform: [{ scale: pressed ? 0.988 : 1 }] })}>
                  <View style={{ backgroundColor: C.card,
                    borderWidth: 1,
                    borderColor: blocked ? C.ng : C.border,
                    borderRadius: 16, padding: 14 }}>
                    <View style={{ flexDirection: 'row',
                      alignItems: 'flex-start', gap: S.sm }}>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Text numberOfLines={1}
                          style={{ color: C.text,
                            fontFamily: FONT.mono, fontWeight: '700',
                            ...text(15, 19) }}>
                          {r.clearance_number}
                        </Text>
                        <View style={{ flexDirection: 'row',
                          alignItems: 'center', gap: 5, marginTop: 2 }}>
                          <Icon name="machine" size={13}
                            color={C.neutralIcon} />
                          <Text numberOfLines={1}
                            style={{ color: C.muted, flexShrink: 1,
                              fontFamily: FONT.semibold,
                              fontWeight: '600', ...text(12.5, 16) }}>
                            {r.machine_code ?? '—'}
                          </Text>
                        </View>
                      </View>
                      <StatusPill status={r.status} />
                    </View>
                    {/* Route chip: old part -> new part, Rev in lime. */}
                    <View style={{ flexDirection: 'row',
                      alignItems: 'center', flexWrap: 'wrap', gap: 6,
                      marginTop: 10, borderRadius: 10,
                      backgroundColor: C.surfaceMuted,
                      paddingHorizontal: 10, paddingVertical: 8 }}>
                      <Text numberOfLines={1}
                        style={{ color: C.muted, flexShrink: 1,
                          fontFamily: FONT.semibold, fontWeight: '600',
                          ...text(13, 17) }}>
                        {r.from_part_number ?? '—'}
                        {showFromRev
                          ? ` ${t('changeover.rev', {
                              code: r.from_revision_code ?? '' })}`
                          : ''}
                      </Text>
                      <Icon name="arrowRight" size={14}
                        color={C.neutralIcon} />
                      <Text numberOfLines={1}
                        style={{ color: C.text, flexShrink: 1,
                          fontFamily: FONT.heading, fontWeight: '700',
                          ...text(13, 17) }}>
                        {r.to_part_number ?? '—'}
                      </Text>
                      {r.to_revision_code ? (
                        <View style={{ borderRadius: 6,
                          paddingHorizontal: 6, paddingVertical: 2,
                          flexShrink: 0,
                          backgroundColor: '#DCFF00' }}>
                          <Text numberOfLines={1}
                            maxFontSizeMultiplier={1.2}
                            style={{ color: '#121412',
                              fontFamily: FONT.semibold,
                              fontWeight: '600', ...text(10.5, 14) }}>
                            {t('changeover.rev',
                              { code: r.to_revision_code })}
                          </Text>
                        </View>
                      ) : null}
                    </View>
                    {/* 4-step progress from the real wizard state. */}
                    <View accessible
                      accessibilityLabel={cleared
                          ? t('changeover.stepsCompleteA11y')
                          : t('changeover.stepOfA11y', { step: ws,
                              title: t(STEP_TITLE_KEYS[ws - 1]) })}
                      style={{ marginTop: 10 }}>
                      <Text style={{ color: blocked
                          ? C.ngDark : C.muted,
                        fontFamily: FONT.semibold, fontWeight: '600',
                        ...text(11.5, 15) }}>
                        {cleared ? t('changeover.clearedFpa')
                          : t('changeover.stepProgress', { step: ws,
                              title: t(STEP_TITLE_KEYS[ws - 1]) })}
                      </Text>
                      <View style={{ flexDirection: 'row', gap: 4,
                        marginTop: 6 }}>
                        {STEP_TITLE_KEYS.map((title, i) => (
                          <View key={title} style={{ flex: 1,
                            height: 5, borderRadius: 3,
                            backgroundColor: cleared || i < ws - 1
                              ? C.ok
                              : i === ws - 1
                                ? (blocked ? C.ng
                                  : isDaylight ? '#121412' : '#DCFF00')
                                : C.card2 }} />
                        ))}
                      </View>
                    </View>
                    {/* Footer: barcode + checks + Resume/View. */}
                    <View style={{ flexDirection: 'row',
                      alignItems: 'center', gap: 14, marginTop: 10,
                      paddingTop: 10, borderTopWidth: 1,
                      borderTopColor: C.border }}>
                      <View style={{ flexDirection: 'row',
                        alignItems: 'center', gap: 5 }}>
                        <Icon name="barcode" size={15}
                          color={r.barcode_match_ok
                            ? C.okDark : C.amberDark} />
                        <Text style={{ color: r.barcode_match_ok
                            ? C.okDark : C.amberDark,
                          fontFamily: FONT.semibold, fontWeight: '600',
                          ...text(12, 16) }}>
                          {r.barcode_match_ok
                            ? t('changeover.barcodeVerified')
                            : t('changeover.barcodePending')}
                        </Text>
                      </View>
                      <View style={{ flexDirection: 'row',
                        alignItems: 'center', gap: 5 }}>
                        <Icon name={checksDone === MANDATORY_CHECKS.length
                            ? 'checkCircle' : 'clock'} size={15}
                          color={checksDone === MANDATORY_CHECKS.length
                            ? C.okDark : C.neutralIcon} />
                        <Text style={{ color:
                            checksDone === MANDATORY_CHECKS.length
                              ? C.okDark : C.muted,
                          fontFamily: FONT.semibold, fontWeight: '600',
                          fontVariant: ['tabular-nums'],
                          ...text(12, 16) }}>
                          {t('changeover.checksCount', {
                            done: checksDone,
                            total: MANDATORY_CHECKS.length })}
                        </Text>
                      </View>
                      <View style={{ flex: 1 }} />
                      <Text style={{ color: C.text,
                        fontFamily: FONT.semibold, fontWeight: '600',
                        ...text(13, 17) }}>
                        {r.is_open ? t('changeover.resume')
                          : t('changeover.view')}
                      </Text>
                      <Icon name="chevronRight" size={16}
                        color={C.neutralIcon} />
                    </View>
                  </View>
                </Pressable>
              );
            })}
          </>
        ) : null}

        {creating ? (
          <Card>
            <SectionTitle>{t('changeover.startTitle')}</SectionTitle>
            <Text style={{ color: C.muted, ...text(13, 17) }}>
              {t('changeover.machineLabel')}
            </Text>
            {machines.slice(0, 41).map((m) => (
              <Pressable key={m.id} accessibilityRole="button"
                accessibilityLabel={t('changeover.machineA11y', { code: m.code })}
                accessibilityState={{
                  selected: form.machine_id === m.id }}
                onPress={() => setForm({ ...form, machine_id: m.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.machine_id === m.id ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.machine_id === m.id
                    ? t('changeover.selected') : ''}
                  {m.code} — {m.name}
                </Text>
              </Pressable>
            ))}
            <Text style={{ color: C.muted, marginTop: 8,
              ...text(13, 17) }}>{t('changeover.oldPart')}</Text>
            {parts.map((p) => (
              <Pressable key={`from-${p.id}`} accessibilityRole="button"
                accessibilityLabel={t('changeover.oldPartA11y', { part: p.part_number })}
                onPress={() => setForm({
                  ...form, from_part_id: p.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.from_part_id === p.id
                    ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.from_part_id === p.id
                    ? t('changeover.selected') : ''}
                  {p.part_number}
                </Text>
              </Pressable>
            ))}
            <Text style={{ color: C.muted, marginTop: 8,
              ...text(13, 17) }}>{t('changeover.newPart')}</Text>
            {parts.map((p) => (
              <Pressable key={`to-${p.id}`} accessibilityRole="button"
                accessibilityLabel={t('changeover.newPartA11y', { part: p.part_number })}
                onPress={() => setForm({ ...form, to_part_id: p.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.to_part_id === p.id ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.to_part_id === p.id
                    ? t('changeover.selected') : ''}
                  {p.part_number}
                </Text>
              </Pressable>
            ))}
            <PrimaryButton title={t('changeover.startClearance')} loading={busy}
              disabled={!form.machine_id || !form.to_part_id}
              onPress={create} />
            <View style={{ marginTop: 8 }}>
              <GhostButton title={t('common.cancel')}
                onPress={() => setCreating(false)} />
            </View>
          </Card>
        ) : null}

        {detail ? (
          <>
            <GhostButton title={t('changeover.backToRegister')}
              onPress={() => { setDetail(null); load(); }} />
            <Card>
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', ...text(18, 22) }}>
                {detail.clearance_number} · {detail.machine_code}
              </Text>
              <Text style={{ color: C.muted, ...text(14, 18) }}>
                {t('changeover.routeTo', {
                  from: detail.from_part_number ?? '—',
                  to: detail.to_part_number ?? '—' })}
                {detail.to_revision_code
                  ? ` (${detail.to_revision_code})` : ''} ·{' '}
                {detail.status.replace(/_/g, ' ')}
              </Text>
              <View style={{ flexDirection: 'row', gap: 6,
                marginTop: 10, flexWrap: 'wrap' }}>
                {STEP_TITLE_KEYS.map((title, i) => (
                  <View key={title} style={{
                    borderRadius: 999, paddingHorizontal: 10,
                    paddingVertical: 5,
                    backgroundColor: step === i + 1
                      ? C.amberBg : C.surfaceMuted,
                  }}>
                    <Text style={{
                      color: step === i + 1 ? C.amberDark : C.muted,
                      fontFamily: FONT.semibold, fontWeight: '600',
                      ...text(12, 15) }}>
                      {t('changeover.stepChip',
                        { n: i + 1, title: t(title) })}
                    </Text>
                  </View>
                ))}
              </View>
            </Card>

            {barcodeError ? (
              <Card style={{ borderColor: C.ng }}>
                <View style={{ flexDirection: 'row', gap: 8,
                  alignItems: 'center' }}>
                  <Icon name="alertTriangle" size={24} color={C.ng} />
                  <Text style={{ color: C.ng, flex: 1,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(16, 20) }}>
                    {t('changeover.wrongBarcode')}
                  </Text>
                </View>
                <Text style={{ color: C.text, marginTop: 6,
                  ...text(14, 18) }}>
                  {barcodeError}
                </Text>
              </Card>
            ) : null}

            {detail.is_open && canCreateChangeover(user)
              && !detail.barcode_match_ok ? (
              <Card>
                <SectionTitle>{t('changeover.scanStepTitle')}</SectionTitle>
                <Text style={{ color: C.muted, ...text(13, 17) }}>
                  {t('changeover.scanHint')}
                </Text>
                <Scanner
                  hint={t('changeover.scannerHint')}
                  manualLabel={t('changeover.manualLabel')}
                  onCode={(code) => onBarcode(code)} />
              </Card>
            ) : null}
            {detail.barcode_match_ok ? (
              <Card>
                <Text style={{ color: C.okDark,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(14, 18) }}>
                  {t('changeover.barcodeVerifiedWith', {
                    code: detail.scanned_new_barcode ?? '' })}
                </Text>
              </Card>
            ) : null}

            {detail.is_open && canCreateChangeover(user) ? (
              <Card>
                <SectionTitle>{t('changeover.checksStepTitle')}</SectionTitle>
                {MANDATORY_CHECKS.map((key) => (
                  <Pressable key={key} accessibilityRole="checkbox"
                    accessibilityLabel={t(CHECK_KEYS[key])}
                    accessibilityState={{
                      checked: detail.checks[key] }}
                    onPress={() => toggleCheck(
                      key, !detail.checks[key])}
                    style={{ minHeight: 52, flexDirection: 'row',
                      alignItems: 'center', gap: 10 }}>
                    <Icon
                      name={detail.checks[key]
                        ? 'checkCircle' : 'clock'}
                      size={22}
                      color={detail.checks[key]
                        ? C.okDark : C.muted} />
                    <Text style={{ color: C.text, flex: 1,
                      ...text(15, 19) }}>
                      {t(CHECK_KEYS[key])}
                    </Text>
                  </Pressable>
                ))}
                {PHOTO_KINDS.map((kind) => {
                  const count = detail.photos.filter(
                    (p) => p.photo_kind === kind).length;
                  return (
                    <View key={kind} style={{ marginTop: 8 }}>
                      <GhostButton
                        title={count
                          ? t('changeover.photoCount', {
                              label: t(PHOTO_KEYS[kind]), count })
                          : t(PHOTO_KEYS[kind])}
                        icon="camera"
                        onPress={() => capturePhoto(kind)} />
                    </View>
                  );
                })}
              </Card>
            ) : null}

            {detail.is_open ? (
              <Card>
                <SectionTitle>{t('changeover.signStepTitle')}</SectionTitle>
                {detail.clear_blockers.length > 0 ? (
                  <Text style={{ color: C.muted, ...text(14, 18) }}>
                    {t('changeover.stillNeeded', {
                      list: detail.clear_blockers
                        .map((b) => blockerText(b, t)).join(', ') })}
                  </Text>
                ) : (
                  <Text style={{ color: C.muted, ...text(14, 18) }}>
                    {t('changeover.allGates')}
                  </Text>
                )}
                {canClearChangeover(user) ? (
                  <>
                    <View style={{ marginTop: 10 }}>
                      <PrimaryButton title={t('changeover.clearSetup')} icon="check"
                        loading={busy}
                        disabled={!detail.can_clear || isRequester}
                        onPress={clear} />
                    </View>
                    {isRequester ? (
                      <Text style={{ color: C.muted, marginTop: 6,
                        ...text(13, 17) }}>
                        {t('changeover.requesterNote')}
                      </Text>
                    ) : null}
                    {detail.status === 'BLOCKED' ? (
                      <View style={{ marginTop: 8 }}>
                        <GhostButton title={t('changeover.unblockLine')}
                          onPress={unblock} />
                      </View>
                    ) : null}
                    <Field label={t('changeover.blockReason')} value={blockReason}
                      onChangeText={setBlockReason}
                      placeholder={t('changeover.blockReasonPlaceholder')} />
                    <GhostButton title={t('changeover.blockLine')} danger
                      onPress={block} />
                  </>
                ) : (
                  <Text style={{ color: C.muted, marginTop: 6,
                    ...text(13, 17) }}>
                    {t('changeover.cannotClearNote')}
                  </Text>
                )}
              </Card>
            ) : null}
            {detail.status === 'CLEARED' ? (
              <Card>
                <Text style={{ color: C.okDark,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {t('changeover.clearedNote')}
                </Text>
              </Card>
            ) : null}
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
