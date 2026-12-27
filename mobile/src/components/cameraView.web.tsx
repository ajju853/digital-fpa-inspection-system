/** Web stub — deliberately does NOT import expo-camera. The real
 * package's web QR scanner creates a worker at module load that
 * importScripts a QR decoder from a public CDN; offline that fails with
 * page errors and online it is an unneeded third-party request.
 * Screens already gate live preview to native and offer manual
 * entry / image picker on web, so a null view + denied permission
 * is the correct web behaviour. */
import React from 'react';
import { View } from 'react-native';

export interface CameraViewType {
  takePictureAsync: (options?: { quality?: number }) => Promise<{ uri: string } | undefined>;
}

export const CameraView = React.forwardRef<CameraViewType, any>(
  function CameraViewStub(props, ref) {
    React.useImperativeHandle(ref, () => ({
      takePictureAsync: async () => undefined,
    }));
    return <View style={props.style}>{props.children}</View>;
  },
);

export function useCameraPermissions(): [
  { granted: boolean; canAskAgain: boolean; status: string },
  () => Promise<{ granted: boolean; canAskAgain: boolean; status: string }>,
] {
  const denied = { granted: false, canAskAgain: false, status: 'denied' };
  return [denied, async () => denied];
}
