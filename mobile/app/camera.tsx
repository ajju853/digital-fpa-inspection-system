/** Screen 17 — Camera capture: compress → POST photos → multipart upload */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto as compress } from '../src/lib/photoCompress';
import { CameraView, CameraViewType, useCameraPermissions } from '../src/components/cameraView';
import * as ImagePicker from 'expo-image-picker';
import { useFocusEffect, useLocalSearchParams, useNavigation, useRouter } from 'expo-router';
import { api, uploadPhoto, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen, StickyFooter } from '../src/components/ui';
import { useLayout } from '../src/lib/layout';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { newUuid } from '../src/lib/offlineSync';
import {
  deleteRawPhotoCache, deleteVaultPhoto, persistCapturedPhoto,
} from '../src/lib/photoVault';
import { supersedeBarcodePhotos } from '../src/lib/barcodePhotos';
import { VaultImage } from '../src/components/VaultImage';
import { validPhotoType, validReturnTo, validUuidParam } from '../src/lib/deeplink';
import { enumLabel } from '../src/i18n';

const FLEX1 = { flex: 1 } as const;

// 1600px-max JPEG rule lives in lib/photoCompress, shared with the
// NCR/changeover/IQC proof-photo flows.
export { compress };

// Memoised so busy toggles / draft edits don't re-render (and
// re-decrypt) every attached-photo thumbnail.
const PhotoTile = React.memo(function PhotoTile({ item, index, uploadedLabel, localLabel, openA11y, onOpen }: {
  item: { uri: string; photo_type: string; serverPhotoId?: string; clientPhotoId?: string };
  index: number;
  uploadedLabel: string; localLabel: string; openA11y: string;
  onOpen: (uri: string, title: string) => void;
}) {
  const uploaded = !!item.serverPhotoId;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={openA11y} style={{ width: '31.5%', aspectRatio: 1, minHeight: 48 }} onPress={() => onOpen(item.uri, item.photo_type)}>
      <VaultImage uri={item.uri} thumbnail style={{ flex: 1, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
      <View pointerEvents="none" style={{ position: 'absolute', top: 6, left: 6, backgroundColor: 'rgba(18,20,18,0.82)', borderRadius: 6, paddingHorizontal: 5, paddingVertical: 1 }}>
        <Text style={{ color: C.white, fontSize: 10, fontFamily: FONT.semibold, fontWeight: '600' }}>#{index + 1}</Text>
      </View>
      <View pointerEvents="none" style={{ position: 'absolute', left: 6, right: 6, bottom: 6, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: uploaded ? 'rgba(21,101,52,0.92)' : 'rgba(18,20,18,0.82)', borderRadius: 999, paddingHorizontal: 6, paddingVertical: 2 }}>
        <Icon name={uploaded ? 'checkCircle' : 'clock'} size={11} color={C.white} />
        <Text numberOfLines={1} style={{ color: C.white, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }}>{uploaded ? uploadedLabel : localLabel}</Text>
      </View>
    </Pressable>
  );
});
export default function CameraCapture() {
  const params = useLocalSearchParams<{ photoType?: string; checkpointId?: string; returnTo?: string }>();
  // SEC-FPA-030: allowlist deep-link params before they shape the draft.
  const photoType = validPhotoType(params.photoType);
  const checkpointId = validUuidParam(params.checkpointId) ?? undefined;
  const returnTo = validReturnTo(params.returnTo);
  const { draft, setDraft, t } = useApp(); const router = useRouter(); const layout = useLayout();
  const navigation = useNavigation();
  useEffect(() => {
    navigation.setOptions({
      title: t('camera.title'),
      headerRight: () => (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 3 }}>
          <Icon name="lock" size={11} color={C.muted} />
          <Text style={{ color: C.muted, fontSize: 10.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('camera.vaultBadge')}</Text>
        </View>
      ),
    });
  }, [navigation, t]);
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraViewType>(null); const [busy, setBusy] = useState(false);
  // Synchronous guard: `busy` state alone lets a double-tap shutter /
  // gallery (same tick, before re-render) start two attaches that race
  // on the stale draft closure and lose a photo.
  const busyRef = useRef(false);
  const draftRef = useRef(draft); draftRef.current = draft;
  // Source width of the capture/pick being attached, so compress()
  // can skip the resize pass for already-small images.
  const captureWidthRef = useRef<number | undefined>(undefined);
  // This screen stays mounted under pushed routes (golden-compare,
  // image-preview, summary) — unmount the native camera on blur so
  // it isn't held (and draining battery) behind them.
  const [focused, setFocused] = useState(true);
  useFocusEffect(useCallback(() => {
    setFocused(true);
    return () => setFocused(false);
  }, []));
  const openPhoto = useCallback((uri: string, title: string) => router.push({ pathname: '/image-preview', params: { uri, title } }), [router]);
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="camera" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const attach = async (rawUri: string, guardHeld = false) => {
    if (!guardHeld) {
      if (busyRef.current) return;
      busyRef.current = true; setBusy(true);
    }
    try {
      const compressed = await compress(rawUri, captureWidthRef.current);
      captureWidthRef.current = undefined;
      const clientPhotoId = newUuid();
      // Copy into the encrypted app-private vault (FPA-QA-018) — the
      // cache URI from camera/picker/manipulator is plaintext and
      // OS-purgeable. Failure is surfaced; the photo is never silently
      // kept as a cache URI.
      let uri: string;
      try {
        uri = await persistCapturedPhoto(compressed, clientPhotoId, undefined, { seedPreview: true });
      } catch (e: any) {
        // Photo not saved: remove the plaintext raw/compressed cache
        // copies too (SEC-FPA-015) — retake starts clean.
        await deleteRawPhotoCache(rawUri).catch(() => {});
        if (compressed !== rawUri) await deleteRawPhotoCache(compressed).catch(() => {});
        showAlert(t('camera.secureFailed'),
          t('camera.secureFailedBody', { error: safeErrorMessage(e) }));
        return;
      }
      // SEC-FPA-015: persistCapturedPhoto deletes the compressed copy it
      // was given, but the ORIGINAL camera/picker cache file is a second
      // plaintext evidence copy — delete it as well.
      if (rawUri !== compressed) await deleteRawPhotoCache(rawUri).catch(() => {});
      // checkpoint_id links evidence to its checkpoint so a photo_required
      // checkpoint's submit gate can be satisfied from mobile (QA-07).
      const entry = { uri, photo_type: photoType, checkpoint_id: checkpointId, clientPhotoId };
      // Barcode label retake supersedes the previous label photo of
      // that type (tombstoning a server-held one for sync DELETE);
      // its vault file is deleted so only the current label remains.
      const superseded = supersedeBarcodePhotos(
        draftRef.current ?? draft, photoType);
      for (const oldUri of superseded.supersededUris) {
        void deleteVaultPhoto(oldUri).catch(() => {});
      }
      const baseDraft = superseded.draft;
      const next = { ...baseDraft, photoUris: [...baseDraft.photoUris, entry], updatedAt: Date.now() };
      setDraft(next);
      if (baseDraft.serverId) {
        try {
          const ph = await api<any>(`/inspections/${baseDraft.serverId}/photos`, { method: 'POST', body: { id: entry.clientPhotoId, photo_type: entry.photo_type, checkpoint_id: entry.checkpoint_id, content_type: 'image/jpeg' } });
          await uploadPhoto(ph.id, uri);
          // Merge into the LATEST draft (user may have navigated/edited
          // while the upload ran) — never resurrect the stale closure.
          const latest = draftRef.current ?? next;
          setDraft({ ...latest, photoUris: latest.photoUris.map((x) => (x.uri === uri ? { ...x, serverPhotoId: ph.id } : x)), updatedAt: Date.now() });
        } catch (e: any) {
          showAlert(isNetworkError(e) ? t('camera.savedLocally') : t('camera.uploadPending'), isNetworkError(e) ? t('camera.savedLocallyBody') : safeErrorMessage(e));
        }
      }
    } finally {
      busyRef.current = false; setBusy(false);
    }
  };
  const shoot = async () => {
    if (busyRef.current) return;
    // Hold the guard during capture itself, not only during attach:
    // a second shutter tap while takePictureAsync is in flight must
    // not start a second capture.
    busyRef.current = true; setBusy(true);
    try {
      const pic = await cam.current?.takePictureAsync({ quality: 0.85 });
      if (pic?.uri) { captureWidthRef.current = pic.width; await attach(pic.uri, true); }
      else { busyRef.current = false; setBusy(false); showAlert(t('camera.capture'), t('camera.notReady')); }
    } catch (e: any) {
      busyRef.current = false; setBusy(false);
      showAlert(t('camera.capture'), safeErrorMessage(e));
    }
  };
  const pick = async () => {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true);
    try {
      const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
      if (!r.canceled && r.assets[0]) { captureWidthRef.current = r.assets[0].width; await attach(r.assets[0].uri, true); }
      else { busyRef.current = false; setBusy(false); }
    } catch (e: any) {
      busyRef.current = false; setBusy(false);
      showAlert(t('camera.pickGallery'), safeErrorMessage(e));
    }
  };
  return (
    <Screen>
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingBottom: S.md }}>
      {Platform.OS !== 'web' && perm?.granted ? (
        <View style={{ height: Math.min(360, Math.max(210, layout.height * 0.4)), margin: S.md, marginBottom: S.sm, borderRadius: R.hero, overflow: 'hidden', backgroundColor: C.obsidian, borderWidth: 1, borderColor: C.border }}>
          {focused ? <CameraView ref={cam} style={FLEX1} facing="back" /> : <View style={FLEX1} />}
          {/* Encrypted-vault pill over the dark live preview. */}
          <View pointerEvents="none" style={{ position: 'absolute', top: 14, left: 14, backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4, flexDirection: 'row', alignItems: 'center', gap: 5 }}>
            <Icon name="lock" size={12} color={C.onPrimary} />
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>{t('camera.encryptedVault')}</Text>
          </View>
          <View pointerEvents="none" style={{ position: 'absolute', bottom: 14, alignSelf: 'center', backgroundColor: 'rgba(18,20,18,0.78)', borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 5 }}>
            <Text style={{ color: C.white, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('camera.livePreview')} · {t('camera.livePreviewMeta')}</Text>
          </View>
        </View>
      ) : (
        <Card style={{ margin: S.md, marginBottom: S.sm, alignItems: 'center', paddingVertical: S.lg, backgroundColor: C.card }}>
          <IconTile name="camera" size={68} iconSize={32} bg={C.surfaceMuted} color={C.neutralIcon} />
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16, marginTop: S.md, textAlign: 'center', lineHeight: 21 }}>{Platform.OS === 'web' ? t('camera.usePickerWeb') : t('camera.permissionNeeded')}</Text>
          {Platform.OS !== 'web' && perm && !perm.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title={t('camera.allow')} icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <View style={{ paddingHorizontal: S.md, gap: S.sm }}>
        {Platform.OS !== 'web' && perm?.granted ? (
          <View style={{ alignItems: 'center', paddingVertical: S.xs }}>
            {/* White shutter with acid-lime ring — glove target. */}
            <Pressable accessibilityRole="button"
              accessibilityLabel={busy ? t('camera.processing') : t('camera.capture')}
              accessibilityState={{ disabled: busy }} disabled={busy} onPress={shoot}
              style={({ pressed }) => ({
                width: 80, height: 80, borderRadius: 40, backgroundColor: C.white,
                borderWidth: 5, borderColor: C.primaryDeep, alignItems: 'center', justifyContent: 'center',
                opacity: busy ? 0.55 : pressed ? 0.85 : 1, transform: [{ scale: pressed ? 0.96 : 1 }],
              })}>
              <View style={{ width: 58, height: 58, borderRadius: 29, borderWidth: 2, borderColor: 'rgba(18,20,18,0.18)' }} />
            </Pressable>
            <Text accessibilityLiveRegion="polite" style={{ color: busy ? C.text : C.muted, fontFamily: FONT.heading, fontWeight: '700', marginTop: 8 }}>
              {busy ? t('camera.processing') : t('camera.capture')}
            </Text>
          </View>
        ) : null}
        <View style={{ backgroundColor: C.surfaceMuted, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 7, flexDirection: 'row', alignItems: 'center', gap: 7 }}>
          <View style={{ width: 14, height: 14, flexShrink: 0 }}><Icon name="lock" size={14} color={C.muted} /></View>
          <Text style={{ color: C.muted, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', flex: 1, minWidth: 0, lineHeight: 15 }}>
            {t('camera.vaultNote')}
          </Text>
        </View>
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <View style={{ flex: 1 }}><GhostButton title={busy ? t('camera.processing') : t('camera.pickGallery')} icon="image" onPress={() => { if (!busy) pick(); }} /></View>
          <View style={{ flex: 1 }}><GhostButton title={t('camera.goldenOverlay')} icon="goldenSample" onPress={() => { if (!busy) router.push('/golden-compare'); }} /></View>
        </View>
      </View>
      <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, paddingHorizontal: S.md, paddingTop: S.md }}>{t('camera.attached', { count: draft.photoUris.length })}</Text>
      <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, paddingHorizontal: S.md, marginTop: 4 }}>{t('camera.instruction')}</Text>
      {draft.photoUris.length === 0 ? (
        <Text style={{ color: C.muted, paddingHorizontal: S.md, paddingTop: S.sm }}>{t('camera.none')}</Text>
      ) : (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, padding: S.md, paddingTop: S.sm }}>
          {draft.photoUris.map((item, i) => (
            <PhotoTile key={item.clientPhotoId ?? item.uri} item={item} index={i} uploadedLabel={t('camera.uploaded')} localLabel={t('camera.localOnly')} openA11y={t('flow.camera.openAttachedA11y', { index: i + 1, type: enumLabel(t, 'flow.photoType', item.photo_type), state: item.serverPhotoId ? t('flow.camera.stateUploaded') : t('flow.camera.stateLocalOnly') })} onOpen={(uri, type) => openPhoto(uri, enumLabel(t, 'flow.photoType', type))} />
          ))}
          <Pressable accessibilityRole="button" accessibilityLabel={t('camera.addMore')} disabled={busy}
            onPress={() => { if (!busy) pick(); }}
            style={{ width: '31.5%', aspectRatio: 1, minHeight: 48, borderRadius: 14, borderWidth: 1, borderStyle: 'dashed', borderColor: C.border, backgroundColor: C.card, alignItems: 'center', justifyContent: 'center', gap: 4, opacity: busy ? 0.55 : 1 }}>
            <Icon name="plus" size={20} color={C.muted} />
            <Text numberOfLines={1} style={{ color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('camera.addMore')}</Text>
          </Pressable>
        </View>
      )}
    </ScrollView>
      <StickyFooter>
        <PrimaryButton title={busy ? t('camera.processing') : returnTo === '/barcode-photos' ? t('camera.backBarcode') : t('camera.continueSummary')} icon={returnTo === '/barcode-photos' ? 'arrowLeft' : undefined}
          loading={busy} disabled={busy}
          onPress={() => (returnTo === '/barcode-photos' ? router.push('/barcode-photos') : router.push('/summary'))} />
      </StickyFooter>
    </Screen>
  );
}
