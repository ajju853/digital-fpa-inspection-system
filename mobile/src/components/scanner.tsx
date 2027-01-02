/** Camera scanner — Obsidian viewfinder, acid-lime corner brackets +
 * scan line; manual entry always available in the dark fallback card. */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { Platform, Pressable, Text, View } from 'react-native';
import { CameraView, useCameraPermissions } from './cameraView';
import { Card, Field, IconTile, PrimaryButton } from './ui';
import { Icon, type IconName } from './icons';
import { C, FONT, R, S } from '../theme';
import { shouldShowManualReason } from '../lib/barcodes';
import { useApp } from '../lib/store';

export type ScannerPickFallback = { label: string; icon?: IconName; onPress: () => void };

// Module-stable CameraView props: a fresh settings object / style /
// callback on every render forces a native view update on each
// keystroke, torch toggle and parent re-render.
const BARCODE_SETTINGS: { barcodeTypes: Array<'qr' | 'code128' | 'code39' | 'ean13' | 'ean8' | 'upc_a' | 'datamatrix' | 'pdf417'> } =
  { barcodeTypes: ['qr', 'code128', 'code39', 'ean13', 'ean8', 'upc_a', 'datamatrix', 'pdf417'] };
const CAMERA_FILL = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 } as const;

export const Scanner = React.memo(function Scanner({ title, hint, onCode, manualLabel, belowHeading, manualFooter, onPickFallback, active = true }: { title?: string; hint: string; onCode: (code: string, source: 'SCAN' | 'MANUAL') => void; manualLabel: string; belowHeading?: React.ReactNode; manualFooter?: React.ReactNode; onPickFallback?: ScannerPickFallback; active?: boolean }) {
  const { t } = useApp();
  const [perm, requestPerm] = useCameraPermissions();
  const [manual, setManual] = useState(''); const [showManual, setShowManual] = useState(Platform.OS === 'web'); // web: manual entry open by default
  const [torch, setTorch] = useState(false);
  const lock = useRef(false); const lockTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Latest-callback refs keep `handle` identity-stable even when a
  // caller passes an inline onCode, so CameraView never re-subscribes.
  const onCodeRef = useRef(onCode); onCodeRef.current = onCode;
  const activeRef = useRef(active); activeRef.current = active;
  const handle = useCallback((code: string, source: 'SCAN' | 'MANUAL') => {
    if (lock.current || !activeRef.current) return;
    lock.current = true; onCodeRef.current(code, source);
    lockTimer.current = setTimeout(() => { lock.current = false; }, 1200);
  }, []);
  const onBarcodeScanned = useCallback(({ data }: { data: string }) => handle(data, 'SCAN'), [handle]);
  useEffect(() => () => { if (lockTimer.current) clearTimeout(lockTimer.current); }, []);
  // Tab/stack screens stay mounted while blurred — without this the
  // native camera (and torch) keeps running on other tabs, draining
  // battery and holding the device camera. Unmount on blur, remount
  // on focus; torch resets so it never relights unexpectedly.
  const [focused, setFocused] = useState(true);
  useFocusEffect(useCallback(() => {
    setFocused(true);
    return () => { setFocused(false); setTorch(false); };
  }, []));
  const cameraLive = Platform.OS !== 'web' && !showManual && perm?.granted && focused && active; // never mount CameraView on web (mirrored/green preview)
  const fallbackBtn = (label: string, icon: IconName, onPress: () => void, a11y: string) => (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={a11y} hitSlop={{ top: 1, bottom: 1 }}
      style={({ pressed }) => ({
        flex: 1, minHeight: 48, borderRadius: 12, borderWidth: 1, borderColor: C.border,
        backgroundColor: pressed ? C.surfaceMuted : C.bg,
        flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7, paddingHorizontal: 8,
      })}>
      <Icon name={icon} size={18} color={C.neutralIcon} />
      <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13.5, flexShrink: 1 }} numberOfLines={1}>{label}</Text>
    </Pressable>
  );
  return (
    <View style={{ flex: 1, padding: S.md }}>
      {title ? <Text style={{ color: C.text, fontSize: 22, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4 }}>{title}</Text> : null}
      {hint ? <Text style={{ color: C.muted, marginTop: 4, marginBottom: S.md, lineHeight: 20 }}>{hint}</Text> : null}
      {shouldShowManualReason(showManual) && belowHeading ? <View style={{ marginBottom: S.sm }}>{belowHeading}</View> : null}
      {cameraLive ? (
        <View style={{ borderRadius: 24, overflow: 'hidden', height: 308, backgroundColor: C.obsidian, borderWidth: 1, borderColor: C.border, padding: 12 }}>
          <CameraView style={CAMERA_FILL} facing="back" enableTorch={torch} barcodeScannerSettings={BARCODE_SETTINGS}
            onBarcodeScanned={onBarcodeScanned} />
          {/* Soft dark outer mask — the centred reticle stays the clear window. */}
          <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(10,12,10,0.36)' }} />
          <View style={{ flex: 1, justifyContent: 'space-between' }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
              <View pointerEvents="none" style={{ flexDirection: 'row', alignItems: 'center', gap: 7, backgroundColor: 'rgba(18,20,18,0.72)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.16)', borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 6 }}>
                <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C.okDark }} />
                <Text style={{ color: C.white, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('scanner.cameraReady')}</Text>
              </View>
              <Pressable onPress={() => setTorch((v) => !v)} hitSlop={6} accessibilityRole="button"
                accessibilityLabel={torch ? t('scanner.torchOff') : t('scanner.torchOn')} accessibilityState={{ selected: torch }}
                style={({ pressed }) => ({
                  width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center',
                  backgroundColor: pressed ? 'rgba(18,20,18,0.9)' : 'rgba(18,20,18,0.72)',
                  borderWidth: 1, borderColor: torch ? C.primary : 'rgba(255,255,255,0.16)',
                })}>
                <Icon name="zap" size={18} color={torch ? C.primary : C.white} />
              </Pressable>
            </View>
            {/* Centred square reticle — sleek lime brackets + scan line. */}
            <View pointerEvents="none" style={{ alignSelf: 'center', width: 186, height: 186 }}>
              <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, borderRadius: 14, backgroundColor: 'rgba(255,255,255,0.03)' }} />
              {(['tl', 'tr', 'bl', 'br'] as const).map((p) => (
                <View key={p} style={{
                  position: 'absolute', width: 32, height: 32, borderColor: C.primary,
                  borderTopWidth: p[0] === 't' ? 3.5 : 0, borderBottomWidth: p[0] === 'b' ? 3.5 : 0,
                  borderLeftWidth: p[1] === 'l' ? 3.5 : 0, borderRightWidth: p[1] === 'r' ? 3.5 : 0,
                  top: p[0] === 't' ? 0 : undefined, bottom: p[0] === 'b' ? 0 : undefined,
                  left: p[1] === 'l' ? 0 : undefined, right: p[1] === 'r' ? 0 : undefined,
                  borderTopLeftRadius: p === 'tl' ? 14 : 0, borderTopRightRadius: p === 'tr' ? 14 : 0,
                  borderBottomLeftRadius: p === 'bl' ? 14 : 0, borderBottomRightRadius: p === 'br' ? 14 : 0,
                }} />
              ))}
              {/* Acid-lime scan line across the reticle centre. */}
              <View style={{ position: 'absolute', left: 16, right: 16, top: '50%', height: 2, borderRadius: 1, backgroundColor: C.primary }} />
            </View>
            {/* Caption in normal flow below the reticle — zero bracket overlap. */}
            <View pointerEvents="none" style={{ alignSelf: 'center', backgroundColor: 'rgba(18,20,18,0.78)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.16)', borderRadius: R.pill, paddingHorizontal: 14, paddingVertical: 6 }}>
              <Text style={{ color: C.white, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{t('scanner.alignCode')}</Text>
            </View>
          </View>
        </View>
      ) : Platform.OS !== 'web' && !showManual && perm?.granted ? (
        /* Blurred tab / paused (machine sheet open): CameraView is
           unmounted to release the native camera; keep the same
           308px frame so nothing shifts when it remounts. */
        <View accessible accessibilityLabel={t('scanner.cameraPaused')} style={{ borderRadius: 24, height: 308, backgroundColor: C.obsidian, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center' }}>
          <IconTile name="qr" size={56} iconSize={26} radius={16} bg={C.surfaceMuted} color={C.muted} />
        </View>
      ) : Platform.OS === 'web' ? (
        /* Clean dark frame on web — no live preview, no mirrored/green
           video; manual entry below is the web path. */
        <View accessible accessibilityLabel={t('scanner.webA11y')}
          style={{ borderRadius: R.hero, height: 220, backgroundColor: C.card, borderWidth: 1.5, borderStyle: 'dashed', borderColor: C.border, alignItems: 'center', justifyContent: 'center', padding: S.lg }}>
          <IconTile name="qr" size={64} iconSize={30} radius={16} bg={C.surfaceMuted} color={C.muted} />
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16, marginTop: S.md, textAlign: 'center' }}>{t('scanner.webTitle')}</Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4, lineHeight: 20 }}>{t('scanner.webHint')}</Text>
        </View>
      ) : (
        <Card style={{ alignItems: 'center', paddingVertical: S.lg }}>
          <IconTile name="camera" size={68} iconSize={32} radius={16} />
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 16, marginTop: S.md, textAlign: 'center' }}>{t('camera.permissionNeeded')}</Text>
          <Text style={{ color: C.muted, textAlign: 'center', marginTop: 4 }}>{perm && !perm.granted && !perm.canAskAgain ? t('scanner.blockedSettings') : t('scanner.typeManuallyHint')}</Text>
          {!perm?.granted ? <View style={{ marginTop: S.md, alignSelf: 'stretch' }}><PrimaryButton title={t('camera.allow')} icon="camera" onPress={requestPerm} /></View> : null}
        </Card>
      )}
      {onPickFallback && !showManual ? (
        /* One compact fallback card — Type code | Pick machine side by side,
           never two stacked sections clipping under the floating tab bar. */
        <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 18, padding: 12, gap: 9, marginTop: S.sm }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 12.5 }}>{t('scanner.cantScan')}</Text>
            <Text style={{ color: C.faint, fontSize: 11 }}>{t('scanner.worksOffline')}</Text>
          </View>
          <View style={{ flexDirection: 'row', gap: 8 }}>
            {fallbackBtn(t('scanner.typeCode'), 'keyboard', () => setShowManual(true), t('scanner.enterManually'))}
            {fallbackBtn(onPickFallback.label, onPickFallback.icon ?? 'machine', onPickFallback.onPress, onPickFallback.label)}
          </View>
          {manualFooter ? <View style={{ borderTopWidth: 1, borderColor: C.border, paddingTop: S.sm }}>{manualFooter}</View> : null}
        </View>
      ) : (
        /* Manual fallback — dark card, outline pill toggle, white input. */
        <View style={{ backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: R.card, padding: S.md, marginTop: S.sm }}>
          <Text style={{ color: C.muted, textAlign: 'center', marginBottom: S.sm, lineHeight: 19 }}>
            {showManual ? t('scanner.typeExactly') : t('scanner.cantScanManual')}
          </Text>
          {Platform.OS !== 'web' ? <Pressable onPress={() => setShowManual(!showManual)} accessibilityRole="button"
            accessibilityLabel={showManual ? t('scanner.useCameraInstead') : t('scanner.enterManually')}
            accessibilityState={{ expanded: showManual }}
            style={({ pressed }) => ({
              alignItems: 'center', justifyContent: 'center', minHeight: 52, borderRadius: R.pill,
              borderWidth: 1, borderColor: C.border, backgroundColor: pressed ? C.surfaceMuted : C.bg,
              flexDirection: 'row', gap: 8, paddingHorizontal: S.md,
            })}>
            <Icon name={showManual ? 'camera' : 'keyboard'} size={19} color={C.neutralIcon} />
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', flexShrink: 1 }} numberOfLines={1}>{showManual ? t('scanner.useCameraInstead') : t('scanner.enterManually')}</Text>
          </Pressable> : null}
          {showManual ? <View style={{ marginTop: S.md }}>
            {/* autoCapitalize none: barcode/gauge codes are case-sensitive
              data — forcing uppercase silently corrupts a typed code. */}
            <Field label={manualLabel} value={manual} onChangeText={setManual} autoCapitalize="none" autoCorrect={false} placeholder={t('scanner.typePastePlaceholder')} />
            <PrimaryButton title={t('scanner.useThisCode')} icon="check" onPress={() => manual.trim() && handle(manual.trim(), 'MANUAL')} disabled={!manual.trim()} />
          </View> : null}
          {onPickFallback && showManual ? (
            <Pressable onPress={onPickFallback.onPress} accessibilityRole="button" accessibilityLabel={onPickFallback.label} hitSlop={6}
              style={({ pressed }) => ({ alignSelf: 'center', marginTop: S.sm, minHeight: 48, justifyContent: 'center', paddingHorizontal: 10, opacity: pressed ? 0.7 : 1 })}>
              <Text style={{ color: C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13 }}>{t('scanner.instead', { label: onPickFallback.label })}</Text>
            </Pressable>
          ) : null}
          {manualFooter ? <View style={{ marginTop: S.md, borderTopWidth: 1, borderColor: C.border, paddingTop: S.md }}>{manualFooter}</View> : null}
        </View>
      )}
    </View>
  );
});
