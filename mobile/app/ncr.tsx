/** NCR + 8D/CAPA (Phase 3) — stack route, 5 tabs unchanged.
 * Floor flow: my assigned CAPA actions, mark done with photo
 * proof (offline-safe encrypted queue), open NCRs for context.
 * Full 8D/5-Why/D8 sign-off stays desktop-first on web.
 * Obsidian + Daylight via theme tokens; explicit lineHeight,
 * includeFontPadding false, insets.bottom safe area. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canUpdateOwnCapa, canVerifyNcr } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  CapaAction, NcrRecord, QueuedCompletion, actionTypeLabel,
  completeActionOfflineSafe, completionProofError, fetchMyActions,
  fetchOpenNcrs, flushQueue, loadQueue, severityLabel,
} from '../src/lib/ncr';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function Ncr() {
  const { user } = useApp();
  const insets = useSafeAreaInsets();
  const [actions, setActions] = useState<CapaAction[] | null>(null);
  const [ncrs, setNcrs] = useState<NcrRecord[]>([]);
  const [queued, setQueued] = useState<QueuedCompletion[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [target, setTarget] = useState<CapaAction | null>(null);
  const [note, setNote] = useState('');
  const [photoUri, setPhotoUri] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    // Replay any offline completions first (idempotent server-side).
    // Explicit screen flush: own items + legacy unstamped ones;
    // another user's stamped items stay quarantined (global
    // auto-sync in the store flushes own items from anywhere).
    await flushQueue({ ownerId: user?.id, includeLegacy: true })
      .catch(() => {});
    setQueued((await loadQueue().catch(() => []))
      .filter((q) => !q.owner_id || q.owner_id === user?.id));
    try {
      const [mine, open] = await Promise.all([
        fetchMyActions(), fetchOpenNcrs(),
      ]);
      setActions(mine.data ?? []);
      setNcrs(open.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      if (actions === null) setActions([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickPhoto = async () => {
    const r = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.9,
    });
    if (!r.canceled && r.assets[0]) setPhotoUri(r.assets[0].uri);
  };

  const submitDone = async () => {
    if (!target) return;
    // CORRECTIVE: note + photo proof are mandatory (backend 422s
    // without them) — never queue a completion that cannot sync.
    const proofError = completionProofError(target, note, photoUri);
    if (proofError) {
      showAlert('Proof required', proofError);
      return;
    }
    setBusy(true);
    try {
      const result = await completeActionOfflineSafe(
        target, note, photoUri, user?.id);
      showAlert(
        result.queued ? 'Saved offline' : 'Action marked done',
        result.queued
          ? 'No connection — completion and photo proof are queued '
            + 'encrypted on this device and will sync automatically. '
            + 'It is NOT verified until a QE/QM checks it (four-eyes).'
          : 'A QE/QM other than you must verify it (four-eyes) '
            + 'before it counts toward NCR closure.');
      setTarget(null); setNote(''); setPhotoUri(null);
      load();
    } catch (e: any) {
      showAlert('Could not mark done', safeErrorMessage(e));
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
      <ScreenHeader title="NCR / 8D CAPA"
        subtitle="My actions · photo proof · four-eyes verify" />
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: S.md,
          paddingBottom: insets.bottom + S.xl }}>
        {queued.length > 0 ? (
          <Card style={{ borderColor: C.amber, borderWidth: 1,
            marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Icon name="clock" size={18} color={C.amber} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1, ...text(15, 20) }}>
                {queued.length} completion(s) waiting to sync
              </Text>
            </View>
            <Text style={{ color: C.muted, marginTop: 6,
              ...text(12.5, 18) }}>
              Queued offline with encrypted photo proof. They sync
              automatically when the server is reachable — not
              verified until a QE/QM checks them.
            </Text>
            {queued.map((q) => (
              <Text key={q.client_event_id}
                style={{ color: C.muted, marginTop: 4,
                  fontVariant: ['tabular-nums'], ...text(12.5, 18) }}>
                {q.ncr_number ?? 'NCR'} · queued{' '}
                {new Date(q.queued_at).toLocaleString()}
                {q.last_error ? ` · ${q.last_error}` : ''}
              </Text>
            ))}
            <GhostButton title="Sync now" icon="sync" size="small"
              onPress={load} />
          </Card>
        ) : null}

        <SectionTitle>My assigned actions</SectionTitle>
        {loadError && actions !== null && actions.length === 0 ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : actions === null ? <Skeleton height={96} />
        : actions.length === 0 ? (
          <EmptyState icon="checkCircle" title="No assigned actions"
            hint="CAPA actions assigned to you appear here." />)
        : actions.map((a) => (
          <Card key={a.id} style={{ marginBottom: S.sm,
            borderColor: a.is_overdue ? C.ng : C.border,
            borderWidth: 1 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Icon name={a.is_overdue ? 'xCircle' : 'clipboard'}
                size={18} color={a.is_overdue ? C.ng : C.muted} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1,
                fontVariant: ['tabular-nums'], ...text(15, 20) }}>
                {a.ncr_number ?? 'NCR'} · {actionTypeLabel(a.action_type)}
              </Text>
              <Text style={{
                color: a.is_overdue ? C.ngDark : C.amberDark,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(12.5, 17) }}>
                {a.is_overdue ? 'Overdue' : a.status}
              </Text>
            </View>
            <Text style={{ color: C.text, marginTop: 6,
              ...text(14, 20) }}>{a.description}</Text>
            {detailRow('Due date', a.due_date ?? '—')}
            {canUpdateOwnCapa(user) ? (
              <PrimaryButton title="Mark done" icon="checkCircle"
                size="small"
                onPress={() => {
                  setTarget(a); setNote(''); setPhotoUri(null);
                }} />
            ) : (
              <Text style={{ color: C.muted, marginTop: 6,
                ...text(12.5, 18) }}>
                View only — the assigned owner marks this done.
              </Text>
            )}
          </Card>
        ))}

        {target ? (
          <Card style={{ marginTop: S.md }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', ...text(15, 20) }}>
              Complete {target.ncr_number ?? 'action'}
            </Text>
            <Text style={{ color: C.muted, marginTop: 4,
              ...text(13, 19) }}>{target.description}</Text>
            {target.action_type === 'CORRECTIVE' ? (
              <Text style={{ color: C.amberDark, marginTop: 6,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(13, 19) }}>
                Corrective action: completion note and photo proof
                are both required.
              </Text>
            ) : null}
            <Field label={target.action_type === 'CORRECTIVE'
              ? 'Completion note *' : 'Completion note'}
              value={note}
              onChangeText={setNote} multiline
              placeholder="What was done?" />
            <Pressable accessibilityRole="button"
              accessibilityLabel={target.action_type === 'CORRECTIVE'
                ? 'Attach photo proof (required)'
                : 'Attach photo proof'}
              onPress={pickPhoto}
              style={{ minHeight: 48, borderRadius: 999,
                borderWidth: 1,
                borderColor: target.action_type === 'CORRECTIVE'
                  && !photoUri ? C.amber : C.border,
                alignItems: 'center', justifyContent: 'center',
                flexDirection: 'row', gap: 8, marginBottom: S.md }}>
              <Icon name="camera" size={18} color={C.text} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', ...text(14, 19) }}>
                {photoUri ? 'Photo proof attached'
                  : target.action_type === 'CORRECTIVE'
                    ? 'Attach photo proof *'
                    : 'Attach photo proof'}
              </Text>
            </Pressable>
            <PrimaryButton title="Mark done" icon="checkCircle"
              loading={busy}
              disabled={!!completionProofError(
                target, note, photoUri)}
              onPress={submitDone} />
            <GhostButton title="Cancel" onPress={() => setTarget(null)} />
            <Text style={{ color: C.muted, marginTop: S.sm,
              ...text(12.5, 18) }}>
              Offline? Completion + photo queue encrypted on-device
              and sync later. Verification is four-eyes: a QE/QM
              other than you.
            </Text>
          </Card>
        ) : null}

        <SectionTitle>Open NCRs</SectionTitle>
        {ncrs.length === 0 ? (
          <EmptyState icon="clipboard" title="No open NCRs"
            hint="Open non-conformance reports appear here." />)
        : ncrs.map((n) => (
          <Card key={n.id} style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1,
                fontVariant: ['tabular-nums'], ...text(15, 20) }}>
                {n.ncr_number}
              </Text>
              <Text style={{
                color: n.severity === 'CRITICAL' ? C.ngDark
                  : n.severity === 'MAJOR' ? C.amberDark : C.muted,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(12.5, 17) }}>
                {severityLabel(n.severity)}
              </Text>
            </View>
            <Text style={{ color: C.text, marginTop: 6,
              ...text(14, 20) }} numberOfLines={3}>
              {n.problem_statement}
            </Text>
            {detailRow('Machine / part',
              `${n.machine_code ?? '—'} · ${n.part_number ?? '—'}`)}
            {detailRow('Stage', n.requires_full_8d
              ? `${n.current_stage} · ${n.stage_label ?? ''}`
              : 'Correction only')}
            {n.requires_full_8d
              ? detailRow('Effectiveness', n.effectiveness_status)
              : null}
          </Card>
        ))}
        {canVerifyNcr(user) ? (
          <Text style={{ color: C.muted, marginTop: S.sm,
            ...text(12.5, 18) }}>
            Verify actions and record effectiveness on the web
            portal (8D is desktop-first).
          </Text>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
