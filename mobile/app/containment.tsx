/** Containment (Phase 2 quarantine) — stack route, 5 tabs unchanged.
 * Launched prefilled from rejection.tsx (machine, part, batch/lot,
 * inspection) or standalone to view/move open holds. Inspector can
 * create + move a hold; release/rework/scrap stays QE/QM on web with
 * four-eyes (holder != releaser) enforced by the backend.
 * Obsidian + Daylight via theme tokens; explicit lineHeight,
 * includeFontPadding false, insets.bottom safe area. */
import React, { useCallback, useRef, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { safeParamText } from '../src/lib/deeplink';
import { canCreateHold, canMoveHold, canReleaseHold } from '../src/lib/roles';
import {
  Card, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, SectionTitle, Skeleton,
} from '../src/components/ui';
import { goBackOrHome } from '../src/lib/navigation';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  QuarantineRecord, createHold, fetchOpenHolds, moveHold,
  statusLabel, validateCreateHold,
} from '../src/lib/containment';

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
  const { user } = useApp();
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
    inspectionNumber ? `Rejected FPA ${inspectionNumber}` : '');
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
    try {
      const result = await fetchOpenHolds(machineId || undefined);
      setHolds(result.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
    }
  }, [machineId]);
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
    if (first) { showAlert('Check the hold details', first); return; }
    setBusy(true);
    try {
      const created = await createHold(input);
      showAlert('Quarantine hold created',
        `${created.hold_tag_no} — ${created.qty_remaining} `
        + `${created.qty_unit} of batch/lot ${created.batch_lot} at `
        + `${created.current_location}. Print the red Hold Tag from `
        + 'the web portal. Release needs a different QE/QM (four-eyes).',
        [{ text: 'View holds', onPress: () => load() },
         { text: 'Go home', onPress: () => router.replace('/(tabs)') }]);
      setQty(''); setLocation('');
      clientEventId.current =
        `mobile-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
      load();
    } catch (e: any) {
      showAlert('Could not create hold', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const submitMove = async () => {
    if (!moveTarget) return;
    if (!moveLocation.trim()) {
      showAlert('New location required',
        'Enter where the held material is moving to.');
      return;
    }
    setBusy(true);
    try {
      await moveHold(moveTarget.id, moveLocation.trim(), undefined,
        moveTarget.version, moveEventId.current);
      setMoveTarget(null); setMoveLocation('');
      load();
    } catch (e: any) {
      showAlert('Could not move hold', safeErrorMessage(e));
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
    { label: 'OPEN HOLDS',
      value: openCount === null ? '—' : String(openCount),
      color: openCount ? C.ngDark : C.text },
    { label: 'QTY HELD', value: qtyLabel,
      color: qtyHeld ? C.ngDark : C.text },
    { label: 'AGING >24H',
      value: agingCount === null ? '—' : String(agingCount),
      color: agingCount ? C.amberDark : C.text },
  ];
  const showCreateForm = prefilled && canCreateHold(user);

  const detailRow = (k: string, v: string) => (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between',
      gap: S.md, paddingVertical: 6 }}>
      <Text style={{ color: C.muted, fontFamily: FONT.semibold,
        fontWeight: '600', ...text(13, 18) }}>{k}</Text>
      <Text style={{ color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', flex: 1, textAlign: 'right',
        fontVariant: ['tabular-nums'], ...text(14, 19) }}
        numberOfLines={2}>{v || '—'}</Text>
    </View>
  );

  return (
    <Screen>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: S.md, paddingTop: insets.top + 8,
        paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel="Go back"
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
              ...text(19, 24), letterSpacing: -0.35 }}>Containment</Text>
          <Text numberOfLines={1} style={{ color: C.muted,
            ...text(10.5, 14) }}>NG hold · Custody · 4-eyes</Text>
        </View>
        <View accessible
          accessibilityLabel={openCount === null ? 'Open holds loading'
            : openCount === 0 ? 'No open holds'
            : `${openCount} open hold${openCount === 1 ? '' : 's'}`
              + (agingCount ? `, ${agingCount} aging over 24 hours` : '')}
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
            {openCount === null ? '— holds'
              : `${openCount} hold${openCount === 1 ? '' : 's'}`}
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
            {['NG LOT HELD', 'CUSTODY LEDGER',
              'QE/QM 4-EYES DISPOSITION'].map((step, i) => (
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
                NO AUTO-RELEASE
              </Text>
            </View>
          </View>
          <Text style={{ color: C.muted, marginTop: 6, ...text(11.5, 16) }}>
            Approving a new FPA never auto-releases this lot. Release,
            rework or scrap needs a QE/QM other than you (four-eyes).
          </Text>
        </View>

        {showCreateForm ? (
          <Card style={{ borderColor: C.ng, borderWidth: 1 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Icon name="xCircle" size={20} color={C.ng} />
              <Text style={{ color: C.ngDark, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1, ...text(16, 21) }}>
                Place rejected lot on hold
              </Text>
            </View>
            <View style={{ marginTop: S.sm }}>
              {detailRow('Machine', machineCode)}
              {detailRow('Part', partNumber)}
              {detailRow('Batch / lot', batchLot)}
              {detailRow('Inspection', inspectionNumber)}
            </View>
            <Field label="Quantity held" value={qty} onChangeText={setQty}
              keyboardType="decimal-pad" placeholder="e.g. 40" />
            <View style={{ flexDirection: 'row', gap: 8,
              marginBottom: S.md }}>
              {['PCS', 'KG', 'BIN'].map((u) => (
                <Pressable key={u} accessibilityRole="button"
                  accessibilityLabel={`Unit ${u}`}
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
            <Field label="Quarantine location" value={location}
              onChangeText={setLocation} placeholder="e.g. Red Cage B2" />
            <Field label="Reason" value={reason} onChangeText={setReason}
              multiline placeholder="Why is this lot held?" />
            <PrimaryButton title="Create quarantine hold" icon="lock"
              danger loading={busy} onPress={submit} />
          </Card>
        ) : null}

        <SectionTitle>Open holds{machineCode ? ` · ${machineCode}` : ''}</SectionTitle>
        {loadError ? <ErrorBox message={loadError} onRetry={load} />
          : holds === null ? <Skeleton height={96} />
          : holds.length === 0 ? (
            <View accessible accessibilityLabel="No open holds"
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
                No open holds
              </Text>
              <Text style={{ color: C.muted, marginTop: 5,
                textAlign: 'center', ...text(12.5, 18) }}>
                Quarantined lots for this scope appear here. Holds are
                created from a rejected FPA.
              </Text>
              {showCreateForm ? (
                <Pressable accessibilityRole="button"
                  accessibilityLabel="Create holds" hitSlop={4}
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
                    ...text(12, 16) }}>CREATE HOLDS</Text>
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
                    CREATE HOLDS
                  </Text>
                </View>
              )}
            </View>)
          : holds.map((h) => (
            <Card key={h.id} style={{ marginBottom: S.sm,
              borderColor: C.ng, borderWidth: 1 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center',
                gap: 8 }}>
                <Icon name="xCircle" size={18} color={C.ng} />
                <Text style={{ color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', flex: 1,
                  fontVariant: ['tabular-nums'], ...text(15, 20) }}>
                  {h.hold_tag_no}
                </Text>
                <View style={{ borderRadius: 999, borderWidth: 1,
                  borderColor: C.ng, backgroundColor: C.ngBg,
                  paddingHorizontal: 8, paddingVertical: 3 }}>
                  <Text style={{ color: C.ngDark,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(11, 15) }}>
                    {statusLabel(h.status)}
                  </Text>
                </View>
              </View>
              {detailRow('Machine / part',
                `${h.machine_code ?? '—'} · ${h.part_number ?? '—'}`)}
              {detailRow('Batch / lot', h.batch_lot)}
              {detailRow('Qty remaining',
                `${h.qty_remaining} ${h.qty_unit} of ${h.qty_initial}`)}
              {detailRow('Location', h.current_location)}
              {detailRow('Held by', h.held_by_name ?? '—')}
              {h.aging_over_24h ? (
                <View style={{ flexDirection: 'row', alignItems: 'center',
                  gap: 6, alignSelf: 'flex-start', borderRadius: 999,
                  borderWidth: 1, borderColor: C.amber,
                  backgroundColor: C.amberBg, paddingHorizontal: 9,
                  paddingVertical: 4, marginBottom: 6 }}>
                  <Icon name="clock" size={12} color={C.amberDark} />
                  <Text style={{ color: C.amberDark,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(11.5, 15) }}>
                    Aging over 24h — needs QE/QM disposition
                  </Text>
                </View>) : null}
              {canMoveHold(user) ? (
                <GhostButton title="Move to quarantine cage" icon="lock"
                  size="small"
                  onPress={() => { setMoveTarget(h); setMoveLocation('');
                    moveEventId.current = `mobile-move-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`; }} />
              ) : null}
              {canReleaseHold(user) && h.held_by === user?.id ? (
                <Text style={{ color: C.muted, marginTop: 6,
                  ...text(12.5, 18) }}>
                  Four-eyes: another QE/QM must dispose your hold.
                </Text>) : null}
            </Card>
          ))}

        {moveTarget ? (
          <Card style={{ marginTop: S.md }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', ...text(15, 20) }}>
              Move {moveTarget.hold_tag_no}
            </Text>
            <Field label="New location" value={moveLocation}
              onChangeText={setMoveLocation} placeholder="e.g. Red Cage B3" />
            <PrimaryButton title="Move hold" icon="lock" loading={busy}
              onPress={submitMove} />
            <GhostButton title="Cancel" onPress={() => setMoveTarget(null)} />
          </Card>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
