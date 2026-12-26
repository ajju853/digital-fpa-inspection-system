/** Camera scanner with corner frame; manual entry always available. */
import React, { useRef, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';
import { Card, Field, IconTile, PrimaryButton } from './ui';
import { Icon } from './icons';
import { C, S } from '../theme';
import { shouldShowManualReason } from '../lib/barcodes';

export function Scanner({ title, hint, onCode, manualLabel, belowHeading }: { title?: string; hint: string; onCode: (code: string, source: 'SCAN' | 'MANUAL') => void; manualLabel: string; belowHeading?: React.ReactNode }) {
  const [perm, requestPerm] = useCameraPermissions();
  const [manual, setManual] = useState(''); const [showManual, setShowManual] = useState(Platform.OS === 'web');
  const lock = useRef(false);
  const handle = (code: string, source: 'SCAN' | 'MANUAL') => { if (lock.current) return; lock.current = true; onCode(code, source); setTimeout(() => { lock.current = false; }, 1200); };
  const cameraLive = !showManual && perm?.granted;
  return (
    <View style={{ flex: 1, padding: S.md }}>
      {title ? <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4 }}>{title}</Text> : null}
      <Text style={{ color: C.muted, marginTop: 4, marginBottom: S.md, lineHeight: 20 }}>{hint}</Text>
      {shouldShowManualReason(showManual) && belowHeading ? <View style={{ marginBottom: S.sm }}>{belowHeading}</View> : null}
      {cameraLive ? (
        <View style={{ borderRadius: 24, overflow: 'hidden', height: 340, backgroundColor: '#07182E', borderWidth: 1, borderColor: C.border }}>
          <CameraView style={{ flex: 1 }} facing="back" barcodeScannerSettings={{ barcodeTypes: ['qr', 'code128', 'code39', 'ean13', 'ean8', 'upc_a', 'datamatrix', 'pdf417'] }}
            onBarcodeScanned={({ data }) => handle(data, 'SCAN')} />
          <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(7,24,46,0.18)' }} />
          {(['tl', 'tr', 'bl', 'br'] as const).map((p) => (
            <View key={p} pointerEvents="none" style={{
              position: 'absolute', width: 46, height: 46, borderColor: '#2DD4BF',
              borderTopWidth: p[0] === 't' ? 5 : 0, borderBottomWidth: p[0] === 'b' ? 5 : 0,
              borderLeftWidth: p[1] === 'l' ? 5 : 0, borderRightWidth: p[1] === 'r' ? 5 : 0,
              top: p[0] === 't' ? 36 : undefined, bottom: p[0] === 'b' ? 36 : undefined,
              left: p[1] === 'l' ? 36 : undefined, right: p[1] === 'r' ? 36 : undefined,
              borderTopLeftRadius: p === 'tl' ? 16 : 0, borderTopRightRadius: p === 'tr' ? 16 : 0,
              borderBottomLeftRadius: p === 'bl' ? 16 : 0, borderBottomRightRadius: p === 'br' ? 16 : 0,
            }} />
          ))}
          <View pointerEvents="none" style={{ position: 'absolute', bottom: 14, alignSelf: 'center', backgroundColor: 'rgba(7,24,46,0.72)', borderRadius: 999, paddingHorizontal: 14, paddingVertical: 6 }}>
            <Text style={{ color: '#fff', fontSize: 12, fontWeight: '700' }}>Align the code inside the frame</Text>
          </View>
        </View>
      ) : (
        <Card style={{ alignItems: 'center', paddingVertical: S.lg }}>
          <IconTile name="camera" size={68} iconSize={32} radius={22} />
          <Text style={{ color: C.text, fontWeight: '800', fontSize: 16, marginTop: S.md, textAlign: 'center' }}>
            {Platform.OS === 'web' ? 'Camera scanning works in the mobile app' : 'Camera permission needed'}
          </Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4 }}>{Platform.OS !== 'web' && perm && !perm.granted && !perm.canAskAgain ? 'Camera is blocked in device Settings — enable it there, or type the code manually below.' : 'You can always type the code manually below.'}</Text>
          {Platform.OS !== 'web' && !perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title="Allow camera" icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <Pressable onPress={() => setShowManual(!showManual)} accessibilityRole="button"
        accessibilityLabel={showManual && Platform.OS !== 'web' ? 'Use camera instead' : 'Enter code manually'}
        style={{ alignItems: 'center', justifyContent: 'center', minHeight: 52, marginVertical: S.sm, flexDirection: 'row', gap: 8 }}>
        <Icon name={showManual && Platform.OS !== 'web' ? 'camera' : 'keyboard'} size={19} color={C.primary} />
        <Text style={{ color: C.primary, fontWeight: '800' }}>{showManual && Platform.OS !== 'web' ? 'Use camera instead' : 'Enter code manually'}</Text>
      </Pressable>
      {showManual ? <>
        <Field label={manualLabel} value={manual} onChangeText={setManual} autoCapitalize="characters" autoCorrect={false} placeholder="Type / paste code" />
        <PrimaryButton title="Use this code" icon="check" onPress={() => manual.trim() && handle(manual.trim(), 'MANUAL')} disabled={!manual.trim()} />
      </> : null}
    </View>
  );
}
