/** Containment (Phase 2 quarantine) — stack route, 5 tabs unchanged.
 * Launched prefilled from rejection.tsx (machine, part, batch/lot,
 * inspection) or standalone to view/move open holds. Inspector can
 * create + move a hold; release/rework/scrap stays QE/QM on web with
 * four-eyes (holder != releaser) enforced by the backend.
 * Obsidian + Daylight via theme tokens; explicit lineHeight,
 * includeFontPadding false, insets.bottom safe area. */
import React, { useCallback, useRef, useState } from 'react';
import { Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { safeParamText } from '../src/lib/deeplink';
import {
  canCreateHold, canMoveHold, canReleaseHold, canViewContainment,
} from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { goBackOrHome } from '../src/lib/navigation';
import { WEB_NO_OUTLINE } from '../src/lib/layout';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  QuarantineRecord, createHold, fetchOpenHolds, moveHold,
  validateCreateHold,
} from '../src/lib/containment';
import type { TranslationKey, Translator } from '../src/i18n';

const HOLD_STATUS_KEYS: Record<string, TranslationKey> = {
  HOLD: 'containment.status.HOLD',
  PARTIAL_RELEASE: 'containment.status.PARTIAL_RELEASE',
  RELEASED: 'containment.status.RELEASED',
  REWORKED: 'containment.status.REWORKED',
  SCRAPPED: 'containment.status.SCRAPPED',
};
function holdStatusText(status: string | null | undefined,
                        t: Translator): string {
  const key = HOLD_STATUS_KEYS[(status || '').toUpperCase()];
  return key ? t(key) : (status || t('qms.unknown'));
}
/** Localize known client validation messages; server text verbatim. */
const HOLD_ERROR_KEYS: Record<string, TranslationKey> = {
  'Machine is required': 'containment.errMachine',
  'Part is required': 'containment.errPart',
  'Batch / lot is required for traceability': 'containment.errBatch',
  'Quantity must be greater than zero': 'containment.errQty',
  'Quarantine location is required': 'containment.errLocation',
  'Reason is required': 'containment.errReason',
};
function holdErrorText(message: string, t: Translator): string {
  const key = HOLD_ERROR_KEYS[message];
  return key ? t(key) : message;
}

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function Containment() {
  const params = useLocalSearchParams<{
    inspectionId?: string; machineId?: string; machineCode?: string;
    partId?: string; partNumber?: string; partRevisionId?: string;
    batchLot?: string; inspectionNumber?: string;
  }>();
  const router = useRouter();
  const { user, t } = useApp();
  const insets = useSafeAreaInsets();
  const inspectionId = safeParamText(params.inspectionId, 64);
  const machineId = safeParamText(params.machineId, 64);
  const machineCode = safeParamText(params.machineCode, 64);
  const partId = safeParamText(params.partId, 64);
  const partNumber = safeParamText(params.partNumber, 64);
  const partRevisionId = safeParamText(params.partRevisionId, 64);
  const batchLot = safeParamText(params.batchLot, 128);
  const inspectionNumber = safeParamText(params.inspectionNumber, 64);
  const prefilled = !!(inspectionId || machineId);

  const [qty, setQty] = useState('');
  const [unit, setUnit] = useState('PCS');
  const [location, setLocation] = useState('');
  const [reason, setReason] = useState(
    inspectionNumber
      ? t('containment.rejectedReason', { number: inspectionNumber })
      : '');
  const [busy, setBusy] = useState(false);
  const [holds, setHolds] = useState<QuarantineRecord[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [moveTarget, setMoveTarget] = useState<QuarantineRecord | null>(null);
  const [moveLocation, setMoveLocation] = useState('');
  // One client_event_id per form instance: double-tap/retry replays.
  const clientEventId = useRef(
    `mobile-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`);
  const moveEventId = useRef(
    `mobile-move-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`);

  const load = useCallback(async () => {
    if (!canViewContainment(user)) return;
    try {
      const result = await fetchOpenHolds(machineId || undefined);
      setHolds(result.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
    }
  }, [machineId, user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const submit = async () => {
    const input = {
      client_event_id: clientEventId.current,
      inspection_id: inspectionId || null,
      machine_id: machineId || null,
      part_id: partId || null,
      part_revision_id: partRevisionId || null,
      batch_lot: batchLot || null,
      qty_initial: Number(qty), qty_unit: unit,
      current_location: location.trim(), reason: reason.trim(),
    };
    const errors = validateCreateHold(input);
    const first = Object.values(errors)[0];
    if (first) {
      showAlert(t('containment.checkHold'), holdErrorText(first, t));
      return;
    }
    setBusy(true);
    try {
      const created = await createHold(input);
      showAlert(t('containment.createdTitle'),
        t('containment.createdBody', {
          tag: created.hold_tag_no, qty: created.qty_remaining,
          unit: created.qty_unit, batch: created.batch_lot,
          location: created.current_location }),
        [{ text: t('containment.viewHolds'), onPress: () => load() },
         { text: t('containment.goHome'),
           onPress: () => router.replace('/(tabs)') }]);
      setQty(''); setLocation('');
      clientEventId.current =
        `mobile-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
      load();
    } catch (e: any) {
      showAlert(t('containment.couldNotCreate'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const submitMove = async () => {
    if (!moveTarget) return;
    if (!moveLocation.trim()) {
      showAlert(t('containment.newLocationRequired'),
        t('containment.newLocationBody'));
      return;
    }
    setBusy(true);
    try {
      await moveHold(moveTarget.id, moveLocation.trim(), undefined,
        moveTarget.version, moveEventId.current);
      setMoveTarget(null); setMoveLocation('');
      load();
    } catch (e: any) {
      showAlert(t('containment.couldNotMove'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const scrollRef = useRef<ScrollView>(null);
  // KPI strip derives from the loaded holds only — '—' while loading,
  // never a fake zero. Qty sums qty_remaining; unit shown only when
  // every open hold shares it (mixed units stay unitless, not summed
  // into a wrong label).
  const openCount = holds?.length ?? null;
  const agingCount = holds
    ? holds.filter((h) => h.aging_over_24h).length : null;
  const qtyHeld = holds
    ? holds.reduce((sum, h) => sum + (Number(h.qty_remaining) || 0), 0)
    : null;
  const heldUnits = holds
    ? [...new Set(holds.map((h) => h.qty_unit).filter(Boolean))] : [];
  const qtyLabel = qtyHeld === null ? '—'
    : `${Number.isInteger(qtyHeld) ? qtyHeld
        : qtyHeld.toFixed(2).replace(/\.?0+$/, '')}`
      + (heldUnits.length === 1 ? ` ${heldUnits[0]}` : '');
  const kpis = [
    { label: t('containment.kpiOpen'),
      value: openCount === null ? '—' : String(openCount),
      color: openCount ? C.ngDark : C.text },
    { label: t('containment.kpiQty'), value: qtyLabel,
      color: qtyHeld ? C.ngDark : C.text },
    { label: t('containment.kpiAging'),
      value: agingCount === null ? '—' : String(agingCount),
      color: agingCount ? C.amberDark : C.text },
  ];
  const showCreateForm = prefilled && canCreateHold(user);

  // Tonal info cell: two per row form the 2-col info grid (label
  // micro-mono over the value, surfaceMuted fill + hairline — theme
  // tokens only, so Obsidian and Daylight both stay AA).
  const detailRow = (k: string, v: string) => (
    <View style={{ flex: 1, minWidth: 0, borderRadius: 12, borderWidth: 1,
      borderColor: C.border, backgroundColor: C.surfaceMuted,
      paddingHorizontal: 10, paddingVertical: 8 }}>
      <Text numberOfLines={1} style={{ color: C.muted,
        fontFamily: FONT.mono, letterSpacing: 0.6,
        textTransform: 'uppercase', ...text(9.5, 13) }}>{k}</Text>
      <Text style={{ color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', marginTop: 2,
        fontVariant: ['tabular-nums'], ...text(13.5, 18) }}
        numberOfLines={2}>{v || '—'}</Text>
    </View>
  );
  const infoGridRow = (a: React.ReactNode, b: React.ReactNode) => (
    <View style={{ flexDirection: 'row', gap: 8, marginTop: 8 }}>
      {a}{b}
    </View>
  );
  // Lock tile carries the hold tone: amber once partially released,
  // red while fully on hold. SVG lock glyph only.
  const lockTile = (partial: boolean) => (
    <View style={{ width: 40, height: 40, borderRadius: 12, flexShrink: 0,
      backgroundColor: partial ? C.amberBg : C.ngBg, borderWidth: 1,
      borderColor: partial ? C.amber : C.ng, alignItems: 'center',
      justifyContent: 'center' }}>
      <Icon name="lock" size={18}
        color={partial ? C.amberDark : C.ngDark} />
    </View>
  );

  // Deep-link role gate (home already hides the entry): a role
  // without read permission (e.g. Store Receiver) gets a blocked
  // state with a way home, not a 403 error + retry loop. Backend
  // RBAC remains authoritative.
  if (!canViewContainment(user)) return <Screen><ScreenHeader title={t('nav.containment')} /><EmptyState icon="lock" title={t('shared.notEnabledTitle')} hint={t('shared.notEnabledHint')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;

  return (
    <Screen>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: S.md, paddingTop: insets.top + 8,
        paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel={t('qms.goBack')}
          hitSlop={6} onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38,
            borderRadius: 12, backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, alignItems: 'center',
            justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1}
            style={{ color: C.text, fontFamily: FONT.heading,
              ...text(19, 24), letterSpacing: -0.35 }}>{t('containment.title')}</Text>
          <Text numberOfLines={1} style={{ color: C.muted,
            ...text(10.5, 14) }}>{t('containment.subtitle')}</Text>
        </View>
        <View accessible
          accessibilityLabel={openCount === null
            ? t('containment.holdsLoading')
            : openCount === 0 ? t('containment.noOpenHolds')
            : t('containment.openHoldsA11y', { count: openCount })
              + (agingCount
                ? t('containment.agingSuffix', { count: agingCount })
                : '')}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 5,
            borderRadius: 999, borderWidth: 1, paddingHorizontal: 10,
            paddingVertical: 5,
            backgroundColor: openCount === null ? C.surfaceMuted
              : openCount ? C.ngBg : C.okBg,
            borderColor: openCount === null ? C.border
              : openCount ? C.ng : C.ok }}>
          <View style={{ width: 6, height: 6, borderRadius: 3,
            backgroundColor: openCount === null ? C.muted
              : !openCount ? C.okDark
              : agingCount ? C.amberDark : C.ngDark }} />
          <Text style={{ color: openCount === null ? C.muted
              : openCount ? C.ngDark : C.okDark,
            fontFamily: FONT.semibold, fontVariant: ['tabular-nums'],
            ...text(11.5, 15) }}>
            {openCount === null ? t('containment.holdsDash')
              : t('containment.holdsCount', { count: openCount })}
          </Text>
        </View>
      </View>
      <ScrollView ref={scrollRef} keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: S.md,
          paddingBottom: insets.bottom + S.xl }}>
        <View style={{ flexDirection: 'row', gap: 8, marginBottom: 10 }}>
          {kpis.map((k) => (
            <View key={k.label} accessible
              accessibilityLabel={`${k.label.toLowerCase()} ${k.value}`}
              style={{ flex: 1, borderRadius: 12, borderWidth: 1,
                borderColor: C.border, backgroundColor: C.card,
                paddingHorizontal: 10, paddingVertical: 8 }}>
              <Text numberOfLines={1} style={{ color: C.muted,
                fontFamily: FONT.mono, letterSpacing: 0.8,
                ...text(9.5, 13) }}>{k.label}</Text>
              <Text numberOfLines={1} style={{ color: k.color,
                fontFamily: FONT.heading,
                fontVariant: ['tabular-nums'], ...text(17, 22) }}>
                {k.value}
              </Text>
            </View>
          ))}
        </View>
        <View style={{ backgroundColor: C.card, borderWidth: 1,
          borderColor: C.border, borderRadius: 12, paddingHorizontal: 11,
          paddingVertical: 9, marginBottom: S.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center',
            gap: 6, flexWrap: 'wrap' }}>
            {[t('containment.stepNgLot'), t('containment.stepCustody'),
              t('containment.stepDisposition')].map((step, i) => (
              <React.Fragment key={step}>
                {i > 0 ? <Icon name="arrowRight" size={12}
                  color={C.muted} /> : null}
                <Text style={{ color: C.text, fontFamily: FONT.mono,
                  letterSpacing: 0.6, ...text(9.5, 13) }}>{step}</Text>
              </React.Fragment>
            ))}
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 4, borderRadius: 999, borderWidth: 1,
              borderColor: C.amber, backgroundColor: C.amberBg,
              paddingHorizontal: 8, paddingVertical: 3,
              marginLeft: 'auto' }}>
              <Icon name="lock" size={11} color={C.amberDark} />
              <Text style={{ color: C.amberDark, fontFamily: FONT.mono,
                letterSpacing: 0.6, ...text(9.5, 13) }}>
                {t('containment.noAutoRelease')}
              </Text>
            </View>
          </View>
          <Text style={{ color: C.muted, marginTop: 6, ...text(11.5, 16) }}>
            {t('containment.policyNote')}
          </Text>
        </View>

        {showCreateForm ? (
          <Card style={{ borderColor: C.border, borderWidth: 1,
            borderLeftWidth: 4, borderLeftColor: C.ng }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 10 }}>
              {lockTile(false)}
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1, ...text(16, 21) }}>
                {t('containment.placeHold')}
              </Text>
            </View>
            <View style={{ marginBottom: S.md }}>
              {infoGridRow(detailRow(t('qms.machine'), machineCode),
                detailRow(t('containment.part'), partNumber))}
              {infoGridRow(detailRow(t('containment.batchLot'), batchLot),
                detailRow(t('containment.inspection'), inspectionNumber))}
            </View>
            <Field label={t('containment.qtyHeld')} value={qty} onChangeText={setQty}
              keyboardType="decimal-pad" placeholder={t('containment.qtyPlaceholder')} />
            <View style={{ flexDirection: 'row', gap: 8,
              marginBottom: S.md }}>
              {['PCS', 'KG', 'BIN'].map((u) => (
                <Pressable key={u} accessibilityRole="button"
                  accessibilityLabel={t('containment.unitA11y', { unit: u })}
                  accessibilityState={{ selected: unit === u }}
                  onPress={() => setUnit(u)}
                  style={{ minHeight: 48, paddingHorizontal: 18,
                    borderRadius: 999, alignItems: 'center',
                    justifyContent: 'center', borderWidth: 1,
                    borderColor: unit === u ? C.text : C.border,
                    backgroundColor: unit === u
                      ? C.surfaceMuted : 'transparent' }}>
                  <Text style={{ color: C.text, fontFamily: FONT.heading,
                    fontWeight: '700', ...text(14, 19) }}>{u}</Text>
                </Pressable>
              ))}
            </View>
            <Field label={t('containment.locationLabel')} value={location}
              onChangeText={setLocation} placeholder={t('containment.locationPlaceholder')} />
            <Field label={t('containment.reason')} value={reason} onChangeText={setReason}
              multiline placeholder={t('containment.reasonPlaceholder')} />
            <PrimaryButton title={t('containment.createHold')} icon="lock"
              danger loading={busy} onPress={submit} />
          </Card>
        ) : null}

        <SectionTitle>{machineCode
          ? t('containment.openHoldsMachine', { machine: machineCode })
          : t('containment.openHolds')}</SectionTitle>
        {loadError ? <ErrorBox message={loadError} onRetry={load} />
          : holds === null ? <Skeleton height={96} />
          : holds.length === 0 ? (
            <View accessible accessibilityLabel={t('containment.noOpenHolds')}
              style={{ backgroundColor: C.card, borderWidth: 1,
                borderColor: C.border, borderRadius: 16,
                paddingHorizontal: 20, paddingVertical: 28,
                alignItems: 'center' }}>
              <View style={{ width: 52, height: 52, borderRadius: 14,
                backgroundColor: C.okBg, borderWidth: 1,
                borderColor: C.ok, alignItems: 'center',
                justifyContent: 'center' }}>
                <Icon name="checkCircle" size={26} color={C.okDark} />
              </View>
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                marginTop: 14, textAlign: 'center', ...text(16, 21) }}>
                {t('containment.noOpenHolds')}
              </Text>
              <Text style={{ color: C.muted, marginTop: 5,
                textAlign: 'center', ...text(12.5, 18) }}>
                {t('containment.emptyHint')}
              </Text>
              {showCreateForm ? (
                <Pressable accessibilityRole="button"
                  accessibilityLabel={t('containment.createHoldsA11y')} hitSlop={4}
                  onPress={() => scrollRef.current?.scrollTo(
                    { y: 0, animated: true })}
                  style={({ pressed }) => ({ flexDirection: 'row',
                    alignItems: 'center', gap: 7, minHeight: 44,
                    borderRadius: 999, backgroundColor: C.lime,
                    paddingHorizontal: 16, marginTop: 16,
                    opacity: pressed ? 0.85 : 1 })}>
                  <Icon name="lock" size={15} color={C.onPrimary} />
                  <Text style={{ color: C.onPrimary,
                    fontFamily: FONT.semibold, letterSpacing: 0.6,
                    ...text(12, 16) }}>{t('containment.createHolds')}</Text>
                </Pressable>
              ) : (
                <View style={{ flexDirection: 'row', alignItems: 'center',
                  gap: 6, borderRadius: 999, borderWidth: 1,
                  borderColor: C.border, backgroundColor: C.surfaceMuted,
                  paddingHorizontal: 12, paddingVertical: 6,
                  marginTop: 16 }}>
                  <Icon name="lock" size={12} color={C.muted} />
                  <Text style={{ color: C.muted, fontFamily: FONT.mono,
                    letterSpacing: 0.6, ...text(10, 14) }}>
                    {t('containment.createHolds')}
                  </Text>
                </View>
              )}
            </View>)
          : holds.map((h) => {
            const partial = (h.status || '').toUpperCase()
              === 'PARTIAL_RELEASE';
            const qtyPct = h.qty_initial > 0
              ? Math.min(100, Math.max(0,
                  (h.qty_remaining / h.qty_initial) * 100))
              : 0;
            return (
            <Card key={h.id} style={{ marginBottom: S.sm,
              borderColor: C.border, borderWidth: 1,
              borderLeftWidth: 4,
              borderLeftColor: partial ? C.amber : C.ng }}>
              <View style={{ flexDirection: 'row', alignItems: 'center',
                gap: 10 }}>
                {lockTile(partial)}
                <Text numberOfLines={1} style={{ color: C.text,
                  fontFamily: FONT.heading, fontWeight: '700', flex: 1,
                  minWidth: 0, fontVariant: ['tabular-nums'],
                  ...text(15, 20) }}>
                  {h.hold_tag_no}
                </Text>
                <View style={{ borderRadius: 999, borderWidth: 1,
                  flexShrink: 0,
                  borderColor: partial ? C.amber : C.ng,
                  backgroundColor: partial ? C.amberBg : C.ngBg,
                  paddingHorizontal: 8, paddingVertical: 3 }}>
                  <Text style={{
                    color: partial ? C.amberDark : C.ngDark,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(11, 15) }}>
                    {holdStatusText(h.status, t)}
                  </Text>
                </View>
              </View>
              {infoGridRow(
                detailRow(t('containment.machinePart'),
                  h.machine_code
                    ? `${h.machine_code} · ${h.part_number ?? '—'}`
                    : t('iqc.title') + ' · ' + (h.part_number ?? '—')),
                detailRow(t('containment.batchLot'), h.batch_lot))}
              {infoGridRow(
                detailRow(t('containment.location'), h.current_location),
                detailRow(t('containment.heldBy'), h.held_by_name ?? '—'))}
              <View style={{ marginTop: 10 }}>
                <View style={{ flexDirection: 'row',
                  alignItems: 'center', justifyContent: 'space-between',
                  gap: S.md }}>
                  <Text style={{ color: C.muted, fontFamily: FONT.mono,
                    letterSpacing: 0.6, textTransform: 'uppercase',
                    ...text(9.5, 13) }}>
                    {t('containment.qtyRemaining')}
                  </Text>
                  <Text style={{ color: C.text, fontFamily: FONT.heading,
                    fontWeight: '700',
                    fontVariant: ['tabular-nums'], ...text(13, 17) }}>
                    {t('containment.qtyRemainingValue', {
                      remaining: h.qty_remaining, unit: h.qty_unit,
                      initial: h.qty_initial })}
                  </Text>
                </View>
                <View accessible accessibilityRole="progressbar"
                  accessibilityLabel={
                    `${t('containment.qtyRemaining')} `
                    + t('containment.qtyRemainingValue', {
                      remaining: h.qty_remaining, unit: h.qty_unit,
                      initial: h.qty_initial })}
                  accessibilityValue={{ min: 0, max: h.qty_initial,
                    now: h.qty_remaining }}
                  style={{ height: 8, borderRadius: 999, marginTop: 6,
                    backgroundColor: C.surfaceMuted, borderWidth: 1,
                    borderColor: C.border, overflow: 'hidden' }}>
                  <View style={{ height: '100%', borderRadius: 999,
                    width: `${qtyPct}%`,
                    backgroundColor: partial ? C.amber : C.ng }} />
                </View>
              </View>
              {h.aging_over_24h ? (
                <View style={{ flexDirection: 'row', alignItems: 'center',
                  gap: 6, alignSelf: 'flex-start', borderRadius: 999,
                  borderWidth: 1, borderColor: C.amber,
                  backgroundColor: C.amberBg, paddingHorizontal: 9,
                  paddingVertical: 4, marginTop: 10 }}>
                  <Icon name="clock" size={12} color={C.amberDark} />
                  <Text style={{ color: C.amberDark,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(11.5, 15) }}>
                    {t('containment.agingBadge')}
                  </Text>
                </View>) : null}
              {canMoveHold(user) ? (
                <View style={{ marginTop: 10 }}>
                  <GhostButton title={t('containment.moveToCage')}
                    icon="lock" size="small"
                    onPress={() => { setMoveTarget(h); setMoveLocation('');
                      moveEventId.current = `mobile-move-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`; }} />
                </View>
              ) : null}
              {canReleaseHold(user) && h.held_by === user?.id ? (
                <Text style={{ color: C.muted, marginTop: 6,
                  ...text(12.5, 18) }}>
                  {t('containment.fourEyesNote')}
                </Text>) : null}
            </Card>
            );
          })}

        {moveTarget ? (
          <Card style={{ marginTop: S.md, borderColor: C.border,
            borderWidth: 1, borderLeftWidth: 4, borderLeftColor: C.ng }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', ...text(15, 20) }}>
              {t('containment.moveTitle',
                { tag: moveTarget.hold_tag_no })}
            </Text>
            <Text style={{ color: C.muted, fontFamily: FONT.medium,
              fontWeight: '500', letterSpacing: 0.8,
              textTransform: 'uppercase', marginTop: S.md,
              marginBottom: 6, ...text(12, 16) }}>
              {t('containment.newLocation')}
            </Text>
            <TextInput accessibilityLabel={t('containment.newLocation')}
              value={moveLocation} onChangeText={setMoveLocation}
              placeholder={t('containment.movePlaceholder')}
              placeholderTextColor={C.faint} autoCapitalize="none"
              autoCorrect={false} returnKeyType="done"
              onSubmitEditing={submitMove}
              style={[{ backgroundColor: C.inputBg, borderWidth: 1,
                borderColor: C.border, borderRadius: 18, color: C.text,
                fontFamily: FONT.body, minHeight: 56,
                paddingHorizontal: 16, ...text(16, 21) },
                WEB_NO_OUTLINE]} />
            <View style={{ flexDirection: 'row', gap: 8, marginTop: S.md }}>
              <View style={{ flex: 1 }}>
                <GhostButton title={t('common.cancel')} size="small"
                  onPress={() => setMoveTarget(null)} />
              </View>
              <View style={{ flex: 1 }}>
                <PrimaryButton title={t('containment.moveHold')}
                  icon="lock" size="small" loading={busy}
                  onPress={submitMove} />
              </View>
            </View>
          </Card>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
