/** Image for server-hosted photos (SEC-FPA-027): attaches the Bearer
 * token only for the configured API origin and refuses remote images
 * from any other origin (see lib/authImage.ts). Renders an empty
 * placeholder (same style box) until the source resolves / if refused. */
import React, { useEffect, useState } from 'react';
import { Image, ImageProps, View } from 'react-native';
import { getBase } from '../lib/api';
import { tokens } from '../lib/storage';
import { AuthImageSource, serverImageSource } from '../lib/authImage';

export function AuthImage(
  { uri, ...props }: { uri: string } & Omit<ImageProps, 'source'>,
) {
  const [source, setSource] = useState<AuthImageSource | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const [base, token] = await Promise.all([
        getBase(), tokens.getAccess().catch(() => null),
      ]);
      if (live) setSource(serverImageSource(uri, base, token));
    })().catch(() => { if (live) setSource(null); });
    return () => { live = false; };
  }, [uri]);
  if (!source) return <View style={props.style as any} />;
  return <Image {...props} source={source} />;
}
