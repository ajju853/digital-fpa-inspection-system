/** Changeover Clearance (Phase 4) — stack route, 5 tabs unchanged.
 * 4-step wizard: 1 clear old line, 2 barcode guard (reuses the
 * existing Scanner; old-part/duplicate/unregistered/wrong-revision
 * scans show a bold red warning), 3 setup checks + proof photos
 * (camera), 4 four-eyes QE/QM sign-off. Clearing raises an FPA
 * requirement — it never approves the first piece. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import {
  canClearChangeover, canCreateChangeover,
} from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { Scanner } from '../src/components/scanner';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  CHECK_LABELS, ChangeoverRecord, MANDATORY_CHECKS, PhotoKind,
  blockerLabel, blockChangeover, clearChangeover, createChangeover,
  fetchChangeovers, patchChecks, unblockChangeover,
  uploadChangeoverPhoto,
  verifyBarcode, wizardStep,
} from '../src/lib/changeover';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
const PHOTO_KINDS: PhotoKind[] = [
  'EMPTY_LINE', 'NEW_LABEL', 'TOOL_SETUP',
];
const STEP_TITLES = ['Clear old', 'Barcode guard', 'Setup check',
  '4-eyes sign'];

interface MachineRow { id: string; code: string; name: string }
interface PartRow {
  id: string; part_number: string;
  revisions?: { id: string; revision_code: string }[];
}

export default function Changeover() {
  const { user } = useApp();
  const insets = useSafeAreaInsets();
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
      showAlert('Could not load masters', safeErrorMessage(e));
    }
  };

  const create = async () => {
    const toPart = parts.find((p) => p.id === form.to_part_id);
    const fromPart = parts.find((p) => p.id === form.from_part_id);
    const toRev = toPart?.revisions?.[0];
    if (!form.machine_id || !toPart || !toRev) {
      showAlert('Select machine and new part',
        'The new part needs a current revision to clear against.');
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
      showAlert('Could not start changeover', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const onBarcode = async (code: string) => {
    if (!detail || busy) return;
    setBusy(true);
    try {
      const record = await verifyBarcode(detail.id, code.trim());
      setDetail(record);
      setBarcodeError(null);
      showAlert('Barcode verified',
        'New-part label matches part and revision.');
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
      showAlert('Could not save check', safeErrorMessage(e));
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
      setDetail(await uploadChangeoverPhoto(
        detail.id, kind, result.assets[0].uri));
    } catch (e: any) {
      showAlert('Photo upload failed', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const clear = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      const record = await clearChangeover(detail.id);
      setDetail(record);
      showAlert('Setup cleared',
        'An approved FPA is still required before production '
        + 'release.');
      load();
    } catch (e: any) {
      showAlert('Cannot clear yet', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const unblock = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      setDetail(await unblockChangeover(detail.id));
      load();
    } catch (e: any) {
      showAlert('Could not unblock', safeErrorMessage(e));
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
      showAlert('Could not block', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const step = detail ? wizardStep(detail) : 1;
  const isRequester = !!detail && !!user
    && detail.requested_by === user.id;

  return (
    <Screen>
      <ScreenHeader title="Changeover clearance"
        subtitle="Anti-mix barcode guard · four-eyes sign-off" />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
      }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}

        {!detail && !creating ? (
          <>
            {canCreateChangeover(user) ? (
              <PrimaryButton title="Start changeover" icon="change4m"
                onPress={openCreate} />
            ) : null}
            {records === null ? <Skeleton height={120} /> : null}
            {records && records.length === 0 ? (
              <EmptyState icon="change4m" title="No changeovers"
                hint="Start a clearance when a machine switches part." />
            ) : null}
            {(records ?? []).map((r) => (
              <Card key={r.id}
                accessibilityLabel={`Open ${r.clearance_number}`}
                onPress={() => { setDetail(r);
                  setBarcodeError(null); }}>
                <Text style={{ color: C.text,
                  fontFamily: FONT.heading, fontWeight: '700',
                  ...text(16, 20) }}>
                  {r.clearance_number} · {r.machine_code ?? ''}
                </Text>
                <Text style={{ color: C.muted, ...text(13, 17) }}>
                  {r.from_part_number ?? '—'} to{' '}
                  {r.to_part_number ?? '—'}
                  {r.to_revision_code
                    ? ` (${r.to_revision_code})` : ''} ·{' '}
                  {r.status.replace(/_/g, ' ')}
                </Text>
              </Card>
            ))}
          </>
        ) : null}

        {creating ? (
          <Card>
            <SectionTitle>Start changeover</SectionTitle>
            <Text style={{ color: C.muted, ...text(13, 17) }}>
              Machine
            </Text>
            {machines.slice(0, 41).map((m) => (
              <Pressable key={m.id} accessibilityRole="button"
                accessibilityLabel={`Machine ${m.code}`}
                accessibilityState={{
                  selected: form.machine_id === m.id }}
                onPress={() => setForm({ ...form, machine_id: m.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.machine_id === m.id ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.machine_id === m.id ? 'Selected: ' : ''}
                  {m.code} — {m.name}
                </Text>
              </Pressable>
            ))}
            <Text style={{ color: C.muted, marginTop: 8,
              ...text(13, 17) }}>Old part</Text>
            {parts.map((p) => (
              <Pressable key={`from-${p.id}`} accessibilityRole="button"
                accessibilityLabel={`Old part ${p.part_number}`}
                onPress={() => setForm({
                  ...form, from_part_id: p.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.from_part_id === p.id
                    ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.from_part_id === p.id ? 'Selected: ' : ''}
                  {p.part_number}
                </Text>
              </Pressable>
            ))}
            <Text style={{ color: C.muted, marginTop: 8,
              ...text(13, 17) }}>New part</Text>
            {parts.map((p) => (
              <Pressable key={`to-${p.id}`} accessibilityRole="button"
                accessibilityLabel={`New part ${p.part_number}`}
                onPress={() => setForm({ ...form, to_part_id: p.id })}
                style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={{
                  color: form.to_part_id === p.id ? C.text : C.muted,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  {form.to_part_id === p.id ? 'Selected: ' : ''}
                  {p.part_number}
                </Text>
              </Pressable>
            ))}
            <PrimaryButton title="Start clearance" loading={busy}
              disabled={!form.machine_id || !form.to_part_id}
              onPress={create} />
            <View style={{ marginTop: 8 }}>
              <GhostButton title="Cancel"
                onPress={() => setCreating(false)} />
            </View>
          </Card>
        ) : null}

        {detail ? (
          <>
            <GhostButton title="Back to register"
              onPress={() => { setDetail(null); load(); }} />
            <Card>
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', ...text(18, 22) }}>
                {detail.clearance_number} · {detail.machine_code}
              </Text>
              <Text style={{ color: C.muted, ...text(14, 18) }}>
                {detail.from_part_number ?? '—'} to{' '}
                {detail.to_part_number ?? '—'}
                {detail.to_revision_code
                  ? ` (${detail.to_revision_code})` : ''} ·{' '}
                {detail.status.replace(/_/g, ' ')}
              </Text>
              <View style={{ flexDirection: 'row', gap: 6,
                marginTop: 10, flexWrap: 'wrap' }}>
                {STEP_TITLES.map((title, i) => (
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
                      {i + 1}. {title}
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
                    Wrong barcode — do not use this bin/label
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
                <SectionTitle>Step 2 · Scan new-part barcode</SectionTitle>
                <Text style={{ color: C.muted, ...text(13, 17) }}>
                  Label format PART_NUMBER|REVISION_CODE. Old-part,
                  duplicate, unregistered and wrong-revision scans
                  are rejected and audited.
                </Text>
                <Scanner
                  hint="Scan the new part / bin card label"
                  manualLabel="New part barcode"
                  onCode={(code) => onBarcode(code)} />
              </Card>
            ) : null}
            {detail.barcode_match_ok ? (
              <Card>
                <Text style={{ color: C.okDark,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(14, 18) }}>
                  Barcode verified: {detail.scanned_new_barcode}
                </Text>
              </Card>
            ) : null}

            {detail.is_open && canCreateChangeover(user) ? (
              <Card>
                <SectionTitle>Steps 1 + 3 · Checks and proof photos</SectionTitle>
                {MANDATORY_CHECKS.map((key) => (
                  <Pressable key={key} accessibilityRole="checkbox"
                    accessibilityLabel={CHECK_LABELS[key]}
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
                      {CHECK_LABELS[key]}
                    </Text>
                  </Pressable>
                ))}
                {PHOTO_KINDS.map((kind) => {
                  const count = detail.photos.filter(
                    (p) => p.photo_kind === kind).length;
                  return (
                    <View key={kind} style={{ marginTop: 8 }}>
                      <GhostButton
                        title={`${kind.replace(/_/g, ' ')} photo`
                          + (count ? ` (${count})` : '')}
                        icon="camera"
                        onPress={() => capturePhoto(kind)} />
                    </View>
                  );
                })}
              </Card>
            ) : null}

            {detail.is_open ? (
              <Card>
                <SectionTitle>Step 4 · Four-eyes sign-off</SectionTitle>
                {detail.clear_blockers.length > 0 ? (
                  <Text style={{ color: C.muted, ...text(14, 18) }}>
                    Still needed:{' '}
                    {detail.clear_blockers.map(blockerLabel)
                      .join(', ')}
                  </Text>
                ) : (
                  <Text style={{ color: C.muted, ...text(14, 18) }}>
                    All gates met. A QE/QM other than the requester
                    must clear.
                  </Text>
                )}
                {canClearChangeover(user) ? (
                  <>
                    <View style={{ marginTop: 10 }}>
                      <PrimaryButton title="Clear setup" icon="check"
                        loading={busy}
                        disabled={!detail.can_clear || isRequester}
                        onPress={clear} />
                    </View>
                    {isRequester ? (
                      <Text style={{ color: C.muted, marginTop: 6,
                        ...text(13, 17) }}>
                        Four-eyes: you requested this clearance, so
                        another QE/QM must sign off.
                      </Text>
                    ) : null}
                    {detail.status === 'BLOCKED' ? (
                      <View style={{ marginTop: 8 }}>
                        <GhostButton title="Unblock line"
                          onPress={unblock} />
                      </View>
                    ) : null}
                    <Field label="Block reason" value={blockReason}
                      onChangeText={setBlockReason}
                      placeholder="Wrong tool / mixing risk" />
                    <GhostButton title="Block line" danger
                      onPress={block} />
                  </>
                ) : (
                  <Text style={{ color: C.muted, marginTop: 6,
                    ...text(13, 17) }}>
                    Inspector/Admin cannot clear — QE/QM sign-off
                    required.
                  </Text>
                )}
              </Card>
            ) : null}
            {detail.status === 'CLEARED' ? (
              <Card>
                <Text style={{ color: C.okDark,
                  fontFamily: FONT.semibold, fontWeight: '600',
                  ...text(15, 19) }}>
                  Setup cleared. FPA requirement raised — an approved
                  FPA is still required before production release.
                </Text>
              </Card>
            ) : null}
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
