/** Native camera re-export. Web resolves cameraView.web.tsx instead,
 * so the web bundle never imports expo-camera: its web QR scanner
 * spawns a worker that importScripts a QR decoder from a CDN at module load,
 * which breaks offline plant use and leaks a third-party request.
 * Manual code entry / image picker are the web paths. */
export { CameraView, useCameraPermissions } from 'expo-camera';
export type { CameraView as CameraViewType } from 'expo-camera';
