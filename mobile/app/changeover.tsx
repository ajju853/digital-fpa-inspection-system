/** Changeover Clearance (Phase 4) — stack route, 5 tabs unchanged.
 * 4-step wizard: 1 clear old line, 2 barcode guard (reuses the
 * existing Scanner; old-part/duplicate/unregistered/wrong-revision
 * scans show a bold red warning), 3 setup checks + proof photos
 * (camera), 4 four-eyes QE/QM sign-off. Clearing raises an FPA
 * requirement — it never approves the first piece. */
import React, { useCallback, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto } from '../src/lib/photoCompress';
import { api } from '../src/lib/api';
import { fetchAllPages } from '../src/lib/pagination';
import { useApp } from '../src/lib/store';
import {
  canClearChangeover, canCreateChangeover, canViewChangeover,
} from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, GhostButton, PrimaryButton,
  Screen, ScreenHeader, Skeleton, StatusPill,
} from '../src/components/ui';
import { cleanPartDisplayName, currentRevision } from '../src/lib/parts';
import { WEB_NO_OUTLINE, keyboardBehavior } from '../src/lib/layout';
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
  id: string; part_number: string; name?: string;
  revisions?: { id: string; revision_code: string;
    is_current?: boolean }[];
}


const STEP_SHORT_KEYS: TranslationKey[] = [
  'changeover.stepShort1', 'changeover.stepShort2',
  'changeover.stepShort3', 'changeover.stepShort4',
];

/** Card header: title left, honest count/state badge right. */
function CardHead({ title, badge, done }: {
  title: string; badge: string; done?: boolean;
}) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center',
      gap: 8 }}>
      <Text numberOfLines={1} style={{ flex: 1, minWidth: 0,
        color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', ...text(15, 19) }}>{title}</Text>
      <View style={{ borderRadius: 999, paddingHorizontal: 9,
        paddingVertical: 3, flexShrink: 0,
        backgroundColor: done ? C.okBg : C.surfaceMuted }}>
        <Text numberOfLines={1} style={{
          color: done ? C.okDark : C.muted,
          fontFamily: FONT.semibold, fontWeight: '600',
          fontVariant: ['tabular-nums'], ...text(11, 14) }}>
          {badge}
        </Text>
      </View>
    </View>
  );
}

/** Grouped radio row for create-form pickers. */
function RadioRow({ selected, onPress, label, sub, badge, rev,
  a11y, first }: {
  selected: boolean; onPress: () => void; label: string;
  sub?: string; badge?: string; rev?: string; a11y: string;
  first?: boolean;
}) {
  return (
    <Pressable accessibilityRole="radio" accessibilityLabel={a11y}
      accessibilityState={{ selected }} onPress={onPress}
      style={({ pressed }) => ({ minHeight: 52,
        flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: 12, paddingVertical: 8,
        borderTopWidth: first ? 0 : 1, borderTopColor: C.border,
        backgroundColor: selected ? C.primaryTint : C.card,
        opacity: pressed ? 0.88 : 1 })}>
      <View style={{ width: 20, height: 20, borderRadius: 10,
        flexShrink: 0, alignItems: 'center',
        justifyContent: 'center', borderWidth: 1.5,
        borderColor: selected ? '#121412' : C.muted,
        backgroundColor: selected ? '#121412' : 'transparent' }}>
        {selected ? <View style={{ width: 8, height: 8,
          borderRadius: 4, backgroundColor: '#DCFF00' }} /> : null}
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text numberOfLines={1} style={{ color: C.text,
          fontFamily: FONT.mono, fontWeight: '700',
          ...text(13.5, 17) }}>{label}</Text>
        {sub ? (
          <Text numberOfLines={1} style={{ color: C.muted,
            ...text(12, 15) }}>{sub}</Text>
        ) : null}
      </View>
      {badge ? (
        <View style={{ borderRadius: 999, paddingHorizontal: 8,
          paddingVertical: 3, flexShrink: 0,
          backgroundColor: C.amberBg }}>
          <Text style={{ color: C.amberDark,
            fontFamily: FONT.semibold, fontWeight: '600',
            ...text(10.5, 13) }}>{badge}</Text>
        </View>
      ) : null}
      {rev ? (
        <View style={{ borderRadius: 6, paddingHorizontal: 6,
          paddingVertical: 2, flexShrink: 0,
          backgroundColor: '#DCFF00' }}>
          <Text style={{ color: '#121412',
            fontFamily: FONT.semibold, fontWeight: '600',
            ...text(10.5, 13) }}>{rev}</Text>
        </View>
      ) : null}
    </Pressable>
  );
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
  const [manualBarcode, setManualBarcode] = useState('');
  const [masterQuery, setMasterQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [machines, setMachines] = useState<MachineRow[]>([]);
  const [parts, setParts] = useState<PartRow[]>([]);
  const [form, setForm] = useState({
    machine_id: '', from_part_id: '', to_part_id: '',
  });

  const load = useCallback(async () => {
    if (!canViewChangeover(user)) return;
    try {
      const list = await fetchChangeovers();
      setRecords(list.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      // Keep records null on a failed first load: KPI zeros + the
      // empty state would claim 'no changeovers' for a network error.
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  // Switching records must never carry the previous record's block
  // reason / manual barcode / barcode error into the next one.
  const openDetail = (rec: ChangeoverRecord | null) => {
    setBlockReason(''); setManualBarcode(''); setBarcodeError(null);
    setDetail(rec);
  };
  const openCreate = async () => {
    setCreating(true);
    try {
      // Page-walked pickers: row 201+ must not vanish silently.
      const [m, p] = await Promise.all([
        fetchAllPages<MachineRow>((page, pageSize) =>
          api<{ data: MachineRow[]; total?: number }>(
            `/machines?page=${page}&page_size=${pageSize}&is_active=true`)),
        fetchAllPages<PartRow>((page, pageSize) =>
          api<{ data: PartRow[]; total?: number }>(
            `/parts?page=${page}&page_size=${pageSize}`)),
      ]);
      setMachines(m);
      setParts(p);
    } catch (e: any) {
      showAlert(t('changeover.couldNotLoadMasters'), safeErrorMessage(e));
    }
  };

  // Stable per create-form payload: a retry after a lost response
  // replays server-side instead of opening a duplicate changeover;
  // a changed selection is a new intent and gets a fresh id.
  const createEventRef = useRef<{ key: string; id: string } | null>(null);
  const create = async () => {
    if (busy) return;
    const toPart = parts.find((p) => p.id === form.to_part_id);
    const fromPart = parts.find((p) => p.id === form.from_part_id);
    // Current revision, never revisions[0] (oldest-first list).
    const toRev = currentRevision(toPart);
    if (!form.machine_id || !toPart || !toRev) {
      showAlert(t('changeover.selectMachinePart'),
        t('changeover.selectMachinePartBody'));
      return;
    }
    setBusy(true);
    try {
      const payloadKey = [form.machine_id, form.from_part_id,
        form.to_part_id].join('|');
      if (createEventRef.current?.key !== payloadKey) {
        createEventRef.current = {
          key: payloadKey,
          id: `co-${Date.now().toString(36)}-`
            + Math.random().toString(36).slice(2, 10),
        };
      }
      const record = await createChangeover({
        client_event_id: createEventRef.current.id,
        machine_id: form.machine_id,
        from_part_id: fromPart?.id ?? null,
        from_part_rev_id: currentRevision(fromPart)?.id ?? null,
        to_part_id: toPart.id, to_part_rev_id: toRev.id,
      });
      createEventRef.current = null;
      setCreating(false);
      openDetail(record);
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
  // Detail gate math — real server state only (5 checks + barcode
  // + 2 required photos = 8 gates).
  const detailChecksDone = detail
    ? MANDATORY_CHECKS.filter((k) => detail.checks[k]).length : 0;
  const reqPhotoKinds: PhotoKind[] = ['EMPTY_LINE', 'NEW_LABEL'];
  const detailReqPhotos = detail ? reqPhotoKinds.filter((kind) =>
    detail.photos.some((ph) => ph.photo_kind === kind)).length : 0;
  const readyGates = detailChecksDone
    + (detail?.barcode_match_ok ? 1 : 0) + detailReqPhotos;
  const totalGates = MANDATORY_CHECKS.length + 1 + reqPhotoKinds.length;
  const stepDone = detail ? [
    detailChecksDone === MANDATORY_CHECKS.length,
    detail.barcode_match_ok,
    detailReqPhotos === reqPhotoKinds.length,
    detail.status === 'CLEARED',
  ] : [false, false, false, false];
  const detailEditable = !!detail?.is_open && canCreateChangeover(user);
  const mq = masterQuery.trim().toLowerCase();
  const machineOptions = machines.filter((m) => !mq
    || `${m.code} ${m.name}`.toLowerCase().includes(mq));
  const partOptions = parts.filter((pt) => !mq
    || `${pt.part_number} ${pt.name ?? ''}`.toLowerCase().includes(mq));

  // Deep-link role gate (home already hides the entry): a role
  // without read permission (e.g. Store Receiver) gets a blocked
  // state with a way home, not a 403 error + retry loop. Backend
  // RBAC remains authoritative.
  if (!canViewChangeover(user)) return <Screen><ScreenHeader title={t('nav.changeover')} /><EmptyState icon="lock" title={t('shared.notEnabledTitle')} hint={t('shared.notEnabledHint')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;

  return (
    <Screen>
      {/* Shared industrial header: 38 back, title/subtitle, and the
          single lime +Start CTA (create roles, register view only). */}
      <View style={{ flexDirection: 'row', alignItems: 'center',
        gap: 10, paddingHorizontal: S.md,
        paddingTop: insets.top + 8, paddingBottom: 6 }}>
        <Pressable accessibilityRole="button"
          accessibilityLabel={t('qms.goBack')} hitSlop={6}
          onPress={() => detail
              ? (openDetail(null), load()) : goBackOrHome(router)}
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
        {detail ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={t('changeover.backToRegister')}
            hitSlop={6}
            onPress={() => { openDetail(null); load(); }}
            style={({ pressed }) => ({ minHeight: 38,
              borderRadius: 999, paddingHorizontal: 14,
              flexShrink: 0, alignItems: 'center',
              justifyContent: 'center', backgroundColor: C.card,
              borderWidth: 1, borderColor: C.border,
              opacity: pressed ? 0.85 : 1 })}>
            <Text style={{ color: C.text, fontFamily: FONT.semibold,
              fontWeight: '600', ...text(12.5, 16) }}>
              {t('changeover.register')}
            </Text>
          </Pressable>
        ) : canCreate && !creating ? (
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
      <KeyboardAvoidingView style={{ flex: 1 }}
        behavior={keyboardBehavior(Platform.OS)}>
      <ScrollView keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        contentContainerStyle={{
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
                        <Text style={{ color: C.muted, flex: 1, minWidth: 0,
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
                          minWidth: 0, minHeight: 44, borderRadius: 9,
                          flexDirection: 'row', alignItems: 'center',
                          justifyContent: 'center', gap: 4,
                          paddingHorizontal: 2,
                          backgroundColor: active
                            ? (isDaylight ? '#121412' : '#DCFF00')
                            : 'transparent',
                          opacity: pressed ? 0.85 : 1 })}>
                        <Text numberOfLines={1}
                          maxFontSizeMultiplier={1.2}
                          style={{ flexShrink: 1, color: active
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
                  onPress={() => openDetail(r)}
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
                        {r.from_part_number ?? t('changeover.newSetup')}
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
                      alignItems: 'center',
                      justifyContent: 'space-between', gap: 10,
                      marginTop: 10, paddingTop: 10,
                      borderTopWidth: 1, borderTopColor: C.border }}>
                      <View style={{ flexDirection: 'row',
                        alignItems: 'center', gap: 10,
                        flexShrink: 1, minWidth: 0 }}>
                        <View style={{ flexDirection: 'row',
                          alignItems: 'center', gap: 5,
                          flexShrink: 1, minWidth: 0 }}>
                          <Icon name="barcode" size={15}
                            color={r.barcode_match_ok
                              ? C.okDark : C.amberDark} />
                          <Text numberOfLines={1}
                            style={{ color: r.barcode_match_ok
                                ? C.okDark : C.amberDark,
                              flexShrink: 1,
                              fontFamily: FONT.semibold,
                              fontWeight: '600', ...text(12, 16) }}>
                            {r.barcode_match_ok
                              ? t('changeover.barcodeVerified')
                              : t('changeover.barcodePending')}
                          </Text>
                        </View>
                        <View style={{ flexDirection: 'row',
                          alignItems: 'center', gap: 5,
                          flexShrink: 0 }}>
                          <Icon name={checksDone === MANDATORY_CHECKS.length
                              ? 'checkCircle' : 'clipboard'} size={15}
                            color={checksDone === MANDATORY_CHECKS.length
                              ? C.okDark : C.neutralIcon} />
                          <Text numberOfLines={1}
                            style={{ color:
                                checksDone === MANDATORY_CHECKS.length
                                  ? C.okDark : C.muted,
                              fontFamily: FONT.semibold,
                              fontWeight: '600',
                              fontVariant: ['tabular-nums'],
                              ...text(12, 16) }}>
                            {t('changeover.checksCount', {
                              done: checksDone,
                              total: MANDATORY_CHECKS.length })}
                          </Text>
                        </View>
                      </View>
                      <View style={{ flexDirection: 'row',
                        alignItems: 'center', gap: 2,
                        flexShrink: 0 }}>
                        <Text numberOfLines={1}
                          style={{ color: C.text,
                            fontFamily: FONT.semibold,
                            fontWeight: '600', ...text(13, 17) }}>
                          {r.is_open ? t('changeover.resume')
                            : t('changeover.view')}
                        </Text>
                        <Icon name="chevronRight" size={16}
                          color={C.neutralIcon} />
                      </View>
                    </View>
                  </View>
                </Pressable>
              );
            })}
          </>
        ) : null}

        {creating ? (
          <Card>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', ...text(16, 20) }}>
              {t('changeover.startTitle')}
            </Text>
            {/* Visible search — inputBg fill + hairline border in
                both themes, never white-on-white. */}
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8, marginTop: 12, borderRadius: 12,
              backgroundColor: C.inputBg, borderWidth: 1,
              borderColor: C.border, paddingHorizontal: 12,
              minHeight: 48 }}>
              <Icon name="search" size={17} color={C.neutralIcon} />
              <TextInput value={masterQuery}
                onChangeText={setMasterQuery}
                placeholder={t('changeover.searchMasters')}
                placeholderTextColor={C.muted}
                accessibilityLabel={t('changeover.searchMasters')}
                autoCapitalize="characters" autoCorrect={false}
                style={[{ flex: 1, color: C.text, minHeight: 48,
                  ...text(14, 18) }, WEB_NO_OUTLINE]} />
              {masterQuery ? (
                <Pressable accessibilityRole="button" hitSlop={8}
                  accessibilityLabel={t('changeover.clearSearch')}
                  onPress={() => setMasterQuery('')}>
                  <Icon name="x" size={17} color={C.neutralIcon} />
                </Pressable>
              ) : null}
            </View>
            <Text style={{ color: C.muted, marginTop: 14,
              fontFamily: FONT.mono, letterSpacing: 0.8,
              ...text(10, 13) }}>
              {t('changeover.machineLabel').toUpperCase()}
            </Text>
            <View style={{ marginTop: 6, borderRadius: 12,
              borderWidth: 1, borderColor: C.border,
              overflow: 'hidden' }}>
              {machineOptions.slice(0, 8).map((m, i) => (
                <RadioRow key={m.id} first={i === 0}
                  selected={form.machine_id === m.id}
                  a11y={t('changeover.machineA11y', { code: m.code })}
                  label={m.code} sub={m.name.replace(/\s*\[[^\]]*\]\s*/g, ' ').trim()}
                  onPress={() => setForm({ ...form,
                    machine_id: m.id })} />
              ))}
            </View>
            {machineOptions.length > 8 ? (
              <Text style={{ color: C.muted, marginTop: 6,
                ...text(12, 16) }}>
                {t('changeover.showingCount', { shown: 8,
                  total: machineOptions.length })}
              </Text>
            ) : null}
            {(['from', 'to'] as const).map((side) => (
              <View key={side}>
                <Text style={{ color: C.muted, marginTop: 14,
                  fontFamily: FONT.mono, letterSpacing: 0.8,
                  ...text(10, 13) }}>
                  {t(side === 'from' ? 'changeover.oldPart'
                    : 'changeover.newPart').toUpperCase()}
                </Text>
                <View style={{ marginTop: 6, borderRadius: 12,
                  borderWidth: 1, borderColor: C.border,
                  overflow: 'hidden' }}>
                  {partOptions.slice(0, 8).map((pt, i) => {
                    const clean = cleanPartDisplayName(pt.name);
                    const selected = side === 'from'
                      ? form.from_part_id === pt.id
                      : form.to_part_id === pt.id;
                    return (
                      <RadioRow key={`${side}-${pt.id}`}
                        first={i === 0} selected={selected}
                        a11y={t(side === 'from'
                          ? 'changeover.oldPartA11y'
                          : 'changeover.newPartA11y',
                          { part: pt.part_number })}
                        label={pt.part_number}
                        sub={clean.name || undefined}
                        badge={clean.isUnapproved
                          ? t('partInfo.unapproved') : undefined}
                        rev={currentRevision(pt)?.revision_code}
                        onPress={() => setForm(side === 'from'
                          ? { ...form, from_part_id: pt.id }
                          : { ...form, to_part_id: pt.id })} />
                    );
                  })}
                </View>
                {partOptions.length > 8 ? (
                  <Text style={{ color: C.muted, marginTop: 6,
                    ...text(12, 16) }}>
                    {t('changeover.showingCount', { shown: 8,
                      total: partOptions.length })}
                  </Text>
                ) : null}
              </View>
            ))}
            <View style={{ marginTop: 16 }}>
              <PrimaryButton title={t('changeover.startClearance')}
                loading={busy}
                disabled={!form.machine_id || !form.to_part_id
                  || (!!form.from_part_id
                    && form.from_part_id === form.to_part_id)}
                onPress={create} />
            </View>
            <View style={{ marginTop: 8 }}>
              <GhostButton title={t('common.cancel')}
                onPress={() => setCreating(false)} />
            </View>
          </Card>
        ) : null}

        {detail ? (
          <>
            {/* Obsidian hero — same in both themes. */}
            <View style={{ backgroundColor: '#121412',
              borderWidth: 1, borderColor: '#2A2E2A',
              borderRadius: 16, padding: 14 }}>
              <View style={{ flexDirection: 'row',
                alignItems: 'flex-start', gap: S.sm }}>
                <Text numberOfLines={1} style={{ flex: 1,
                  minWidth: 0, color: '#F5F7F2',
                  fontFamily: FONT.mono, fontWeight: '700',
                  ...text(15, 19) }}>
                  {detail.clearance_number}
                  {detail.machine_code
                    ? ` · ${detail.machine_code}` : ''}
                </Text>
                <View style={{ borderRadius: 999,
                  paddingHorizontal: 10, paddingVertical: 4,
                  flexShrink: 0, borderWidth: 1,
                  backgroundColor: detail.status === 'CLEARED'
                    ? '#0E2A18' : detail.status === 'BLOCKED'
                      ? '#2A1210' : '#2A2108',
                  borderColor: detail.status === 'CLEARED'
                    ? '#166534' : detail.status === 'BLOCKED'
                      ? '#7F1D1D' : '#92400E' }}>
                  <Text style={{ fontFamily: FONT.semibold,
                    fontWeight: '600', ...text(11, 14),
                    color: detail.status === 'CLEARED'
                      ? '#4ADE80' : detail.status === 'BLOCKED'
                        ? '#FF7A70' : '#FBBF24' }}>
                    {detail.status.replace(/_/g, ' ')}
                  </Text>
                </View>
              </View>
              <Text numberOfLines={2} style={{ marginTop: 4,
                color: '#B0B5B0', ...text(13, 17) }}>
                {detail.from_part_number
                  ? t('changeover.routeArrow', {
                      from: detail.from_part_number,
                      to: detail.to_part_number ?? '—' })
                  : t('changeover.newRun', {
                      to: detail.to_part_number ?? '—' })}
                {detail.to_revision_code
                  ? ` (${t('changeover.rev',
                      { code: detail.to_revision_code })})` : ''}
              </Text>
              {/* Honest step chips: done green, current lime. */}
              <View style={{ flexDirection: 'row', gap: 6,
                marginTop: 12 }}>
                {STEP_SHORT_KEYS.map((title, i) => {
                  const done = stepDone[i];
                  const current = !done && step === i + 1
                    && detail.status !== 'CLEARED';
                  return (
                    <View key={title} style={{ flex: 1,
                      borderRadius: 999, paddingVertical: 6,
                      paddingHorizontal: 4, alignItems: 'center',
                      backgroundColor: done ? '#14532D'
                        : current ? '#DCFF00' : '#262A26' }}>
                      <Text numberOfLines={1}
                        maxFontSizeMultiplier={1.15}
                        style={{ fontFamily: FONT.semibold,
                          fontWeight: '600', ...text(11, 14),
                          color: done ? '#4ADE80'
                            : current ? '#121412' : '#B0B5B0' }}>
                        {i + 1} {t(title)}
                      </Text>
                    </View>
                  );
                })}
              </View>
              {detail.status === 'BLOCKED' && detail.block_reason ? (
                <Text style={{ marginTop: 10, color: '#FF7A70',
                  ...text(13, 17) }}>{detail.block_reason}</Text>
              ) : null}
            </View>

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

            {/* Card 1 — line clear & setup checks. */}
            <Card>
              <CardHead title={t('changeover.checksStepTitle')}
                badge={t('changeover.doneCount', {
                  done: detailChecksDone,
                  total: MANDATORY_CHECKS.length })}
                done={stepDone[0]} />
              <View style={{ gap: 8, marginTop: 10 }}>
                {MANDATORY_CHECKS.map((key) => {
                  const checked = detail.checks[key];
                  return (
                    <Pressable key={key}
                      accessibilityRole="checkbox"
                      accessibilityLabel={t(CHECK_KEYS[key])}
                      accessibilityState={{ checked,
                        disabled: !detailEditable }}
                      disabled={!detailEditable}
                      onPress={() => toggleCheck(key, !checked)}
                      style={({ pressed }) => ({
                        minHeight: 52, flexDirection: 'row',
                        alignItems: 'center', gap: 10,
                        borderRadius: 12, borderWidth: 1,
                        paddingHorizontal: 12, paddingVertical: 8,
                        borderColor: checked ? C.ok : C.border,
                        backgroundColor: checked
                          ? C.okBg : C.inputBg,
                        opacity: pressed ? 0.85 : 1 })}>
                      <View style={{ width: 22, height: 22,
                        borderRadius: 6, flexShrink: 0,
                        alignItems: 'center',
                        justifyContent: 'center',
                        borderWidth: checked ? 0 : 1.5,
                        borderColor: C.muted,
                        backgroundColor: checked
                          ? C.ok : 'transparent' }}>
                        {checked ? <Icon name="check" size={14}
                          color="#FFFFFF" /> : null}
                      </View>
                      <Text style={{ color: C.text, flex: 1,
                        fontFamily: FONT.semibold,
                        fontWeight: '600', ...text(14, 18) }}>
                        {t(CHECK_KEYS[key])}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            </Card>

            {/* Card 2 — barcode guard. */}
            <Card>
              <CardHead title={t('changeover.scanStepTitle')}
                badge={detail.barcode_match_ok
                  ? t('changeover.barcodeVerified')
                  : t('changeover.required')}
                done={detail.barcode_match_ok} />
              {detail.barcode_match_ok ? (
                <View style={{ flexDirection: 'row', gap: 8,
                  alignItems: 'center', marginTop: 10,
                  borderRadius: 12, borderWidth: 1,
                  borderColor: C.ok, backgroundColor: C.okBg,
                  paddingHorizontal: 12, paddingVertical: 10 }}>
                  <Icon name="checkCircle" size={18}
                    color={C.okDark} />
                  <Text style={{ color: C.okDark, flex: 1,
                    fontFamily: FONT.semibold, fontWeight: '600',
                    ...text(13.5, 17) }}>
                    {t('changeover.barcodeVerifiedWith', {
                      code: detail.scanned_new_barcode ?? '' })}
                  </Text>
                </View>
              ) : detailEditable ? (
                <>
                  <Text style={{ color: C.muted, marginTop: 8,
                    ...text(12.5, 16) }}>
                    {t('changeover.scanHint')}
                  </Text>
                  {Platform.OS === 'web' ? (
                    <View style={{ flexDirection: 'row', gap: 8,
                      marginTop: 10 }}>
                      <TextInput value={manualBarcode}
                        onChangeText={setManualBarcode}
                        placeholder="PART_NUMBER|REVISION_CODE"
                        placeholderTextColor={C.muted}
                        accessibilityLabel={
                          t('changeover.manualLabel')}
                        autoCapitalize="characters"
                        autoCorrect={false}
                        onSubmitEditing={() => manualBarcode.trim()
                          && onBarcode(manualBarcode)}
                        style={[{ flex: 1, minWidth: 0,
                          minHeight: 52, borderRadius: 12,
                          borderWidth: 1, borderColor: C.border,
                          backgroundColor: C.inputBg,
                          paddingHorizontal: 12, color: C.text,
                          fontFamily: FONT.mono,
                          ...text(13, 17) }, WEB_NO_OUTLINE]} />
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={t('changeover.verify')}
                        disabled={!manualBarcode.trim() || busy}
                        onPress={() => onBarcode(manualBarcode)}
                        style={({ pressed }) => ({
                          minHeight: 52, borderRadius: 12,
                          paddingHorizontal: 18,
                          alignItems: 'center',
                          justifyContent: 'center',
                          backgroundColor: manualBarcode.trim()
                            ? '#121412' : C.card2,
                          opacity: pressed ? 0.85 : 1 })}>
                        <Text style={{ fontFamily: FONT.heading,
                          fontWeight: '700', ...text(14, 18),
                          color: manualBarcode.trim()
                            ? '#DCFF00' : C.muted }}>
                          {t('changeover.verify')}
                        </Text>
                      </Pressable>
                    </View>
                  ) : (
                    <View style={{ marginHorizontal: -S.md,
                      marginBottom: -S.md }}>
                      <Scanner
                        hint={t('changeover.scannerHint')}
                        manualLabel={t('changeover.manualLabel')}
                        onCode={(code) => onBarcode(code)} />
                    </View>
                  )}
                </>
              ) : (
                <Text style={{ color: C.muted, marginTop: 8,
                  ...text(13, 17) }}>
                  {t('changeover.barcodePending')}
                </Text>
              )}
            </Card>

            {/* Card 3 — proof photo tiles. */}
            <Card>
              <CardHead title={t('changeover.photosStepTitle')}
                badge={t('changeover.photoReqCount', {
                  done: detailReqPhotos,
                  total: reqPhotoKinds.length })}
                done={stepDone[2]} />
              <View style={{ flexDirection: 'row', gap: 8,
                marginTop: 10 }}>
                {PHOTO_KINDS.map((kind) => {
                  const count = detail.photos.filter(
                    (ph) => ph.photo_kind === kind).length;
                  const required = kind !== 'TOOL_SETUP';
                  return (
                    <Pressable key={kind}
                      accessibilityRole="button"
                      accessibilityLabel={t(PHOTO_KEYS[kind])}
                      accessibilityState={{
                        disabled: !detailEditable }}
                      disabled={!detailEditable}
                      onPress={() => capturePhoto(kind)}
                      style={({ pressed }) => ({ flex: 1,
                        minHeight: 84, borderRadius: 12,
                        borderWidth: 1,
                        borderStyle: count ? 'solid' : 'dashed',
                        borderColor: count ? C.ok : C.border,
                        backgroundColor: count
                          ? C.okBg : C.inputBg,
                        alignItems: 'center',
                        justifyContent: 'center', gap: 4,
                        paddingHorizontal: 6, paddingVertical: 10,
                        opacity: pressed ? 0.85 : 1 })}>
                      <Icon name={count ? 'checkCircle' : 'camera'}
                        size={18}
                        color={count ? C.okDark : C.neutralIcon} />
                      <Text numberOfLines={2}
                        style={{ color: C.text,
                          textAlign: 'center',
                          fontFamily: FONT.mono,
                          fontWeight: '700',
                          ...text(10.5, 13) }}>
                        {t(PHOTO_KEYS[kind])
                          .replace(/ photo$/i, '')}
                      </Text>
                      <View style={{ borderRadius: 999,
                        paddingHorizontal: 7, paddingVertical: 2,
                        backgroundColor: count ? C.ok
                          : required ? C.amberBg : C.surfaceMuted }}>
                        <Text style={{ fontFamily: FONT.semibold,
                          fontWeight: '600', ...text(10, 13),
                          color: count ? '#FFFFFF'
                            : required ? C.amberDark : C.muted }}>
                          {count
                            ? t('changeover.photoAttached',
                                { count })
                            : t(required
                                ? 'changeover.photoReq'
                                : 'changeover.photoOpt')}
                        </Text>
                      </View>
                    </Pressable>
                  );
                })}
              </View>
            </Card>

            {/* Card 4 — four-eyes sign-off. */}
            {detail.is_open ? (
              <Card>
                <CardHead title={t('changeover.signStepTitle')}
                  badge={t('changeover.readyCount', {
                    ready: readyGates, total: totalGates })}
                  done={readyGates === totalGates} />
                <View accessible
                  accessibilityLabel={t('changeover.readyCount', {
                    ready: readyGates, total: totalGates })}
                  style={{ height: 6, borderRadius: 3,
                    marginTop: 10, overflow: 'hidden',
                    backgroundColor: C.surfaceMuted }}>
                  <View style={{ height: 6, borderRadius: 3,
                    width: `${Math.round(
                      (readyGates / totalGates) * 100)}%`,
                    backgroundColor: readyGates === totalGates
                      ? C.ok : '#DCFF00' }} />
                </View>
                {detail.clear_blockers.length > 0 ? (
                  <View style={{ flexDirection: 'row',
                    flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
                    {detail.clear_blockers.map((b) => (
                      <View key={b} style={{ borderRadius: 999,
                        borderWidth: 1, borderColor: C.ng,
                        backgroundColor: C.ngBg,
                        paddingHorizontal: 9, paddingVertical: 4 }}>
                        <Text style={{ color: C.ngDark,
                          fontFamily: FONT.semibold,
                          fontWeight: '600', ...text(11.5, 15) }}>
                          {blockerText(b, t)}
                        </Text>
                      </View>
                    ))}
                  </View>
                ) : (
                  <Text style={{ color: C.okDark, marginTop: 10,
                    fontFamily: FONT.semibold, fontWeight: '600',
                    ...text(13, 17) }}>
                    {t('changeover.allGates')}
                  </Text>
                )}
                {canClearChangeover(user) ? (
                  <>
                    {isRequester ? (
                      <Text style={{ color: C.muted, marginTop: 10,
                        ...text(12.5, 16) }}>
                        {t('changeover.requesterNote')}
                      </Text>
                    ) : null}
                    {detail.status === 'BLOCKED' ? (
                      <View style={{ marginTop: 10 }}>
                        <GhostButton
                          title={t('changeover.unblockLine')}
                          onPress={unblock} />
                      </View>
                    ) : null}
                    <Text style={{ color: C.muted, marginTop: 12,
                      fontFamily: FONT.mono, letterSpacing: 0.8,
                      ...text(10, 13) }}>
                      {t('changeover.blockReason').toUpperCase()}
                    </Text>
                    <TextInput value={blockReason}
                      onChangeText={setBlockReason}
                      placeholder={
                        t('changeover.blockReasonPlaceholder')}
                      placeholderTextColor={C.muted}
                      accessibilityLabel={
                        t('changeover.blockReason')}
                      style={[{ minHeight: 52, borderRadius: 12,
                        borderWidth: 1, borderColor: C.border,
                        backgroundColor: C.inputBg,
                        paddingHorizontal: 12, marginTop: 6,
                        color: C.text, ...text(14, 18) },
                        WEB_NO_OUTLINE]} />
                    <View style={{ flexDirection: 'row', gap: 8,
                      marginTop: 12 }}>
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={
                          t('changeover.clearSetup')}
                        accessibilityState={{ disabled:
                          !detail.can_clear || isRequester || busy }}
                        disabled={!detail.can_clear || isRequester
                          || busy}
                        onPress={clear}
                        style={({ pressed }) => ({ flex: 1.4,
                          minHeight: 52, borderRadius: 14,
                          flexDirection: 'row', gap: 6,
                          alignItems: 'center',
                          justifyContent: 'center',
                          borderWidth: 1,
                          borderColor: detail.can_clear
                            && !isRequester ? '#DCFF00' : C.border,
                          backgroundColor: detail.can_clear
                            && !isRequester ? '#DCFF00' : C.card2,
                          opacity: pressed ? 0.85 : 1 })}>
                        <Icon name="check" size={17}
                          color={detail.can_clear && !isRequester
                            ? '#121412' : C.muted} />
                        <Text numberOfLines={1} style={{
                          fontFamily: FONT.heading,
                          fontWeight: '700', ...text(14, 18),
                          color: detail.can_clear && !isRequester
                            ? '#121412' : C.muted }}>
                          {t('changeover.clearSetup')}
                        </Text>
                      </Pressable>
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={
                          t('changeover.blockLine')}
                        accessibilityState={{ disabled:
                          !blockReason.trim() || busy }}
                        disabled={!blockReason.trim() || busy}
                        onPress={block}
                        style={({ pressed }) => ({ flex: 1,
                          minHeight: 52, borderRadius: 14,
                          alignItems: 'center',
                          justifyContent: 'center',
                          borderWidth: 1, borderColor: C.ng,
                          backgroundColor: 'transparent',
                          opacity: pressed ? 0.85
                            : blockReason.trim() ? 1 : 0.55 })}>
                        <Text numberOfLines={1} style={{
                          color: C.ngDark,
                          fontFamily: FONT.heading,
                          fontWeight: '700', ...text(14, 18) }}>
                          {t('changeover.blockLine')}
                        </Text>
                      </Pressable>
                    </View>
                  </>
                ) : (
                  <Text style={{ color: C.muted, marginTop: 10,
                    ...text(12.5, 16) }}>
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
      </KeyboardAvoidingView>
    </Screen>
  );
}
