/** Screen 17 — Camera capture: compress → POST photos → multipart upload */
import React, { useRef, useState } from 'react';
import { Alert, FlatList, Image, Platform, Pressable, Text, View } from 'react-native';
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

export async function compress(uri: string): Promise<string> {
  try {
    const r = await ImageManipulator.manipulateAsync(uri, [{ resize: { width: 1600 } }], { compress: 0.72, format: ImageManipulator.SaveFormat.JPEG });
    return r.uri;
  } catch { return uri; }
}
export default function CameraCapture() {
  const { photoType, checkpointId } = useLocalSearchParams<{ photoType?: string; checkpointId?: string }>();
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraView>(null); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState icon="camera" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const attach = async (rawUri: string) => {
    setBusy(true);
    const uri = await compress(rawUri);
    // checkpoint_id links evidence to its checkpoint so a photo_required
    // checkpoint's submit gate can be satisfied from mobile (QA-07).
    const entry = { uri, photo_type: photoType || 'GENERAL', checkpoint_id: checkpointId || undefined };
    let next = { ...draft, photoUris: [...draft.photoUris, entry], updatedAt: Date.now() };
    setDraft(next);
    if (draft.serverId) {
      try {
        const p = await api<any>(`/inspections/${draft.serverId}/photos`, { method: 'POST', body: { photo_type: entry.photo_type, checkpoint_id: entry.checkpoint_id, content_type: 'image/jpeg' } });
        await uploadPhoto(p.id, uri);
        next = { ...next, photoUris: next.photoUris.map((x) => (x.uri === uri ? { ...x, serverPhotoId: p.id } : x)) };
        setDraft(next);
      } catch (e: any) {
        Alert.alert(isNetworkError(e) ? 'Saved locally' : 'Upload pending', isNetworkError(e) ? 'Photo kept in draft; upload when back online.' : safeErrorMessage(e));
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
          <Text style={{ color: C.text, fontWeight: '800', fontSize: 16, marginTop: S.md }}>{Platform.OS === 'web' ? 'Use photo picker on web' : 'Camera permission needed'}</Text>
          {Platform.OS !== 'web' && !perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title="Allow camera" icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <View style={{ paddingHorizontal: S.md, gap: S.sm }}>
        {Platform.OS !== 'web' && perm?.granted ? <PrimaryButton title={busy ? 'Processing…' : 'Capture photo'} icon="camera" onPress={shoot} loading={busy} /> : null}
        <GhostButton title="Pick from gallery" icon="image" onPress={pick} />
      </View>
      <Text style={{ color: C.text, fontSize: 16, fontWeight: '800', letterSpacing: -0.2, padding: S.md, paddingBottom: 4 }}>Attached ({draft.photoUris.length})</Text>
      <FlatList data={draft.photoUris} keyExtractor={(p, i) => `${p.uri}-${i}`} numColumns={3} contentContainerStyle={{ padding: S.md }}
        ListEmptyComponent={<Text style={{ color: C.muted }}>No photos yet. Capture at least one evidence photo.</Text>}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="button" accessibilityLabel={`Open attached photo, ${item.photo_type}, ${item.serverPhotoId ? 'uploaded' : 'local only'}`} style={{ flex: 1, margin: 4, minHeight: 48 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.uri, title: item.photo_type } })}>
            <Image source={{ uri: item.uri }} style={{ height: 96, borderRadius: 14, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 4 }}>
              <Icon name={item.serverPhotoId ? 'checkCircle' : 'clock'} size={13} color={item.serverPhotoId ? C.okDark : C.amberDark} strokeWidth={2.2} />
              <Text style={{ color: item.serverPhotoId ? C.okDark : C.amberDark, fontSize: 11, fontWeight: '800' }}>{item.serverPhotoId ? 'Uploaded' : 'Local only'}</Text>
            </View>
          </Pressable>)} />
      <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.card }}>
        <PrimaryButton title="Continue to summary" icon="arrowRight" onPress={() => router.push('/summary')} />
      </View>
    </Screen>
  );
}
