/** Screen 8 — Machine QR scanner (centre Scan tab; the single scan
 * route — no duplicate stack route, no back arrow on a tab).
 * POST /machines/qr/validate → Machine Identified sheet. Camera is
 * native expo-camera, no CDN decoder — manual entry works fully offline. */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { Modal, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../../src/lib/alert';
import { useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp, newId, newIdempotencyKey } from '../../src/lib/store';
import { newUuid } from '../../src/lib/offlineSync';
import { Machine } from '../../src/lib/types';
import { Scanner } from '../../src/components/scanner';
import { EmptyState, GhostButton, IconTile, PrimaryButton, Screen } from '../../src/components/ui';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTabBarInset } from '../../src/lib/layout';
import { C, FONT, R, S } from '../../src/theme';
import { safeErrorMessage, validateQrPayload } from '../../src/lib/validate';
import { inspectBlockedCopy } from '../../src/lib/roles';

export default function ScanQr() {
  const router = useRouter(); const { setDraft, canInspect, user, t } = useApp(); const insets = useSafeAreaInsets(); const tabBarInset = useTabBarInset();
  const [machine, setMachine] = useState<Machine | null>(null); const [busy, setBusy] = useState(false);
  // Synchronous guard: the scanner lock releases after 1200ms, but a
  // slow validate would otherwise re-fire from the same QR still in
  // frame and stack duplicate requests / alerts.
  const busyRef = useRef(false);
  const onCode = useCallback(async (raw: string) => {
    if (busyRef.current) return;
    const v = validateQrPayload(raw);
    if (!v.ok) return showAlert(t('scan.invalidQr'), v.errorKey ? t(v.errorKey as any) : v.error);
    busyRef.current = true; setBusy(true);
    try {
      const d = await api<any>('/machines/qr/validate', { method: 'POST', body: { qr_payload: v.value } });
      setMachine(d.machine ?? d);
    } catch (e: any) { showAlert(t('scan.notIdentified'), e?.status === 404 || e?.status === 422 ? t('scan.notIdentifiedBody') : safeErrorMessage(e)); }
    finally { busyRef.current = false; setBusy(false); }
  }, [t]);
  // Stable identity so the memoised Scanner (and its CameraView) is
  // not re-rendered by busy/machine state changes on this screen.
  const pickFallback = useMemo(() => ({ label: t('scan.pickMachine'), icon: 'machine' as const, onPress: () => router.push('/areas') }), [router, t]);
  if (!canInspect) { const blocked = inspectBlockedCopy(user); return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center', paddingBottom: tabBarInset }} icon="lock" title={t(blocked.kind === 'admin' ? 'shared.blockedAdminTitle' : 'shared.blockedRestrictedTitle')} hint={t(blocked.kind === 'admin' ? 'shared.blockedAdminHint' : 'shared.blockedRestrictedHint')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>; }
  const start = () => {
    if (!machine) return;
    setDraft({ localId: newId('draft'), machine, batchLot: '', barcodes: [], checkpoints: [], results: {}, photoUris: [], idempotencyKey: newIdempotencyKey(), clientInspectionId: newUuid(), updatedAt: Date.now() });
    setMachine(null); router.push('/part-info');
  };
  return (
    <Screen>
      <View style={{ paddingTop: insets.top + 8, paddingHorizontal: S.md, paddingBottom: 6 }}>
        <Text accessibilityRole="header" style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, textAlign: 'center' }}>{t('scan.title')}</Text>
        <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, marginTop: 3, textAlign: 'center' }} numberOfLines={1}>{t('scan.subtitle')}</Text>
      </View>
      {/* Scrollable with tab-bar clearance (this screen is also the
          centre Scan tab): content never hides under the floating pill. */}
      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingBottom: tabBarInset }}>
      {/* One compact fallback card inside the scanner: Type code |
          Pick machine side by side — never two stacked sections
          clipping under the floating tab bar. */}
      <Scanner hint="" manualLabel={t('scan.manualLabel')} onCode={onCode} active={!machine}
        onPickFallback={pickFallback} />
      {busy ? <Text accessibilityLiveRegion="polite" style={{ color: C.text, textAlign: 'center', marginTop: S.sm, lineHeight: 20, fontFamily: FONT.heading, fontWeight: '700' }}>{t('scan.validating')}</Text> : null}
      </ScrollView>
      <Modal visible={!!machine} transparent animationType="slide" onRequestClose={() => setMachine(null)}>
        <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
          <View style={{ backgroundColor: C.card, borderTopLeftRadius: R.hero, borderTopRightRadius: R.hero, borderWidth: 1, borderColor: C.border, padding: S.lg, paddingBottom: Math.max(insets.bottom, S.lg) + S.sm, maxHeight: '92%' }}>
            <View style={{ alignSelf: 'center', width: 44, height: 5, borderRadius: 3, backgroundColor: C.card2, marginBottom: S.md }} />
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
              <IconTile name="machine" size={52} iconSize={26} radius={14} bg={C.surfaceMuted} color={C.text} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={{ color: C.okDark, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, letterSpacing: 1.2 }}>{t('scan.machineIdentified')}</Text>
                <Text style={{ color: C.text, fontSize: 24, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, marginTop: 3, lineHeight: 29 }} numberOfLines={2} ellipsizeMode="tail">{machine?.name}</Text>
                <Text style={{ color: C.muted, marginTop: 2, lineHeight: 20 }} numberOfLines={2}>{machine?.code || ''}{(machine?.area?.name || machine?.area_name) ? ` · ${machine?.area?.name || machine?.area_name}` : ''}</Text>
              </View>
            </View>
            <View style={{ gap: S.sm, marginTop: S.lg }}>
              <PrimaryButton title={t('shared.startInspection')} icon="arrowRight" onPress={start} />
              <GhostButton title={t('scan.scanAgain')} icon="qr" onPress={() => setMachine(null)} />
            </View>
          </View>
        </View>
      </Modal>
    </Screen>
  );
}
