/** Image that can display encrypted vault photos (FPA-QA-018):
 * decrypts to a cache temp for display and deletes it on unmount /
 * uri change. Non-vault URIs render directly. Decrypt/load failures
 * render a labelled placeholder, never a blank box. */
import React, { useEffect, useState } from 'react';
import { Image, ImageProps } from 'react-native';
import { isVaultUri, resolvePhotoForUse } from '../lib/photoVault';
import { imagePropsEqual, isRemoteImageUri } from '../lib/authImage';
import { AuthImage, ImagePlaceholder } from './AuthImage';
import { useApp } from '../lib/store';
import { makeTranslator } from '../i18n';
const EN_T = makeTranslator('en');

function VaultImageInner(
  { uri, thumbnail, ...props }: { uri: string; thumbnail?: boolean } & Omit<ImageProps, 'source'>,
) {
  const t = useApp()?.t ?? EN_T;
  // Track which source URI the decrypted temp belongs to: on uri
  // change the previous photo must never render for the new evidence
  // while decryption is in flight (or after it fails).
  const [resolved, setResolved] = useState<{ forUri: string; uri: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const displayUri = !isVaultUri(uri) ? uri
    : resolved?.forUri === uri ? resolved.uri : null;
  useEffect(() => {
    setFailed(false);
    if (!isVaultUri(uri)) return undefined;
    let cancelled = false;
    let cleanup: (() => Promise<void>) | null = null;
    resolvePhotoForUse(uri, undefined, { preview: !!thumbnail })
      .then((r) => {
        cleanup = r.cleanup;
        if (cancelled) { void r.cleanup(); return; }
        setResolved({ forUri: uri, uri: r.uri });
      })
      .catch(() => { if (!cancelled) { setResolved(null); setFailed(true); } });
    return () => {
      cancelled = true;
      if (cleanup) void cleanup();
    };
  }, [uri, thumbnail]);
  // Server-hosted photos need Bearer <redacted> (SEC-FPA-027) and must never
  // load from a non-API origin; AuthImage enforces both.
  if (isRemoteImageUri(uri)) return <AuthImage uri={uri} {...props} />;
  if (failed || !uri) return <ImagePlaceholder style={props.style} label={t('camera.photoUnavailable')} />;
  if (!displayUri) return <ImagePlaceholder style={props.style} label={t('camera.loadingPhoto')} loading />;
  // Same decode defaults as AuthImage: downsample to the laid-out box
  // on Android (56dp barcode thumbs must not decode a full 1600px
  // photo) and no 300ms fade over the labelled placeholder. Caller
  // props still win. RN re-decodes at the new size when the box
  // changes, so image-preview zoom is unaffected.
  return <Image resizeMethod="resize" fadeDuration={0} {...props} source={{ uri: displayUri }} onError={() => setFailed(true)} />;
}

export const VaultImage = React.memo(VaultImageInner, imagePropsEqual);
