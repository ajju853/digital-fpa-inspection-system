/** Screen 17 — Camera capture: compress → POST photos → multipart upload */
import React, { useRef, useState } from 'react';
import { Alert, FlatList, Image, Platform, Pressable, Text, View } from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';
import * as ImagePicker from 'expo-image-picker';
import * as ImageManipulator from 'expo-image-manipulator';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { api, uploadPhoto, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Card, EmptyState, GhostButton, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';

export async function compress(uri: string): Promise<string> {
  try {
    const r = await ImageManipulator.manipulateAsync(uri, [{ resize: { width: 1600 } }], { compress: 0.72, format: ImageManipulator.SaveFormat.JPEG });
    return r.uri;
  } catch { return uri; }
}
export default function CameraCapture() {
  const { photoType } = useLocalSearchParams<{ photoType?: string }>();
  const { draft, setDraft } = useApp(); const router = useRouter();
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraView>(null); const [busy, setBusy] = useState(false);
  if (!draft) return <Screen><EmptyState glyph="📷" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const attach = async (rawUri: string) => {
    setBusy(true);
    const uri = await compress(rawUri);
    const entry = { uri, photo_type: photoType || 'GENERAL' };
    let next = { ...draft, photoUris: [...draft.photoUris, entry], updatedAt: Date.now() };
    setDraft(next);
    if (draft.serverId) {
      try {
        const p = await api<any>(`/inspections/${draft.serverId}/photos`, { method: 'POST', body: { photo_type: entry.photo_type, content_type: 'image/jpeg' } });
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
        <View style={{ height: 360, margin: S.md, borderRadius: 24, overflow: 'hidden', backgroundColor: '#000' }}>
          <CameraView ref={cam} style={{ flex: 1 }} facing="back" />
        </View>
      ) : (
        <Card style={{ margin: S.md, alignItems: 'center', paddingVertical: S.lg }}>
          <Text style={{ fontSize: 44 }}>📷</Text>
          <Text style={{ color: C.text, fontWeight: '800', marginTop: 8 }}>{Platform.OS === 'web' ? 'Use photo picker on web' : 'Camera permission needed'}</Text>
          {Platform.OS !== 'web' && !perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title="Allow camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <View style={{ paddingHorizontal: S.md, gap: S.sm }}>
        {Platform.OS !== 'web' && perm?.granted ? <PrimaryButton title={busy ? 'Processing…' : '📸 Capture photo'} onPress={shoot} loading={busy} /> : null}
        <GhostButton title="🖼 Pick from gallery" onPress={pick} />
      </View>
      <Text style={{ color: C.text, fontWeight: '800', padding: S.md, paddingBottom: 4 }}>Attached ({draft.photoUris.length})</Text>
      <FlatList data={draft.photoUris} keyExtractor={(p, i) => `${p.uri}-${i}`} numColumns={3} contentContainerStyle={{ padding: S.md }}
        ListEmptyComponent={<Text style={{ color: C.muted }}>No photos yet. Capture at least one evidence photo.</Text>}
        renderItem={({ item }) => (
          <Pressable style={{ flex: 1, margin: 4 }} onPress={() => router.push({ pathname: '/image-preview', params: { uri: item.uri, title: item.photo_type } })}>
            <Image source={{ uri: item.uri }} style={{ height: 96, borderRadius: 14, backgroundColor: C.card2 }} />
            <Text style={{ color: item.serverPhotoId ? C.ok : C.amber, fontSize: 11, fontWeight: '800', marginTop: 3 }}>{item.serverPhotoId ? '✓ Uploaded' : '⏳ Local only'}</Text>
          </Pressable>)} />
      <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.ink2 }}>
        <PrimaryButton title="Continue to summary" onPress={() => router.push('/summary')} />
      </View>
    </Screen>
  );
}
