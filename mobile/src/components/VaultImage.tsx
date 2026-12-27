/** Image that can display encrypted vault photos (FPA-QA-018):
 * decrypts to a cache temp for display and deletes it on unmount /
 * uri change. Non-vault URIs render directly. */
import React, { useEffect, useState } from 'react';
import { Image, ImageProps } from 'react-native';
import { isVaultUri, resolvePhotoForUse } from '../lib/photoVault';
import { isRemoteImageUri } from '../lib/authImage';
import { AuthImage } from './AuthImage';

export function VaultImage(
  { uri, ...props }: { uri: string } & Omit<ImageProps, 'source'>,
) {
  const [displayUri, setDisplayUri] = useState<string | null>(
    isVaultUri(uri) ? null : uri);
  useEffect(() => {
    if (!isVaultUri(uri)) { setDisplayUri(uri); return undefined; }
    let cancelled = false;
    let cleanup: (() => Promise<void>) | null = null;
    resolvePhotoForUse(uri)
      .then((resolved) => {
        cleanup = resolved.cleanup;
        if (cancelled) { void resolved.cleanup(); return; }
        setDisplayUri(resolved.uri);
      })
      .catch(() => { if (!cancelled) setDisplayUri(null); });
    return () => {
      cancelled = true;
      if (cleanup) void cleanup();
    };
  }, [uri]);
  // Server-hosted photos need Bearer auth (SEC-FPA-027) and must never
  // load from a non-API origin; AuthImage enforces both.
  if (isRemoteImageUri(uri)) return <AuthImage uri={uri} {...props} />;
  return <Image {...props} source={displayUri ? { uri: displayUri } : undefined} />;
}
