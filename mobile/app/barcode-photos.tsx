/** Barcode label photos — all 3 (INTERNAL/EXTERNAL/BIN_CARD) required before
 * checklist/submit; backend submit gate needs them uploaded (READY). */
import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useApp } from '../src/lib/store';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { Card, EmptyState, GhostButton, IconTile, PrimaryButton, Screen } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { VaultImage } from '../src/components/VaultImage';

export default function BarcodePhotos() {
  const { draft } = useApp(); const router = useRouter();
  if (!draft) return <Screen><EmptyState icon="clipboard" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const steps = barcodePhotoStatus(draft.photoUris);
  const present = steps.filter((s) => s.present).length;
  const missing = steps.filter((s) => !s.present);
  const pendingUpload = steps.filter((s) => s.present && !s.uploaded);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 40 }}>
      {/* No in-page heading: the nav header already says "Barcode photos". */}
      <Text style={{ color: C.muted, marginTop: 2, marginBottom: 6, lineHeight: 20 }}>
        Photograph each barcode label — internal, external and bin card. All 3 are required before submit ({present}/3 captured).
      </Text>
      {steps.map((s) => (
        <Card key={s.photoType} style={{ marginBottom: S.sm, borderColor: s.uploaded ? '#A6F4C5' : s.present ? '#FEDF89' : '#FECDCA' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.md }}>
            {s.uri
              ? <VaultImage uri={s.uri} style={{ width: 56, height: 56, borderRadius: 12, backgroundColor: C.card2, borderWidth: 1, borderColor: C.border }} />
              : <IconTile name="barcode" size={56} iconSize={27} bg={C.ngBg} color={C.ng} />}
            <View style={{ flex: 1 }}>
              <Text style={{ color: C.text, fontWeight: '800', fontSize: 15 }}>{s.title} photo</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 3 }}>
                <Icon name={s.uploaded ? 'checkCircle' : s.present ? 'clock' : 'alert'} size={15}
                  color={s.uploaded ? C.okDark : s.present ? C.amberDark : C.ngDark} />
                <Text style={{ color: s.uploaded ? C.okDark : s.present ? C.amberDark : C.ngDark, fontWeight: '800', fontSize: 13 }}>
                  {s.uploaded ? 'Done — uploaded' : s.present ? 'Captured — upload pending (needs connection)' : 'Missing — photo required'}
                </Text>
              </View>
            </View>
          </View>
          <View style={{ marginTop: S.sm }}>
            <GhostButton title={s.present ? `Retake ${s.title.toLowerCase()} photo` : `Capture ${s.title.toLowerCase()} photo`} icon="camera"
              onPress={() => router.push({ pathname: '/camera', params: { photoType: s.photoType, returnTo: '/barcode-photos' } })} />
          </View>
        </Card>
      ))}
      {pendingUpload.length ? (
        <Text style={{ color: C.amberDark, fontWeight: '700', lineHeight: 19, marginBottom: S.sm }}>
          {pendingUpload.map((s) => s.title).join(', ')} photo(s) are on this device only — submit needs them uploaded, so reconnect before submitting.
        </Text>
      ) : null}
      <PrimaryButton title="Continue to checklist" icon="arrowRight" disabled={missing.length > 0}
        onPress={() => router.push('/checklist')} />
      {missing.length ? (
        <Text style={{ color: C.ngDark, fontWeight: '700', textAlign: 'center', marginTop: 8 }}>
          Capture {missing.map((s) => s.title.toLowerCase()).join(', ')} photo{missing.length > 1 ? 's' : ''} to continue.
        </Text>
      ) : null}
    </ScrollView></Screen>
  );
}
