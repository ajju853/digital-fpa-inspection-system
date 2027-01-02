/** Module 4 — Customer Complaint containment view (stack route,
 * 5 tabs unchanged). D3 countdown card, linked NCR shortcut,
 * offline-vault containment photo upload, read-only debit note.
 * Obsidian + Daylight via theme tokens; lime primary only. */
import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useLocalSearchParams, useRouter }
  from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../../src/lib/alert';
import { compressEvidencePhoto }
  from '../../src/lib/photoCompress';
import { useApp } from '../../src/lib/store';
import { canUploadComplaintEvidence, canViewComplaints }
  from '../../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, GhostButton, PrimaryButton, Screen,
  ScreenHeader, Skeleton,
} from '../../src/components/ui';
import { goBackOrHome } from '../../src/lib/navigation';
import { C, FONT, S } from '../../src/theme';
import { safeErrorMessage } from '../../src/lib/validate';
import {
  Complaint, fetchComplaint, flushEvidenceQueue, formatInr,
  loadEvidenceQueue, slaCountdown, uploadEvidenceOfflineSafe,
} from '../../src/lib/complaints';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function ComplaintDetail() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { user, t } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [complaint, setComplaint] = useState<Complaint | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);
  const [busy, setBusy] = useState(false);
  const [nowMs, setNowMs] = useState(Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const load = useCallback(async () => {
    if (!id || !canViewComplaints(user)) return;
    await flushEvidenceQueue(
      { ownerId: user?.id, includeLegacy: true }).catch(() => {});
    const queue = await loadEvidenceQueue().catch(() => []);
    setQueued(queue.filter(
      (q) => q.complaint_id === id
        && (!q.owner_id || q.owner_id === user?.id)).length);
    try {
      setComplaint(await fetchComplaint(id));
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e)
        || t('complaints.loadError'));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickAndUpload = async () => {
    if (!complaint) return;
    const picked = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.9,
    });
    if (picked.canceled || !picked.assets[0]) return;
    setBusy(true);
    try {
      const uri = await compressEvidencePhoto(
        picked.assets[0].uri, picked.assets[0].width);
      const result = await uploadEvidenceOfflineSafe(
        complaint, uri, user?.id);
      showAlert(t('complaints.containmentPhoto'),
        result.queued ? t('complaints.photoQueued')
          : t('complaints.photoUploaded'));
      load();
    } catch (e: any) {
      showAlert(t('complaints.containmentPhoto'),
        safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const row = (label: string, value: string) => (
    <View style={{ flexDirection: 'row',
      justifyContent: 'space-between', gap: S.md,
      paddingVertical: 6 }}>
      <Text style={{ color: C.muted, fontFamily: FONT.semibold,
        fontWeight: '600', ...text(13, 18) }}>{label}</Text>
      <Text style={{ color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', flex: 1, textAlign: 'right',
        fontVariant: ['tabular-nums'], ...text(14, 19) }}
        numberOfLines={2}>{value}</Text>
    </View>
  );

  const d3 = complaint
    ? slaCountdown(complaint.sla?.D3, complaint.status, nowMs)
    : null;
  const toneColor = d3?.tone === 'ng' ? C.ngDark
    : d3?.tone === 'warn' ? '#B45309'
    : d3?.tone === 'ok' ? C.okDark : C.muted;

  return (
    <Screen>
      <ScreenHeader title={t('complaints.title')}
        subtitle={complaint?.complaint_no ?? ''} />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + S.lg,
        gap: S.md }}>
        {!canViewComplaints(user) && (
          <EmptyState title={t('complaints.noAccess')} hint="" />)}
        {canViewComplaints(user) && !complaint && !loadError && (
          <Skeleton height={160} />)}
        {loadError && (
          <ErrorBox message={loadError} onRetry={load} />)}
        {complaint && d3 && (
          <>
            <Card>
              <Text style={{ color: C.muted,
                fontFamily: FONT.semibold, fontWeight: '600',
                ...text(12, 16) }}>
                {t('complaints.d3Countdown')}
              </Text>
              <Text style={{ color: toneColor,
                fontFamily: FONT.heading, fontWeight: '800',
                fontVariant: ['tabular-nums'], ...text(32, 38) }}>
                {d3.text}
              </Text>
              <Text style={{ color: C.muted, ...text(13, 18) }}>
                {t('complaints.d3Due', {
                  when: complaint.sla?.D3?.due_at_ist
                    ?? t('complaints.noData') })}
              </Text>
              <View style={{ flexDirection: 'row',
                flexWrap: 'wrap', gap: 6, marginTop: S.sm }}>
                {(['D3', 'D4', 'D6', 'D8'] as const).map((stage) => {
                  const cd = slaCountdown(complaint.sla?.[stage],
                    complaint.status, nowMs);
                  return (
                    <View key={stage} style={{
                      borderWidth: 1, borderColor: C.border,
                      borderRadius: 999, paddingHorizontal: 10,
                      paddingVertical: 4 }}>
                      <Text style={{ color: C.text,
                        fontVariant: ['tabular-nums'],
                        ...text(12, 16) }}>
                        {t(`complaints.sla.${stage}` as any)} · {cd.text}
                      </Text>
                    </View>);
                })}
              </View>
            </Card>

            <Card>
              {row(t('complaints.customer'),
                complaint.customer_name)}
              {row(t('complaints.part'),
                complaint.part_number ?? t('complaints.noData'))}
              {row(t('complaints.lot'),
                complaint.affected_lot_code
                  ?? t('complaints.noData'))}
              {row(t('complaints.reportedQty'),
                complaint.reported_qty.toLocaleString('en-IN'))}
              {row(t('complaints.severity'),
                `${complaint.severity} · ${complaint.discipline}`)}
              {row(t('complaints.status'), complaint.status)}
              <Text style={{ color: C.muted, marginTop: S.sm,
                ...text(14, 20) }}>{complaint.description}</Text>
              {complaint.ncr_number && (
                <View style={{ marginTop: S.md }}>
                  <GhostButton
                    title={`${t('complaints.openNcr')}: ${complaint.ncr_number}`}
                    onPress={() => router.push(
                      `/ncr?id=${complaint.ncr_id}` as any)} />
                </View>)}
            </Card>

            <Card>
              <Text style={{ color: C.text,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(16, 21) }}>
                {t('complaints.containmentPhoto')}
              </Text>
              <Text style={{ color: C.muted, marginVertical: S.sm,
                ...text(13, 18) }}>
                {t('complaints.offlineNote')}
              </Text>
              {queued > 0 && (
                <Text style={{ color: '#B45309',
                  marginBottom: S.sm, ...text(13, 18) }}>
                  {t('complaints.queued', { count: queued })}
                </Text>)}
              {canUploadComplaintEvidence(user) && (
                <PrimaryButton title={t('complaints.uploadPhoto')}
                  loading={busy} disabled={busy}
                  onPress={pickAndUpload} />)}
            </Card>

            <Card>
              <Text style={{ color: C.text,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(16, 21) }}>
                {t('complaints.debitNote')}
              </Text>
              {complaint.debit_notes.length === 0 && (
                <Text style={{ color: C.muted,
                  marginTop: S.sm, ...text(14, 20) }}>
                  {t('complaints.debitNone')}
                </Text>)}
              {complaint.debit_notes.map((note) => (
                <View key={note.id}>
                  {row(note.dn_number,
                    `${note.status} · ${formatInr(note.total_inr)}`)}
                </View>
              ))}
              <Text style={{ color: C.muted, marginTop: S.sm,
                ...text(13, 18) }}>
                {t('complaints.debitReadOnly')}
              </Text>
            </Card>

            <Pressable accessibilityRole="button"
              onPress={() => goBackOrHome(router)}
              style={{ alignSelf: 'center', padding: S.sm }}>
              <Text style={{ color: C.muted, ...text(14, 20) }}>
                {t('qms.goBack')}
              </Text>
            </Pressable>
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
