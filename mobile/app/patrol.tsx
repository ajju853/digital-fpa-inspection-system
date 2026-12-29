/** Patrol Inspection (Phase 4) — stack route, 5 tabs unchanged.
 * Due / missed / upcoming 2-hourly slots for RUNNING machines in the
 * active IST shift, countdown to window close, 1-tap launch into the
 * existing checklist flow (inspection_kind=PATROL). QE/QM skip with
 * reason; Inspector can never skip. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canRunPatrol, canSkipPatrol } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  MyDue, PatrolSlot, SLOT_LABELS, countdownLabel, fetchMyDue,
  fetchPatrolDraft, skipPatrol, sortMyDue, startPatrol,
} from '../src/lib/patrol';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

function statusColor(status: PatrolSlot['status']): string {
  if (status === 'MISSED' || status === 'COMPLETED_NG') return C.ng;
  if (status === 'DUE' || status === 'IN_PROGRESS') return C.amberDark;
  if (status === 'COMPLETED_OK') return C.okDark;
  return C.muted;
}

export default function Patrol() {
  const { user, drafts, setDraft } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [data, setData] = useState<MyDue | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [skipFor, setSkipFor] = useState<PatrolSlot | null>(null);
  const [skipReason, setSkipReason] = useState('');

  const load = useCallback(async () => {
    try {
      setData(await fetchMyDue());
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  // Start/Open both hydrate the server patrol inspection into the
  // draft store and land in the checklist flow. (Routing to the
  // read-only /detail/[id] was a dead end: no way to mark
  // checkpoints.) An existing local draft for the same inspection
  // is merged in, never clobbered.
  const openChecklist = async (inspectionId: string) => {
    const existing = drafts.find(
      (d) => d.serverId === inspectionId) ?? null;
    const draft = await fetchPatrolDraft(inspectionId, existing);
    setDraft(draft);
    router.push('/checklist' as any);
  };

  const start = async (slot: PatrolSlot) => {
    if (busyId) return;
    setBusyId(slot.id);
    try {
      const started = await startPatrol(slot.id);
      if (started.inspection_id) {
        await openChecklist(started.inspection_id);
      } else {
        showAlert('Patrol started',
          'Refresh the patrol list, then open the patrol checklist.');
        load();
      }
    } catch (e: any) {
      showAlert('Could not start patrol', safeErrorMessage(e));
      load();
    } finally { setBusyId(null); }
  };

  const open = async (slot: PatrolSlot) => {
    if (!slot.inspection_id || busyId) return;
    setBusyId(slot.id);
    try {
      await openChecklist(slot.inspection_id);
    } catch (e: any) {
      showAlert('Could not open patrol', safeErrorMessage(e));
      load();
    } finally { setBusyId(null); }
  };

  const skip = async () => {
    if (!skipFor || !skipReason.trim()) return;
    setBusyId(skipFor.id);
    try {
      await skipPatrol(skipFor.id, skipReason.trim());
      setSkipFor(null); setSkipReason('');
      load();
    } catch (e: any) {
      showAlert('Could not skip', safeErrorMessage(e));
    } finally { setBusyId(null); }
  };

  const items = data ? sortMyDue(data.items) : [];

  return (
    <Screen>
      <ScreenHeader title="Patrol inspection"
        subtitle={data?.active_shift
          ? `${data.active_shift} · 2-hourly IST · running machines only`
          : '2-hourly IST · running machines only'} />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
      }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}
        {data === null && !loadError ? <Skeleton height={120} /> : null}
        {data ? (
          <Card>
            <View style={{ flexDirection: 'row', gap: S.lg }}>
              <View>
                <Text style={{ color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(22, 26) }}>
                  {data.due_count}
                </Text>
                <Text style={{ color: C.muted, ...text(12, 16) }}>
                  Due now
                </Text>
              </View>
              <View>
                <Text style={{ color: data.missed_count ? C.ng : C.text,
                  fontFamily: FONT.heading, fontWeight: '700',
                  ...text(22, 26) }}>
                  {data.missed_count}
                </Text>
                <Text style={{ color: C.muted, ...text(12, 16) }}>
                  Missed
                </Text>
              </View>
              <View>
                <Text style={{ color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(22, 26) }}>
                  {data.upcoming_count}
                </Text>
                <Text style={{ color: C.muted, ...text(12, 16) }}>
                  Upcoming
                </Text>
              </View>
            </View>
            <Text style={{ color: C.muted, marginTop: 8,
              ...text(12, 16) }}>
              {data.disclaimer}
            </Text>
          </Card>
        ) : null}
        {data && items.length === 0 ? (
          <EmptyState icon="clock" title="No patrol slots"
            hint="Slots appear only for machines marked RUNNING inside the active shift. Mark a machine running from the web patrol board." />
        ) : null}
        {items.length > 0 ? (
          <SectionTitle>Patrol windows</SectionTitle>
        ) : null}
        {items.map((slot) => (
          <Card key={slot.id}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: S.sm }}>
              <Icon name="clock" size={20}
                color={statusColor(slot.status)} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(16, 20) }}>
                  {slot.machine_code ?? 'Machine'} ·{' '}
                  {slot.window_label_ist} IST
                </Text>
                <Text style={{ color: C.muted, ...text(13, 17) }}>
                  {slot.shift_name} · {SLOT_LABELS[slot.status]} ·{' '}
                  {countdownLabel(slot)}
                </Text>
                {slot.skip_reason ? (
                  <Text style={{ color: C.muted, ...text(12, 16) }}>
                    Skip reason: {slot.skip_reason}
                  </Text>
                ) : null}
              </View>
            </View>
            {slot.status === 'DUE' && canRunPatrol(user) ? (
              <View style={{ marginTop: S.sm, gap: 8 }}>
                <PrimaryButton title="Start patrol" icon="check"
                  loading={busyId === slot.id}
                  onPress={() => start(slot)} />
                {canSkipPatrol(user) ? (
                  <GhostButton title="Skip window (QE/QM)"
                    onPress={() => setSkipFor(slot)} />
                ) : null}
              </View>
            ) : null}
            {slot.status === 'IN_PROGRESS' && slot.inspection_id ? (
              <View style={{ marginTop: S.sm }}>
                <GhostButton
                  title={busyId === slot.id
                    ? 'Opening patrol…' : 'Open patrol checklist'}
                  onPress={() => open(slot)} />
              </View>
            ) : null}
          </Card>
        ))}
        {skipFor ? (
          <Card>
            <SectionTitle>
              Skip {skipFor.machine_code} {skipFor.window_label_ist} IST
            </SectionTitle>
            <Field label="Reason (required)" value={skipReason}
              onChangeText={setSkipReason}
              placeholder="Machine breakdown / no production run" />
            <PrimaryButton title="Skip slot"
              disabled={!skipReason.trim()}
              loading={busyId === skipFor.id} onPress={skip} />
            <View style={{ marginTop: 8 }}>
              <GhostButton title="Cancel"
                onPress={() => setSkipFor(null)} />
            </View>
          </Card>
        ) : null}
        <Pressable accessibilityRole="button"
          accessibilityLabel="Refresh patrol list" onPress={load}
          style={{ minHeight: 48, alignItems: 'center',
            justifyContent: 'center' }}>
          <Text style={{ color: C.muted, fontFamily: FONT.semibold,
            fontWeight: '600', ...text(13, 17) }}>
            Refresh
          </Text>
        </Pressable>
      </ScrollView>
    </Screen>
  );
}
