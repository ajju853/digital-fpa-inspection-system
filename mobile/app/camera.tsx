/** Screen 17 — Camera capture: compress → POST photos → multipart upload */
import React, { useRef, useState } from 'react';
import { FlatList, Platform, Pressable, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { CameraView, useCameraPermissions } from 'expo-camera';
import * as ImagePicker from 'expo-image-picker';
import * as ImageManipulator from 'expo-image-manipulator';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { api, uploadPhoto, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { newUuid } from '../src/lib/offlineSync';
import { deleteRawPhotoCache, persistCapturedPhoto } from '../src/lib/photoVault';
import { VaultImage } from '../src/components/VaultImage';
import { validPhotoType, validReturnTo, validUuidParam } from '../src/lib/deeplink';

export async function compress(uri: string): Promise<string> {
  try {
    const r = await ImageManipulator.manipulateAsync(uri, [{ resize: { width: 1600 } }], { compress: 0.72, format: ImageManipulator.SaveFormat.JPEG });
    return r.uri;
  } catch { return uri; }
}
export default function CameraCapture() {
  const params = useLocalSearchParams<{ photoType?: string; checkpointId?: string; returnTo?: string }>();
  // SEC-FPA-030: allowlist deep-link params before they shape the draft.
  const photoType = validPhotoType(params.photoType);
  const checkpointId = validUuidParam(params.checkpointId) ?? undefined;
  const returnTo = validReturnTo(params.returnTo);
  const { draft, setDraft, t } = useApp(); const router = useRouter();
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraView>(null); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="camera" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const attach = async (rawUri: string) => {
    setBusy(true);
    const compressed = await compress(rawUri);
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
      await deleteRawPhotoCache(rawUri);
      if (compressed !== rawUri) await deleteRawPhotoCache(compressed);
      setBusy(false);
      showAlert('Photo could not be secured on this device',
        `${safeErrorMessage(e)} Please retake the photo.`);
      return;
    }
    // SEC-FPA-015: persistCapturedPhoto deletes the compressed copy it
    // was given, but the ORIGINAL camera/picker cache file is a second
    // plaintext evidence copy — delete it as well.
    if (rawUri !== compressed) await deleteRawPhotoCache(rawUri);
    // checkpoint_id links evidence to its checkpoint so a photo_required
    // checkpoint's submit gate can be satisfied from mobile (QA-07).
    const entry = { uri, photo_type: photoType, checkpoint_id: checkpointId, clientPhotoId };
    let next = { ...draft, photoUris: [...draft.photoUris, entry], updatedAt: Date.now() };
    setDraft(next);
    if (draft.serverId) {
      try {
        const p = await api<any>(`/inspections/${draft.serverId}/photos`, { method: 'POST', body: { id: entry.clientPhotoId, photo_type: entry.photo_type, checkpoint_id: entry.checkpoint_id, content_type: 'image/jpeg' } });
        await uploadPhoto(p.id, uri);
        next = { ...next, photoUris: next.photoUris.map((x) => (x.uri === uri ? { ...x, serverPhotoId: p.id } : x)) };
        setDraft(next);
      } catch (e: any) {
        showAlert(isNetworkError(e) ? t('camera.savedLocally') : t('camera.uploadPending'), isNetworkError(e) ? t('camera.savedLocallyBody') : safeErrorMessage(e));
      }
    }
    setBusy(false);
  };
  const shoot = async () => { const pic = await cam.current?.takePictureAsync({ quality: 0.85 }); if (pic?.uri) attach(pic.uri); };
  const pick = async () => {
    const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
    if (!r.canceled && r.assets[0]) attach(r.assets[0].uri);
  };
  return (
    <Screen>
      {Platform.OS !== 'web' && perm?.granted ? (
        <View style={{ height: 360, margin: S.md, borderRadius: 24, overflow: 'hidden', backgroundColor: '#07182E', borderWidth: 1, borderColor: C.border }}>
          <CameraView ref={cam} style={{ flex: 1 }} facing="back" />
        </View>
      ) : (
        <Card style={{ margin: S.md, alignItems: 'center', paddingVertical: S.lg }}>
          <IconTile name="camera" size={68} iconSize={32} radius={22} />
          <Text style={{ color: C.text, fontWeight: '800', fontSize: 16, marginTop: S.md, textAlign: 'center', lineHeight: 21 }}>{Platform.OS === 'web' ? t('camera.usePickerWeb') : t('camera.permissionNeeded')}</Text>
          {Platform.OS !== 'web' && !perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title={t('camera.allow')} icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <View style={{ paddingHorizontal: S.md, gap: S.sm }}>
        {Platform.OS !== 'web' && perm?.granted ? <PrimaryButton title={busy ? t('camera.processing') : t('camera.capture')} icon="camera" onPress={shoot} loading={busy} /> : null}
        <GhostButton title={t('camera.pickGallery')} icon="image" onPress={pick} />
        <GhostButton title="Golden sample overlay" icon="layers" onPress={() => router.push('/golden-compare')} />
      </View>
      <Text style={{ color: C.text, fontSize: 16, fontWeight: '800', letterSpacing: -0.2, lineHeight: 21, paddingHorizontal: S.md, paddingTop: S.md }}>{t('camera.attached', { count: draft.photoUris.length })}</Text>
      <Text style={{ color: C.muted, fontSize: 13, lineHeight: 18, paddingHorizontal: S.md, marginTop: 4 }}>{t('camera.instruction')}</Text>
      <FlatList data={draft.photoUris} keyExtractor={(p, i) => `${p.uri}-${i}`} numColumns={3} style={{ flex: 1 }} contentContainerStyle={{ padding: S.md, paddingTop: S.sm }}
        ListEmptyComponent={<Text style={{ color: C.muted }}>{t('camera.none')}</Text>}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`Open attached photo, ${item.photo_type}, ${item.serverPhotoId ? 'uploaded' : 'local only'}`} style={{ flex: 1, maxWidth: '31.5%', margin: 4, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.uri, title: item.photo_type } })}>
            <VaultImage uri={item.uri} style={{ height: 96, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 4 }}>
              <Icon name={item.serverPhotoId ? 'checkCircle' : 'clock'} size={13} color={item.serverPhotoId ? C.okDark : C.amberDark} strokeWidth={2.2} />
              <Text style={{ color: item.serverPhotoId ? C.okDark : C.amberDark, fontSize: 11, fontWeight: '800', flexShrink: 1 }} numberOfLines={1}>{item.serverPhotoId ? t('camera.uploaded') : t('camera.localOnly')}</Text>
            </View>
          </Pressable>)} />
      <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.card }}>
        <PrimaryButton title={returnTo === '/barcode-photos' ? 'Back to barcode photos' : t('camera.continueSummary')} icon="arrowRight"
          onPress={() => (returnTo === '/barcode-photos' ? router.push('/barcode-photos') : router.push('/summary'))} />
      </View>
    </Screen>
  );
}
