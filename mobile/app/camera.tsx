/** Screen 17 — Camera capture: compress → POST photos → multipart upload */
import React, { useCallback, useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { CameraView, CameraViewType, useCameraPermissions } from '../src/components/cameraView';
import * as ImagePicker from 'expo-image-picker';
import * as ImageManipulator from 'expo-image-manipulator';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { api, uploadPhoto, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen, StickyFooter } from '../src/components/ui';
import { useLayout } from '../src/lib/layout';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { newUuid } from '../src/lib/offlineSync';
import { deleteRawPhotoCache, persistCapturedPhoto } from '../src/lib/photoVault';
import { VaultImage } from '../src/components/VaultImage';
import { validPhotoType, validReturnTo, validUuidParam } from '../src/lib/deeplink';

const FLEX1 = { flex: 1 } as const;

export async function compress(uri: string, sourceWidth?: number): Promise<string> {
  try {
    // Evidence rule is a 1600px-max JPEG. Resizing an already-smaller
    // image UP to 1600 only inflates the vault file and upload, so
    // skip the resize pass then; format/quality normalisation stays.
    const actions = sourceWidth && sourceWidth <= 1600 ? [] : [{ resize: { width: 1600 } }];
    const r = await ImageManipulator.manipulateAsync(uri, actions, { compress: 0.72, format: ImageManipulator.SaveFormat.JPEG });
    return r.uri;
  } catch { return uri; }
}

// Memoised so busy toggles / draft edits don't re-render (and
// re-decrypt) every attached-photo thumbnail.
const PhotoTile = React.memo(function PhotoTile({ item, uploadedLabel, localLabel, onOpen }: {
  item: { uri: string; photo_type: string; serverPhotoId?: string };
  uploadedLabel: string; localLabel: string; onOpen: (uri: string, title: string) => void;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Open attached photo, ${item.photo_type}, ${item.serverPhotoId ? 'uploaded' : 'local only'}`} style={{ width: '31%', minHeight: 48 }} onPress={() => onOpen(item.uri, item.photo_type)}>
      <VaultImage uri={item.uri} style={{ height: 96, borderRadius: 18, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 4 }}>
        <Icon name={item.serverPhotoId ? 'checkCircle' : 'clock'} size={13} color={item.serverPhotoId ? C.okDark : C.amberDark} />
        <Text style={{ color: item.serverPhotoId ? C.okDark : C.amberDark, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', flexShrink: 1 }} numberOfLines={1}>{item.serverPhotoId ? uploadedLabel : localLabel}</Text>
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
        uri = await persistCapturedPhoto(compressed, clientPhotoId);
      } catch (e: any) {
        // Photo not saved: remove the plaintext raw/compressed cache
        // copies too (SEC-FPA-015) — retake starts clean.
        await deleteRawPhotoCache(rawUri).catch(() => {});
        if (compressed !== rawUri) await deleteRawPhotoCache(compressed).catch(() => {});
        showAlert('Photo could not be secured on this device',
          `${safeErrorMessage(e)} Please retake the photo.`);
        return;
      }
      // SEC-FPA-015: persistCapturedPhoto deletes the compressed copy it
      // was given, but the ORIGINAL camera/picker cache file is a second
      // plaintext evidence copy — delete it as well.
      if (rawUri !== compressed) await deleteRawPhotoCache(rawUri).catch(() => {});
      // checkpoint_id links evidence to its checkpoint so a photo_required
      // checkpoint's submit gate can be satisfied from mobile (QA-07).
      const entry = { uri, photo_type: photoType, checkpoint_id: checkpointId, clientPhotoId };
      const baseDraft = draftRef.current ?? draft;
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
      else { busyRef.current = false; setBusy(false); showAlert(t('camera.capture'), 'Camera is not ready yet — wait a moment and try again.'); }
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
            <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>ENCRYPTED VAULT</Text>
          </View>
          <View pointerEvents="none" style={{ position: 'absolute', bottom: 14, alignSelf: 'center', backgroundColor: 'rgba(18,20,18,0.78)', borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 5 }}>
            <Text style={{ color: C.white, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>Live preview · 1600px JPEG</Text>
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
        <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: S.md, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7 }}>
          {/* flexShrink 0: without it the row squeezes/clips the icon
              at 390/430px while the long vault text wraps. */}
          <View style={{ width: 16, height: 16, flexShrink: 0 }}><Icon name="lock" size={16} color={C.neutralIcon} /></View>
          <Text style={{ color: C.muted, fontSize: 12.5, fontFamily: FONT.semibold, fontWeight: '600', textAlign: 'center', flex: 1, minWidth: 0, lineHeight: 17 }}>
            Saved AES-256 encrypted in the on-device vault; uploads when online.
          </Text>
        </View>
        <GhostButton title={busy ? t('camera.processing') : t('camera.pickGallery')} icon="image" onPress={() => { if (!busy) pick(); }} />
        <GhostButton title="Golden sample overlay" icon="goldenSample" onPress={() => { if (!busy) router.push('/golden-compare'); }} />
      </View>
      <Text style={{ color: C.text, fontSize: 16, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.2, lineHeight: 21, paddingHorizontal: S.md, paddingTop: S.md }}>{t('camera.attached', { count: draft.photoUris.length })}</Text>
      <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, paddingHorizontal: S.md, marginTop: 4 }}>{t('camera.instruction')}</Text>
      {draft.photoUris.length === 0 ? (
        <Text style={{ color: C.muted, paddingHorizontal: S.md, paddingTop: S.sm }}>{t('camera.none')}</Text>
      ) : (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, padding: S.md, paddingTop: S.sm }}>
          {draft.photoUris.map((item, i) => (
            <PhotoTile key={`${item.uri}-${i}`} item={item} uploadedLabel={t('camera.uploaded')} localLabel={t('camera.localOnly')} onOpen={openPhoto} />
          ))}
        </View>
      )}
    </ScrollView>
      <StickyFooter>
        <PrimaryButton title={busy ? t('camera.processing') : returnTo === '/barcode-photos' ? 'Back to barcode photos' : t('camera.continueSummary')} icon="arrowRight"
          loading={busy} disabled={busy}
          onPress={() => (returnTo === '/barcode-photos' ? router.push('/barcode-photos') : router.push('/summary'))} />
      </StickyFooter>
    </Screen>
  );
}
