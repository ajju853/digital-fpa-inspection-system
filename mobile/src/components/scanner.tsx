/** Camera scanner with green-corner frame; manual entry always available. */
import React, { useRef, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';
import { Card, Field, GhostButton, PrimaryButton } from './ui';
import { C, S } from '../theme';

export function Scanner({ title, hint, onCode, manualLabel }: { title: string; hint: string; onCode: (code: string, source: 'CAMERA' | 'MANUAL') => void; manualLabel: string }) {
  const [perm, requestPerm] = useCameraPermissions();
  const [manual, setManual] = useState(''); const [showManual, setShowManual] = useState(Platform.OS === 'web');
  const lock = useRef(false);
  const handle = (code: string, source: 'CAMERA' | 'MANUAL') => { if (lock.current) return; lock.current = true; onCode(code, source); setTimeout(() => { lock.current = false; }, 1200); };
  return (
    <View style={{ flex: 1, padding: S.md }}>
      <Text style={{ color: C.text, fontSize: 22, fontWeight: '900' }}>{title}</Text>
      <Text style={{ color: C.muted, marginVertical: 6 }}>{hint}</Text>
      {!showManual && perm?.granted ? (
        <View style={{ borderRadius: 24, overflow: 'hidden', height: 340, backgroundColor: '#000' }}>
          <CameraView style={{ flex: 1 }} facing="back" barcodeScannerSettings={{ barcodeTypes: ['qr', 'code128', 'code39', 'ean13', 'ean8', 'upc_a', 'datamatrix', 'pdf417'] }}
            onBarcodeScanned={({ data }) => handle(data, 'CAMERA')} />
          {(['tl', 'tr', 'bl', 'br'] as const).map((p) => (
            <View key={p} pointerEvents="none" style={{ position: 'absolute', width: 44, height: 44, borderColor: '#22C55E', borderTopWidth: p[0] === 't' ? 5 : 0, borderBottomWidth: p[0] === 'b' ? 5 : 0, borderLeftWidth: p[1] === 'l' ? 5 : 0, borderRightWidth: p[1] === 'r' ? 5 : 0, top: p[0] === 't' ? 36 : undefined, bottom: p[0] === 'b' ? 36 : undefined, left: p[1] === 'l' ? 36 : undefined, right: p[1] === 'r' ? 36 : undefined, borderTopLeftRadius: p === 'tl' ? 16 : 0, borderTopRightRadius: p === 'tr' ? 16 : 0, borderBottomLeftRadius: p === 'bl' ? 16 : 0, borderBottomRightRadius: p === 'br' ? 16 : 0 }} />
          ))}
        </View>
      ) : (
        <Card style={{ alignItems: 'center', paddingVertical: S.lg }}>
          <Text style={{ fontSize: 44 }}>📷</Text>
          <Text style={{ color: C.text, fontWeight: '800', marginTop: 8, textAlign: 'center' }}>{Platform.OS === 'web' ? 'Camera scanning works in the mobile app' : 'Camera permission needed'}</Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4 }}>You can always type the code manually below.</Text>
          {Platform.OS !== 'web' && !perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title="Allow camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      <Pressable onPress={() => setShowManual(!showManual)} style={{ alignItems: 'center', marginVertical: S.md }}>
        <Text style={{ color: C.cyan, fontWeight: '800' }}>{showManual && Platform.OS !== 'web' ? 'Use camera instead' : '⌨ Enter code manually'}</Text>
      </Pressable>
      {showManual ? <>
        <Field label={manualLabel} value={manual} onChangeText={setManual} autoCapitalize="characters" autoCorrect={false} placeholder="Type / paste code" />
        <PrimaryButton title="Use this code" onPress={() => manual.trim() && handle(manual.trim(), 'MANUAL')} disabled={!manual.trim()} />
      </> : null}
    </View>
  );
}
