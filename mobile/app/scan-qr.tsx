/** Legacy /scan-qr entry point.
 * Scan was consolidated into app/(tabs)/scan.tsx. This redirect
 * overwrites the stale remote copy (snapshot pushes cannot delete)
 * so old links/bookmarks land on the current Scan tab. */
import { Redirect } from 'expo-router';

export default function ScanQrRedirect() {
  return <Redirect href="/(tabs)/scan" />;
}
