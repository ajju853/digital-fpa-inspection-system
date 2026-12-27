// FPA-QA-001: register the native CSPRNG (expo-crypto) before any
// store/storage module can generate encryption keys — RN/Hermes has no
// global WebCrypto, so without this offline persistence fails closed.
import '../src/lib/csprng';
import React from 'react';
import { Stack, useRouter, useSegments } from 'expo-router';
import { useEffect } from 'react';
import { StatusBar } from 'expo-status-bar';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AppProvider, useApp } from '../src/lib/store';
import { C } from '../src/theme';
import { passwordChangeRedirect } from '../src/lib/session';
import { StorageErrorBanner } from '../src/components/StorageErrorBanner';

const PUBLIC_SEGMENTS = ['', 'index', 'login', 'forgot-password', 'settings'];
/** Deep-link guard: every non-public stack screen requires a session.
 * Settings stays public so the server URL can be fixed before login. */
function AuthGuard() {
  const { ready, user } = useApp(); const router = useRouter(); const segments = useSegments();
  useEffect(() => {
    if (!ready) return;
    const seg = segments[0] ?? '';
    const pwRedirect = passwordChangeRedirect(user, seg);
    if (!user && !PUBLIC_SEGMENTS.includes(seg)) router.replace('/login');
    else if (pwRedirect) router.replace(pwRedirect as any);
    else if (user && seg === 'login') router.replace('/(tabs)');
  }, [ready, user, segments, router]);
  return null;
}
export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: C.bg }}>
     <SafeAreaProvider>
      <AppProvider>
        <StatusBar style="light" />
        <AuthGuard />
        <StorageErrorBanner />
        <Stack screenOptions={{ headerStyle: { backgroundColor: C.bg }, headerTintColor: C.text, headerTitleStyle: { fontWeight: '800', color: C.text, letterSpacing: -0.2 }, headerShadowVisible: false, contentStyle: { backgroundColor: C.bg }, animation: 'slide_from_right' }}>
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="login" options={{ headerShown: false }} />
          <Stack.Screen name="forgot-password" options={{ title: 'Forgot password' }} />
          <Stack.Screen name="change-password" options={{ title: 'Change password', headerBackVisible: false, gestureEnabled: false }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen name="areas" options={{ title: 'Production areas', headerShown: false }} />
          <Stack.Screen name="machines" options={{ title: 'Machines' }} />
          <Stack.Screen name="scan-qr" options={{ title: 'Scan machine QR' }} />
          <Stack.Screen name="part-info" options={{ title: 'Part information' }} />
          <Stack.Screen name="barcode/[step]" options={{ title: 'Barcode scan' }} />
          <Stack.Screen name="barcode-verify" options={{ title: 'Barcode verification' }} />
          <Stack.Screen name="barcode-photos" options={{ title: 'Barcode photos' }} />
          <Stack.Screen name="checklist" options={{ title: 'Inspection checklist', headerShown: false }} />
          <Stack.Screen name="checkpoint/[id]" options={{ title: 'Checkpoint' }} />
          <Stack.Screen name="grades" options={{ title: 'Surface grade references', headerShown: false }} />
          <Stack.Screen name="camera" options={{ title: 'Capture photo' }} />
          <Stack.Screen name="image-preview" options={{ title: 'Photo preview' }} />
          <Stack.Screen name="summary" options={{ title: 'Inspection summary' }} />
          <Stack.Screen name="submit" options={{ title: 'Submit inspection' }} />
          <Stack.Screen name="success" options={{ headerShown: false, gestureEnabled: false }} />
          <Stack.Screen name="rejection" options={{ headerShown: false, gestureEnabled: false }} />
          <Stack.Screen name="detail/[id]" options={{ title: 'Inspection detail' }} />
          <Stack.Screen name="offline-drafts" options={{ title: 'Offline drafts & sync' }} />
          {/* No root "profile" screen: Profile is a bottom tab only
              (app/(tabs)/profile.tsx) so /profile keeps the tab bar
              (DEF-014). */}
          <Stack.Screen name="settings" options={{ title: 'Settings', headerShown: false }} />
          <Stack.Screen name="alerts" options={{ title: 'Repeat-defect alerts', headerShown: false }} />
          <Stack.Screen name="intelligence" options={{ title: 'Quality intelligence' }} />
          <Stack.Screen name="machine-health" options={{ title: 'Machine health' }} />
          <Stack.Screen name="shift-handover" options={{ title: 'Shift handover' }} />
          <Stack.Screen name="defect-history" options={{ title: 'Defect history' }} />
          <Stack.Screen name="golden-compare" options={{ title: 'Golden sample compare' }} />
          <Stack.Screen name="production-change" options={{ title: 'Production change' }} />
        </Stack>
      </AppProvider>
     </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
