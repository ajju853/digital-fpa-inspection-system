/**
 * Golden Sample comparison — approved master photo as a transparent overlay
 * over the live camera preview (native, expo-camera CameraView children).
 *
 * VISUAL AID ONLY: alignment is by eye. No automated defect detection, no
 * dimensional measurement and no pass/fail judgement is made here. The
 * captured photo saved as evidence is the original camera image; the
 * reference is never composited into it.
 *
 * Web fallback: live overlay is native-only in this app (same as the
 * existing camera screen) — on web the reference is shown for side-by-side
 * viewing and the capture comes from the photo picker.
 */
import React, { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { Image, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { goBackOrHome } from '../src/lib/navigation';
import { CameraView, CameraViewType, useCameraPermissions } from '../src/components/cameraView';
import * as ImagePicker from 'expo-image-picker';
import { useRouter } from 'expo-router';
import { api, getBase, isNetworkError } from '../src/lib/api';
import { tokens } from '../src/lib/storage';
import { useApp } from '../src/lib/store';
import {
  DEFAULT_OVERLAY, GoldenSample, acceptGoldenCapture, overlayReducer,
  overlayStyle,
} from '../src/lib/golden';
import { Card, EmptyState, ErrorBox, GhostButton, PrimaryButton, Screen, Skeleton } from '../src/components/ui';
import { ImagePlaceholder } from '../src/components/AuthImage';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatRevisionLabel } from '../src/lib/parts';
import { formatDateIST } from '../src/lib/dates';
import { deleteRawPhotoCache, persistCapturedPhoto } from '../src/lib/photoVault';
import { newUuid } from '../src/lib/offlineSync';

function Stepper({ label, value, onMinus, onPlus, minusLabel, plusLabel }: {
  label: string; value: string;
  onMinus: () => void; onPlus: () => void;
  minusLabel: string; plusLabel: string;
}) {
  const btn = {
    minWidth: 48, minHeight: 48, borderRadius: 24, alignItems: 'center' as const,
    justifyContent: 'center' as const, backgroundColor: C.card2,
    borderWidth: 1, borderColor: C.border,
  };
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
      <Text style={{ flex: 1, color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20, paddingRight: S.xs }} numberOfLines={2}>{label}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={minusLabel} style={btn} onPress={onMinus}>
        <Text style={{ fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', color: C.text }}>−</Text>
      </Pressable>
      <Text style={{ minWidth: 56, textAlign: 'center', color: C.text, fontFamily: FONT.heading, fontWeight: '700' }} numberOfLines={1}>{value}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={plusLabel} style={btn} onPress={onPlus}>
        <Text style={{ fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', color: C.text }}>+</Text>
      </Pressable>
    </View>
  );
}

export default function GoldenCompare() {
  const { draft, setDraft } = useApp();
  const router = useRouter();
  const [perm, requestPerm] = useCameraPermissions();
  const cam = useRef<CameraViewType>(null);
  const [samples, setSamples] = useState<GoldenSample[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [overlay, dispatch] = useReducer(overlayReducer, DEFAULT_OVERLAY);
  const [capturedUri, setCapturedUri] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refSource, setRefSource] = useState<{ uri: string; headers?: Record<string, string> } | null>(null);

  const sample = samples?.find((s) => s.id === selectedId) ?? samples?.[0] ?? null;
  const native = Platform.OS !== 'web';

  const load = useCallback(async () => {
    if (!draft?.part || !draft?.revision) return;
    setError(null);
    try {
      const r = await api<{ data: GoldenSample[] }>(
        `/parts/${draft.part.id}/golden-samples/effective?part_revision_id=${draft.revision.id}`);
      setSamples(r.data);
      setSelectedId(r.data[0]?.id ?? null);
    } catch (e: any) {
      setError(isNetworkError(e)
        ? 'Cannot reach the server to load the approved golden sample.'
        : safeErrorMessage(e));
    }
  }, [draft?.part?.id, draft?.revision?.id]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    let live = true;
    (async () => {
      if (!sample) { setRefSource(null); return; }
      const [base, token] = await Promise.all([getBase(), tokens.getAccess()]);
      if (!live) return;
      setRefSource({
        uri: `${base}${sample.content_url.replace('/api/v1', '')}`,
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      });
    })();
    return () => { live = false; };
  }, [sample?.id]);

  // SEC-FPA-015: the captured-but-not-yet-accepted photo is a plaintext
  // cache file. Replacing it or leaving the screen must delete it;
  // accepting vaults it (persistCapturedPhoto deletes the source).
  // Hooks live ABOVE the conditional returns below — draft/part can
  // appear or clear while this screen is mounted (submit, discard,
  // user switch), and a hook after an early return changes hook order
  // between renders and crashes the screen.
  const capturedRef = useRef<string | null>(null);
  const replaceCaptured = (uri: string | null) => {
    const prev = capturedRef.current;
    capturedRef.current = uri;
    setCapturedUri(uri);
    if (prev && prev !== uri) void deleteRawPhotoCache(prev);
  };
  useEffect(() => () => {
    if (capturedRef.current) void deleteRawPhotoCache(capturedRef.current);
  }, []);

  if (!draft) {
    return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="inspections" title="No active inspection"
      actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  }
  if (!draft.part || !draft.revision) {
    return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="part" title="Select part and revision first"
      hint="The golden sample is matched to the part number and revision of this inspection."
      actionTitle="Back" onAction={() => goBackOrHome(router)} /></Screen>;
  }

  const uploadEvidence = async (args: { uri: string; goldenSampleId: string; overlay: any }) => {
    if (!draft.serverId) throw new Error('Inspection is not created on the server yet. Go online and retry.');
    const base = await getBase();
    const token = await tokens.getAccess();
    const form = new FormData();
    form.append('file', { uri: args.uri, name: 'golden-comparison.jpg', type: 'image/jpeg' } as any);
    form.append('golden_sample_id', args.goldenSampleId);
    form.append('overlay_settings', JSON.stringify(args.overlay));
    const res = await fetch(`${base}/inspections/${draft.serverId}/golden-comparison-evidence`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: form,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data?.error?.message || 'Evidence upload failed. Please retry.');
    return data;
  };

  const shoot = async () => {
    const pic = await cam.current?.takePictureAsync({ quality: 0.85 });
    if (pic?.uri) replaceCaptured(pic.uri);
  };
  const pick = async () => {
    const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
    if (!r.canceled && r.assets[0]) replaceCaptured(r.assets[0].uri);
  };
  const accept = async () => {
    if (!capturedUri || !sample) return;
    setBusy(true);
    try {
      const result = await acceptGoldenCapture(capturedUri, sample, overlay, uploadEvidence);
      if (result.status === 'captured') {
        // Store the local copy in the encrypted vault (FPA-QA-018),
        // not as a purgeable plaintext cache URI.
        const clientPhotoId = newUuid();
        const vaultUri = await persistCapturedPhoto(capturedUri, clientPhotoId);
        setDraft({
          ...draft,
          photoUris: [...draft.photoUris, {
            uri: vaultUri, photo_type: 'GOLDEN_COMPARISON', clientPhotoId,
            // Evidence already uploaded via the golden-evidence
            // endpoint; serverPhotoId stops sync re-posting it as a
            // regular photo (GOLDEN_COMPARISON is not a PHOTO_TYPE).
            serverPhotoId: result.evidenceId,
          }],
          updatedAt: Date.now(),
        });
        showAlert('Evidence saved',
          `Original photo saved against golden sample revision ${result.goldenRevisionNumber} (${sample.view_label}).`);
        capturedRef.current = null; // vaulted + source deleted above
        setCapturedUri(null);
      }
    } catch (e: any) {
      showAlert('Upload pending', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  return (
    <Screen>
      <ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: S.xl, gap: S.md }}>
        {/* Header already titles this screen — no in-page duplicate. */}
        <Text style={{ color: C.muted, lineHeight: 20 }}>
          {draft.part.part_number} · {formatRevisionLabel(draft.revision.revision_code)}
          {draft.machine ? ` · ${draft.machine.code || draft.machine.name}` : ''}
        </Text>
        <Card style={{ backgroundColor: C.card }}>
          <Text style={{ color: C.amberDark, fontFamily: FONT.medium, fontWeight: '500', fontSize: 11, letterSpacing: 1.2 }}>VISUAL AID ONLY</Text>
          <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', marginTop: 4 }}>Golden sample comparison</Text>
          <Text style={{ color: C.muted, marginTop: 4 }}>
            Align the part with the approved master photo by eye. This does not
            detect defects, measure dimensions, or decide pass/fail — your
            checkpoint verdicts do that.
          </Text>
        </Card>

        {error ? <ErrorBox message={error} onRetry={load} />
          : samples === null ? <Skeleton height={220} />
          : samples.length === 0 ? (
            <EmptyState icon="goldenSample" title="No approved golden sample"
              hint="Quality has not approved a master photo for this part revision yet. Continue with normal evidence photos."
              actionTitle="Back to camera" onAction={() => goBackOrHome(router)} />
          ) : sample ? (
            <>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm }}>
                {samples.map((s) => (
                  <Pressable key={s.id} accessibilityRole="button"
                    accessibilityLabel={`View ${s.view_label}, golden revision ${s.revision_number}`}
                    accessibilityState={{ selected: s.id === sample.id }}
                    onPress={() => { setSelectedId(s.id); replaceCaptured(null); }}
                    style={{
                      minHeight: 48, justifyContent: 'center', paddingHorizontal: S.md, maxWidth: '100%',
                      borderRadius: 999, borderWidth: 1,
                      borderColor: s.id === sample.id ? C.primaryDeep : C.border,
                      backgroundColor: s.id === sample.id ? C.primary : C.card,
                    }}>
                    <Text style={{ color: s.id === sample.id ? C.onPrimary : C.text, fontFamily: FONT.heading, fontWeight: '700', flexShrink: 1, lineHeight: 20 }} numberOfLines={2}>
                      {s.view_label} · GS rev {s.revision_number}
                    </Text>
                  </Pressable>
                ))}
              </View>
              <Text style={{ color: C.muted, lineHeight: 20 }}>
                Approved by {sample.approved_by_name || 'Quality'}
                {sample.effective_date ? ` · effective ${formatDateIST(sample.effective_date)}` : ''}
                {sample.reference_description ? `\n${sample.reference_description}` : ''}
              </Text>

              {capturedUri ? (
                <View style={{ gap: S.sm }}>
                  {/* Side-by-side: GOLDEN lime outline vs LIVE capture. */}
                  <View style={{ flexDirection: 'row', gap: S.sm }}>
                    <View style={{ flex: 1, borderWidth: 2, borderColor: C.primaryDeep, borderRadius: R.card, backgroundColor: C.card, padding: 8 }}>
                      <View style={{ alignSelf: 'flex-start', backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, marginBottom: 8 }}>
                        <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>GOLDEN</Text>
                      </View>
                      {refSource ? <Image source={refSource} resizeMode="contain" resizeMethod="resize" fadeDuration={0} onError={() => setRefSource(null)}
                        accessibilityLabel={`Golden sample — ${sample.view_label} rev ${sample.revision_number}`}
                        style={{ height: 220, borderRadius: 16, backgroundColor: C.obsidian }} />
                        : <ImagePlaceholder style={{ height: 220, borderRadius: 16 }} label="Golden photo unavailable" />}
                      <Text style={{ color: C.muted, fontSize: 12, marginTop: 8, lineHeight: 17 }} numberOfLines={2}>
                        Approved master · {sample.view_label} rev {sample.revision_number}
                      </Text>
                    </View>
                    <View style={{ flex: 1, borderWidth: 1, borderColor: C.border, borderRadius: R.card, backgroundColor: C.card, padding: 8 }}>
                      <View style={{ alignSelf: 'flex-start', backgroundColor: C.nested, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, marginBottom: 8 }}>
                        <Text maxFontSizeMultiplier={1.3} style={{ color: C.onNested, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>LIVE</Text>
                      </View>
                      <Image source={{ uri: capturedUri }} resizeMode="contain" resizeMethod="resize" fadeDuration={0}
                        accessibilityLabel="Captured photo (original, unmodified)"
                        style={{ height: 220, borderRadius: 16, backgroundColor: C.obsidian }} />
                      <Text style={{ color: C.muted, fontSize: 12, marginTop: 8, lineHeight: 17 }} numberOfLines={2}>
                        Captured photo (original, unmodified)
                      </Text>
                    </View>
                  </View>
                  <PrimaryButton title={busy ? 'Saving…' : 'Use photo as evidence'} icon="check"
                    onPress={accept} loading={busy} />
                  <GhostButton title="Retake" icon="camera" onPress={() => replaceCaptured(null)} />
                </View>
              ) : native && perm?.granted ? (
                <View style={{ gap: S.sm }}>
                  <View style={{ height: 420, borderRadius: R.hero, overflow: 'hidden', backgroundColor: C.obsidian, borderWidth: 2, borderColor: C.primary }}>
                    <CameraView ref={cam} style={{ flex: 1 }} facing="back">
                      {refSource ? (
                        <View pointerEvents="none" style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
                          <Image source={refSource} resizeMode="contain"
                            style={[{ width: '100%', height: '100%' }, overlayStyle(overlay)]} />
                        </View>
                      ) : null}
                    </CameraView>
                    <View pointerEvents="none" style={{ position: 'absolute', top: 14, left: 14, backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>GOLDEN</Text>
                    </View>
                    <View pointerEvents="none" style={{ position: 'absolute', top: 14, right: 14, backgroundColor: C.nested, borderRadius: R.pill, paddingHorizontal: 10, paddingVertical: 4 }}>
                      <Text maxFontSizeMultiplier={1.3} style={{ color: C.onNested, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>LIVE</Text>
                    </View>
                  </View>
                  <Card style={{ gap: S.sm, backgroundColor: C.card }}>
                    <Stepper label="Reference opacity" value={`${overlay.opacityPercent}%`}
                      minusLabel="Decrease reference opacity" plusLabel="Increase reference opacity"
                      onMinus={() => dispatch({ type: 'adjustOpacity', delta: -10 })}
                      onPlus={() => dispatch({ type: 'adjustOpacity', delta: 10 })} />
                    <Stepper label="Reference zoom" value={`${overlay.zoom.toFixed(2)}×`}
                      minusLabel="Zoom reference out" plusLabel="Zoom reference in"
                      onMinus={() => dispatch({ type: 'adjustZoom', delta: -0.1 })}
                      onPlus={() => dispatch({ type: 'adjustZoom', delta: 0.1 })} />
                    <Stepper label="Rotation" value={`${overlay.rotationDeg}°`}
                      minusLabel="Rotate reference left" plusLabel="Rotate reference right"
                      onMinus={() => dispatch({ type: 'rotate', deltaDeg: -5 })}
                      onPlus={() => dispatch({ type: 'rotate', deltaDeg: 5 })} />
                    <Stepper label="Move left / right" value={`${overlay.offsetX}`}
                      minusLabel="Move reference left" plusLabel="Move reference right"
                      onMinus={() => dispatch({ type: 'move', dx: -10, dy: 0 })}
                      onPlus={() => dispatch({ type: 'move', dx: 10, dy: 0 })} />
                    <Stepper label="Move up / down" value={`${overlay.offsetY}`}
                      minusLabel="Move reference up" plusLabel="Move reference down"
                      onMinus={() => dispatch({ type: 'move', dx: 0, dy: -10 })}
                      onPlus={() => dispatch({ type: 'move', dx: 0, dy: 10 })} />
                    <View style={{ alignSelf: 'flex-start' }}>
                      <GhostButton size="small" title="Reset alignment" icon="sync"
                        onPress={() => dispatch({ type: 'reset' })} />
                    </View>
                  </Card>
                  <PrimaryButton title="Capture photo" icon="camera" onPress={shoot} />
                </View>
              ) : (
                <View style={{ gap: S.sm }}>
                  {refSource ? (
                    <View style={{ borderWidth: 2, borderColor: C.primaryDeep, borderRadius: R.card, backgroundColor: C.card, padding: 8 }}>
                      <View style={{ alignSelf: 'flex-start', backgroundColor: C.primary, borderRadius: R.pill, paddingHorizontal: 9, paddingVertical: 3, marginBottom: 8 }}>
                        <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontSize: 10.5, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.8 }}>GOLDEN</Text>
                      </View>
                      <Image source={refSource} resizeMode="contain" resizeMethod="resize" fadeDuration={0} onError={() => setRefSource(null)}
                        accessibilityLabel={`Golden sample — ${sample.view_label} rev ${sample.revision_number}`}
                        style={{ height: 300, borderRadius: 16, backgroundColor: C.obsidian }} />
                    </View>
                  ) : null}
                  <Text style={{ color: C.muted }}>
                    {native
                      ? 'Camera permission is needed for the live overlay.'
                      : 'Live overlay works in the mobile app. On web, compare with the reference above and pick the captured photo.'}
                  </Text>
                  {native && !perm?.granted
                    ? <PrimaryButton title="Allow camera" icon="camera" onPress={requestPerm} />
                    : <PrimaryButton title="Pick captured photo" icon="image" onPress={pick} />}
                </View>
              )}
            </>
          ) : null}
        <View style={{ alignSelf: 'flex-start' }}><GhostButton size="small" title="Back" icon="arrowLeft" onPress={() => goBackOrHome(router)} /></View>
      </ScrollView>
    </Screen>
  );
}
