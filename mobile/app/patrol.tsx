/** Patrol Inspection (Phase 4) — stack route, 5 tabs unchanged.
 * Due / missed / upcoming 2-hourly slots for RUNNING machines in the
 * active IST shift, countdown to window close, 1-tap launch into the
 * existing checklist flow (inspection_kind=PATROL). QE/QM skip with
 * reason; Inspector can never skip. */
import React, { useCallback, useState } from 'react';
import {
  ActivityIndicator, Pressable, ScrollView, Text, View,
} from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canRunPatrol, canSkipPatrol } from '../src/lib/roles';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import {
  ErrorBox, Field, GhostButton, PrimaryButton, Screen, SectionTitle,
  Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  MyDue, PatrolSlot, SLOT_LABELS, countdownLabel, fetchMyDue,
  fetchPatrolDraft, skipPatrol, sortMyDue, startPatrol,
} from '../src/lib/patrol';

/** Live policy config rides along on /patrol/my-due (backend
 * config_out); read it here so the DEMO badge and interval line are
 * never hardcoded. Absent on an older backend = no badge, no line. */
type MyDueLive = MyDue & {
  config?: {
    is_demo?: boolean; interval_minutes?: number;
    grace_minutes?: number; reminder_before_minutes?: number;
  };
};

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

function statusColor(status: PatrolSlot['status']): string {
  if (status === 'MISSED' || status === 'COMPLETED_NG') return C.ng;
  if (status === 'DUE' || status === 'IN_PROGRESS') return C.amberDark;
  if (status === 'COMPLETED_OK') return C.okDark;
  return C.muted;
}

function statusPill(status: PatrolSlot['status']) {
  if (status === 'MISSED' || status === 'COMPLETED_NG') {
    return { bg: C.ngBg, border: C.ng, fg: C.ngDark };
  }
  if (status === 'DUE' || status === 'IN_PROGRESS') {
    return { bg: C.amberBg, border: C.amber, fg: C.amberDark };
  }
  if (status === 'COMPLETED_OK') {
    return { bg: C.okBg, border: C.ok, fg: C.okDark };
  }
  return { bg: C.slateBg, border: C.border, fg: C.muted };
}

export default function Patrol() {
  const { user, drafts, setDraft } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { isDaylight } = useTheme();
  const [data, setData] = useState<MyDueLive | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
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

  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try { await load(); } finally { setRefreshing(false); }
  };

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
  const activeShift = data?.active_shift ?? null;
  const config = data?.config;
  // Real server counts only — due/missed/upcoming over the full scope.
  const kpis = data ? [
    { label: 'DUE NOW', value: data.due_count,
      color: data.due_count > 0 ? '#DCFF00' : '#FFFFFF' },
    { label: 'MISSED', value: data.missed_count,
      color: data.missed_count > 0 ? '#FF7A70' : '#FFFFFF' },
    { label: 'UPCOMING', value: data.upcoming_count, color: '#FFFFFF' },
  ] : [];

  return (
    <Screen>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: S.md, paddingTop: insets.top + 8,
        paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel="Go back"
          hitSlop={6} onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38, borderRadius: 12,
            backgroundColor: C.card, borderWidth: 1, borderColor: C.border,
            alignItems: 'center', justifyContent: 'center',
            opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1}
            style={{ color: C.text, fontFamily: FONT.heading,
              letterSpacing: -0.35, ...text(19, 24) }}>
            Patrol inspection
          </Text>
          <Text numberOfLines={1}
            style={{ color: C.muted, ...text(10.5, 14) }}>
            2-hourly · running machines only
          </Text>
        </View>
        <View accessible
          accessibilityLabel={activeShift
            ? `Active shift ${activeShift}` : 'No active shift'}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 5,
            borderRadius: 999, borderWidth: 1, paddingHorizontal: 10,
            paddingVertical: 5, maxWidth: 124, flexShrink: 0,
            backgroundColor: activeShift ? C.amberBg : C.slateBg,
            borderColor: activeShift ? C.amber : C.border }}>
          <View style={{ width: 6, height: 6, borderRadius: 3,
            backgroundColor: activeShift ? C.amberDark : C.muted }} />
          <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
            style={{ color: activeShift ? C.amberDark : C.muted,
              fontFamily: FONT.semibold, fontWeight: '600',
              ...text(11.5, 15) }}>
            {activeShift ?? (data ? 'No shift' : 'Shift…')}
          </Text>
        </View>
      </View>
      <ScrollView showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingHorizontal: S.md,
          paddingTop: S.sm, paddingBottom: insets.bottom + 24, gap: S.sm }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}
        {data === null && !loadError ? <Skeleton height={148} /> : null}
        {data ? (
          <>
            {/* Obsidian KPI hero — real due/missed/upcoming counts. */}
            <View accessible
              accessibilityLabel={`Patrol: ${data.due_count} due now, `
                + `${data.missed_count} missed, `
                + `${data.upcoming_count} upcoming.`}
              style={{ backgroundColor: isDaylight ? '#121412' : '#171A17',
                borderWidth: 1,
                borderColor: isDaylight ? '#121412' : '#262B26',
                borderRadius: 16, padding: 14 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center',
                gap: 10 }}>
                <View style={{ width: 36, height: 36, borderRadius: 10,
                  alignItems: 'center', justifyContent: 'center',
                  borderWidth: 1, flexShrink: 0,
                  backgroundColor: data.due_count > 0
                    ? 'rgba(251,191,36,0.14)' : '#1A1E1A',
                  borderColor: data.due_count > 0
                    ? 'rgba(251,191,36,0.4)' : '#262B26' }}>
                  <Icon name="clock" size={18}
                    color={data.due_count > 0 ? '#FBBF24' : '#9CA39C'} />
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text numberOfLines={1}
                    style={{ color: '#FFFFFF', fontFamily: FONT.heading,
                      fontWeight: '700', ...text(15.5, 20) }}>
                    {data.due_count > 0
                      ? `${data.due_count} patrol${data.due_count === 1 ? '' : 's'} due now`
                      : 'No patrol due right now'}
                  </Text>
                  <Text numberOfLines={1}
                    style={{ color: '#9CA39C', ...text(11.5, 15),
                      fontVariant: ['tabular-nums'] }}>
                    {config?.interval_minutes != null
                      && config.grace_minutes != null
                      && config.reminder_before_minutes != null
                      ? `${config.interval_minutes} min interval · `
                        + `${config.grace_minutes} min grace · remind `
                        + `${config.reminder_before_minutes} min before`
                      : 'Running machines in the active IST shift'}
                  </Text>
                </View>
                {config?.is_demo ? (
                  <View accessible
                    accessibilityLabel="Demo patrol policy, not an official plant SOP"
                    style={{ borderRadius: 6, borderWidth: 1,
                      borderColor: 'rgba(251,191,36,0.55)',
                      backgroundColor: 'rgba(251,191,36,0.12)',
                      paddingHorizontal: 7, paddingVertical: 3,
                      flexShrink: 0 }}>
                    <Text maxFontSizeMultiplier={1.2}
                      style={{ color: '#FBBF24', fontFamily: FONT.mono,
                        fontWeight: '700', letterSpacing: 0.8,
                        ...text(10, 13) }}>
                      DEMO
                    </Text>
                  </View>
                ) : null}
              </View>
              <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
                {kpis.map((kpi) => (
                  <View key={kpi.label} accessible
                    accessibilityLabel={`${kpi.label.toLowerCase()} ${kpi.value}`}
                    style={{ flex: 1, minWidth: 0, borderRadius: 10,
                      borderWidth: 1, borderColor: '#262B26',
                      backgroundColor: '#1A1E1A', paddingHorizontal: 10,
                      paddingVertical: 8 }}>
                    <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
                      style={{ color: '#9CA39C', fontFamily: FONT.mono,
                        letterSpacing: 0.8, ...text(9.5, 13) }}>
                      {kpi.label}
                    </Text>
                    <Text maxFontSizeMultiplier={1.3}
                      style={{ color: kpi.color, fontFamily: FONT.heading,
                        fontWeight: '700', ...text(20, 25),
                        fontVariant: ['tabular-nums'] }}>
                      {kpi.value}
                    </Text>
                  </View>
                ))}
              </View>
            </View>
            {/* Compact amber policy strip — server disclaimer, exact. */}
            <View style={{ flexDirection: 'row', gap: 8,
              alignItems: 'flex-start', backgroundColor: C.amberBg,
              borderWidth: 1, borderColor: C.amber, borderRadius: 12,
              paddingHorizontal: 11, paddingVertical: 9 }}>
              <Icon name="alertTriangle" size={15} color={C.amberDark} />
              <Text style={{ flex: 1, color: C.amberDark,
                ...text(11.5, 16) }}>
                {data.disclaimer}
              </Text>
            </View>
          </>
        ) : null}
        {data && items.length === 0 ? (
          <View style={{ backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, borderRadius: 16, paddingHorizontal: 20,
            paddingVertical: 28, alignItems: 'center' }}>
            <View style={{ width: 52, height: 52, borderRadius: 14,
              backgroundColor: C.slateBg, borderWidth: 1,
              borderColor: C.border, alignItems: 'center',
              justifyContent: 'center' }}>
              <Icon name="clock" size={26} color={C.muted} />
            </View>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', marginTop: 14, textAlign: 'center',
              ...text(16, 21) }}>
              No patrol slots
            </Text>
            <Text style={{ color: C.muted, marginTop: 5,
              textAlign: 'center', ...text(12.5, 18) }}>
              Slots appear only for machines marked RUNNING inside the
              active shift. Mark a machine running from the web patrol
              board.
            </Text>
            <Pressable accessibilityRole="button"
              accessibilityLabel="Refresh slots" hitSlop={4}
              accessibilityState={{ disabled: refreshing, busy: refreshing }}
              disabled={refreshing} onPress={refresh}
              style={({ pressed }) => ({ flexDirection: 'row',
                alignItems: 'center', gap: 7, minHeight: 44,
                borderRadius: 12, backgroundColor: '#DCFF00',
                paddingHorizontal: 16, marginTop: 16,
                opacity: refreshing ? 0.7 : pressed ? 0.85 : 1 })}>
              {refreshing
                ? <ActivityIndicator size="small" color="#121412" />
                : <Icon name="sync" size={16} color="#121412" />}
              <Text style={{ color: '#121412', fontFamily: FONT.semibold,
                fontWeight: '600', ...text(13, 17) }}>
                {refreshing ? 'Refreshing…' : 'Refresh slots'}
              </Text>
            </Pressable>
          </View>
        ) : null}
        {items.length > 0 ? (
          <SectionTitle>{`Patrol windows (${items.length})`}</SectionTitle>
        ) : null}
        {items.map((slot) => {
          const pill = statusPill(slot.status);
          return (
            <View key={slot.id}
              style={{ backgroundColor: C.card, borderWidth: 1,
                borderColor: C.border, borderRadius: 16, padding: 14 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center',
                gap: S.sm }}>
                <View style={{ width: 36, height: 36, borderRadius: 10,
                  backgroundColor: C.surfaceMuted, borderWidth: 1,
                  borderColor: C.border, alignItems: 'center',
                  justifyContent: 'center', flexShrink: 0 }}>
                  <Icon name="clock" size={18}
                    color={statusColor(slot.status)} />
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text numberOfLines={1}
                    style={{ color: C.text, fontFamily: FONT.heading,
                      fontWeight: '700', ...text(15, 20),
                      fontVariant: ['tabular-nums'] }}>
                    {slot.machine_code ?? 'Machine'} ·{' '}
                    {slot.window_label_ist} IST
                  </Text>
                  <Text numberOfLines={1}
                    style={{ color: C.muted, ...text(12.5, 17) }}>
                    {slot.shift_name} · {countdownLabel(slot)}
                  </Text>
                  {slot.skip_reason ? (
                    <Text style={{ color: C.muted, ...text(12, 16) }}>
                      Skip reason: {slot.skip_reason}
                    </Text>
                  ) : null}
                </View>
                <View style={{ borderRadius: 999, borderWidth: 1,
                  backgroundColor: pill.bg, borderColor: pill.border,
                  paddingHorizontal: 9, paddingVertical: 3, flexShrink: 0 }}>
                  <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
                    style={{ color: pill.fg, fontFamily: FONT.semibold,
                      fontWeight: '600', ...text(11, 14) }}>
                    {SLOT_LABELS[slot.status]}
                  </Text>
                </View>
              </View>
              {slot.status === 'DUE' && canRunPatrol(user) ? (
                <View style={{ marginTop: 12, gap: 8 }}>
                  <PrimaryButton size="small" title="Start patrol"
                    icon="check" loading={busyId === slot.id}
                    onPress={() => start(slot)} />
                  {canSkipPatrol(user) ? (
                    <GhostButton size="small" title="Skip window (QE/QM)"
                      onPress={() => setSkipFor(slot)} />
                  ) : null}
                </View>
              ) : null}
              {slot.status === 'IN_PROGRESS' && slot.inspection_id ? (
                <View style={{ marginTop: 12 }}>
                  <GhostButton size="small"
                    title={busyId === slot.id
                      ? 'Opening patrol…' : 'Open patrol checklist'}
                    onPress={() => open(slot)} />
                </View>
              ) : null}
            </View>
          );
        })}
        {skipFor ? (
          <View style={{ backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, borderRadius: 16, padding: 14 }}>
            <SectionTitle>
              Skip {skipFor.machine_code} {skipFor.window_label_ist} IST
            </SectionTitle>
            <Field label="Reason (required)" value={skipReason}
              onChangeText={setSkipReason}
              placeholder="Machine breakdown / no production run" />
            <PrimaryButton size="small" title="Skip slot"
              disabled={!skipReason.trim()}
              loading={busyId === skipFor.id} onPress={skip} />
            <View style={{ marginTop: 8 }}>
              <GhostButton size="small" title="Cancel"
                onPress={() => setSkipFor(null)} />
            </View>
          </View>
        ) : null}
        {items.length > 0 ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel="Refresh patrol list"
            accessibilityState={{ disabled: refreshing, busy: refreshing }}
            disabled={refreshing} onPress={refresh}
            style={({ pressed }) => ({ minHeight: 48, borderRadius: 12,
              borderWidth: 1, borderColor: C.border,
              backgroundColor: C.card, flexDirection: 'row', gap: 7,
              alignItems: 'center', justifyContent: 'center',
              opacity: refreshing ? 0.7 : pressed ? 0.85 : 1 })}>
            {refreshing
              ? <ActivityIndicator size="small" color={C.muted} />
              : <Icon name="sync" size={16} color={C.muted} />}
            <Text style={{ color: C.muted, fontFamily: FONT.semibold,
              fontWeight: '600', ...text(13, 17) }}>
              {refreshing ? 'Refreshing…' : 'Refresh'}
            </Text>
          </Pressable>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
