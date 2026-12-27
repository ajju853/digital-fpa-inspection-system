/** Camera scanner — Obsidian viewfinder, acid-lime corner brackets +
 * scan line; manual entry always available in the dark fallback card. */
import React, { useRef, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { CameraView, useCameraPermissions } from './cameraView';
import { Card, Field, IconTile, PrimaryButton } from './ui';
import { Icon } from './icons';
import { C, R, S } from '../theme';
import { shouldShowManualReason } from '../lib/barcodes';

export function Scanner({ title, hint, onCode, manualLabel, belowHeading, manualFooter }: { title?: string; hint: string; onCode: (code: string, source: 'SCAN' | 'MANUAL') => void; manualLabel: string; belowHeading?: React.ReactNode; manualFooter?: React.ReactNode }) {
  const [perm, requestPerm] = useCameraPermissions();
  const [manual, setManual] = useState(''); const [showManual, setShowManual] = useState(Platform.OS === 'web'); // web: manual entry open by default
  const lock = useRef(false);
  const handle = (code: string, source: 'SCAN' | 'MANUAL') => { if (lock.current) return; lock.current = true; onCode(code, source); setTimeout(() => { lock.current = false; }, 1200); };
  const cameraLive = Platform.OS !== 'web' && !showManual && perm?.granted; // never mount CameraView on web (mirrored/green preview)
  return (
    <View style={{ flex: 1, padding: S.md }}>
      {title ? <Text style={{ color: C.text, fontSize: 22, fontFamily: 'Inter_700Bold', fontWeight: '700', letterSpacing: -0.4 }}>{title}</Text> : null}
      <Text style={{ color: C.muted, marginTop: 4, marginBottom: S.md, lineHeight: 20 }}>{hint}</Text>
      {shouldShowManualReason(showManual) && belowHeading ? <View style={{ marginBottom: S.sm }}>{belowHeading}</View> : null}
      {cameraLive ? (
        <View style={{ borderRadius: R.hero, overflow: 'hidden', height: 340, backgroundColor: C.obsidian, borderWidth: 1, borderColor: C.border }}>
          <CameraView style={{ flex: 1 }} facing="back" barcodeScannerSettings={{ barcodeTypes: ['qr', 'code128', 'code39', 'ean13', 'ean8', 'upc_a', 'datamatrix', 'pdf417'] }}
            onBarcodeScanned={({ data }) => handle(data, 'SCAN')} />
          <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(18,20,18,0.18)' }} />
          {(['tl', 'tr', 'bl', 'br'] as const).map((p) => (
            <View key={p} pointerEvents="none" style={{
              position: 'absolute', width: 46, height: 46, borderColor: C.primary,
              borderTopWidth: p[0] === 't' ? 5 : 0, borderBottomWidth: p[0] === 'b' ? 5 : 0,
              borderLeftWidth: p[1] === 'l' ? 5 : 0, borderRightWidth: p[1] === 'r' ? 5 : 0,
              top: p[0] === 't' ? 36 : undefined, bottom: p[0] === 'b' ? 36 : undefined,
              left: p[1] === 'l' ? 36 : undefined, right: p[1] === 'r' ? 36 : undefined,
              borderTopLeftRadius: p === 'tl' ? 16 : 0, borderTopRightRadius: p === 'tr' ? 16 : 0,
              borderBottomLeftRadius: p === 'bl' ? 16 : 0, borderBottomRightRadius: p === 'br' ? 16 : 0,
            }} />
          ))}
          {/* Acid-lime scan line across the frame centre. */}
          <View pointerEvents="none" style={{ position: 'absolute', left: 44, right: 44, top: '50%', height: 2, borderRadius: 1, backgroundColor: C.primary }} />
          <View pointerEvents="none" style={{ position: 'absolute', bottom: 14, alignSelf: 'center', backgroundColor: 'rgba(18,20,18,0.78)', borderWidth: 1, borderColor: C.border, borderRadius: R.pill, paddingHorizontal: 14, paddingVertical: 6 }}>
            <Text style={{ color: C.white, fontSize: 12, fontFamily: 'Inter_700Bold', fontWeight: '700' }}>Align the code inside the frame</Text>
          </View>
        </View>
      ) : Platform.OS === 'web' ? (
        /* Clean dark frame on web — no live preview, no mirrored/green
           video; manual entry below is the web path. */
        <View accessible accessibilityLabel="Camera scanning works in the mobile app. Enter the code manually below."
          style={{ borderRadius: R.hero, height: 220, backgroundColor: C.obsidian, borderWidth: 1.5, borderStyle: 'dashed', borderColor: C.border, alignItems: 'center', justifyContent: 'center', padding: S.lg }}>
          <IconTile name="qr" size={64} iconSize={30} radius={16} bg={C.card} color={C.muted} />
          <Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 16, marginTop: S.md, textAlign: 'center' }}>Camera scanning works in the mobile app</Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4, lineHeight: 20 }}>On web, type or paste the code manually below.</Text>
        </View>
      ) : (
        <Card style={{ alignItems: 'center', paddingVertical: S.lg }}>
          <IconTile name="camera" size={68} iconSize={32} radius={16} />
          <Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', fontSize: 16, marginTop: S.md, textAlign: 'center' }}>Camera permission needed</Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4 }}>{perm && !perm.granted && !perm.canAskAgain ? 'Camera is blocked in device Settings — enable it there, or type the code manually below.' : 'You can always type the code manually below.'}</Text>
          {!perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title="Allow camera" icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      {/* Manual fallback — dark card, outline pill toggle, white input. */}
      <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: S.md, marginTop: S.sm }}>
        <Text style={{ color: C.muted, textAlign: 'center', marginBottom: S.sm, lineHeight: 19 }}>
          {showManual ? 'Type the code exactly as printed on the label.' : "Can't scan? Enter the code manually."}
        </Text>
        {Platform.OS !== 'web' ? <Pressable onPress={() => setShowManual(!showManual)} accessibilityRole="button"
          accessibilityLabel={showManual ? 'Use camera instead' : 'Enter code manually'}
          accessibilityState={{ expanded: showManual }}
          style={({ pressed }) => ({
            alignItems: 'center', justifyContent: 'center', minHeight: 52, borderRadius: R.pill,
            borderWidth: 1, borderColor: C.border, backgroundColor: pressed ? C.surfaceMuted : C.obsidian,
            flexDirection: 'row', gap: 8, paddingHorizontal: S.md,
          })}>
          <Icon name={showManual ? 'camera' : 'keyboard'} size={19} color={C.neutralIcon} />
          <Text style={{ color: C.text, fontFamily: 'Inter_800ExtraBold', fontWeight: '800', flexShrink: 1 }} numberOfLines={1}>{showManual ? 'Use camera instead' : 'Enter code manually'}</Text>
        </Pressable> : null}
        {showManual ? <View style={{ marginTop: S.md }}>
          <Field label={manualLabel} value={manual} onChangeText={setManual} autoCapitalize="characters" autoCorrect={false} placeholder="Type / paste code" />
          <PrimaryButton title="Use this code" icon="check" onPress={() => manual.trim() && handle(manual.trim(), 'MANUAL')} disabled={!manual.trim()} />
        </View> : null}
        {manualFooter ? <View style={{ marginTop: S.md, borderTopWidth: 1, borderColor: C.border, paddingTop: S.md }}>{manualFooter}</View> : null}
      </View>
    </View>
  );
}
