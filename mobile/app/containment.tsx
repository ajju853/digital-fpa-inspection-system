/** Containment / Quarantine (Phase 2) — stack route, 5 tabs unchanged.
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
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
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
      <ScreenHeader title="Containment / Quarantine"
        subtitle="NG hold · custody ledger · four-eyes release" />
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: S.md,
          paddingBottom: insets.bottom + S.xl }}>
        {prefilled && canCreateHold(user) ? (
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
            <Text style={{ color: C.muted, marginTop: S.sm,
              ...text(12.5, 18) }}>
              Approving a new FPA never auto-releases this lot. Release,
              rework or scrap needs a QE/QM other than you (four-eyes).
            </Text>
          </Card>
        ) : null}

        <SectionTitle>Open holds{machineCode ? ` · ${machineCode}` : ''}</SectionTitle>
        {loadError ? <ErrorBox message={loadError} onRetry={load} />
          : holds === null ? <Skeleton height={96} />
          : holds.length === 0 ? (
            <EmptyState icon="lock" title="No open holds"
              hint="Quarantined lots for this scope appear here." />)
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
                <Text style={{ color: C.ngDark, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(12.5, 17) }}>
                  {statusLabel(h.status)}
                </Text>
              </View>
              {detailRow('Machine / part',
                `${h.machine_code ?? '—'} · ${h.part_number ?? '—'}`)}
              {detailRow('Batch / lot', h.batch_lot)}
              {detailRow('Qty remaining',
                `${h.qty_remaining} ${h.qty_unit} of ${h.qty_initial}`)}
              {detailRow('Location', h.current_location)}
              {h.aging_over_24h ? (
                <Text style={{ color: C.amberDark,
                  fontFamily: FONT.heading, fontWeight: '700',
                  ...text(12.5, 17) }}>
                  Aging over 24h — needs QE/QM disposition
                </Text>) : null}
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
