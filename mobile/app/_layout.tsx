// FPA-QA-001: register the native CSPRNG (expo-crypto) before any
// store/storage module can generate encryption keys — RN/Hermes has no
// global WebCrypto, so without this offline persistence fails closed.
import '../src/lib/csprng';
import React from 'react';
import { Stack, useRouter, useSegments } from 'expo-router';
import { useCallback, useEffect, useMemo } from 'react';
import { StatusBar } from 'expo-status-bar';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { Platform, Pressable, useWindowDimensions, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AppProvider, useApp } from '../src/lib/store';
import { C, FONT } from '../src/theme';
import { ThemeProvider, useTheme } from '../src/lib/themeContext';
import { passwordChangeRedirect } from '../src/lib/session';
import { StorageErrorBanner } from '../src/components/StorageErrorBanner';
import { WEB_SHELL_MAX_WIDTH } from '../src/lib/layout';
import { loadBundledFonts } from '../src/lib/fonts';
import { goBackOrHome } from '../src/lib/navigation';
import { Icon } from '../src/components/icons';

// Start the non-blocking bundled-font load at module scope — during
// entry-bundle evaluation, before the first React commit — instead of
// in a ThemedShell effect after first paint. Still fire-and-forget:
// first paint uses the system sans and swaps when ready; a failure
// never blocks or crashes boot (see src/lib/fonts.ts). In dev/prod
// builds the same TTFs are also embedded via the expo-font config
// plugin (app.json), so they are available at first paint there and
// this call is a no-op; it remains the Expo Go / web fallback.
loadBundledFonts();

/** Native-header back for stack screens that rely on it (part-info,
 * barcode, camera, summary, submit, ...). The default header back
 * dispatches POP, which is unhandled when the screen was deep-linked /
 * reloaded as the initial route (empty stack) and absent/stuck on some
 * platforms — route every header back through goBackOrHome instead. */
function HeaderBackButton() {
  const router = useRouter(); const { t } = useApp();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={t('nav.goBack')}
      onPress={() => goBackOrHome(router)} hitSlop={8}
      style={({ pressed }) => ({
        width: 48, height: 48, borderRadius: 24, alignItems: 'center',
        justifyContent: 'center', opacity: pressed ? 0.7 : 1,
      })}>
      <Icon name="arrowLeft" size={22} color={C.text} />
    </Pressable>
  );
}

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
/** Expo-web shell: the phone UI must never stretch across a tablet /
 * desktop viewport. On web the whole app (stack screens + floating tab
 * bar, which positions against this container) is capped at 560pt and
 * centred, with hairline edges once the viewport is wider than the
 * shell. Native is untouched (full-bleed on phones/tablets). */
export { WEB_SHELL_MAX_WIDTH };
/** Web-only shell frame: subscribes to window dimensions ONLY on web.
 * On native, useWindowDimensions in the root re-rendered the whole
 * SafeAreaProvider/AppProvider/Stack tree on every Android adjustResize
 * (keyboard open/close), which could dismiss the keyboard on Login. */
function WebShellFrame({ children }: { children: React.ReactNode }) {
  const { width } = useWindowDimensions();
  const webShell = Platform.OS === 'web';
  const shellEdges = webShell && width > WEB_SHELL_MAX_WIDTH;
  return (
    <View style={{
      flex: 1, width: '100%', backgroundColor: C.bg,
      maxWidth: webShell ? WEB_SHELL_MAX_WIDTH : undefined,
      borderLeftWidth: shellEdges ? 1 : 0, borderRightWidth: shellEdges ? 1 : 0,
      borderColor: C.border,
    }}>
      {children}
    </View>
  );
}
function AppStack({ screenOptions }: { screenOptions: any }) {
  const { t } = useApp();
  return (
    <Stack screenOptions={screenOptions}>
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="login" options={{ headerShown: false }} />
          <Stack.Screen name="forgot-password" options={{ title: t('nav.forgotPassword') }} />
          <Stack.Screen name="change-password" options={{ title: t('nav.changePassword'), headerBackVisible: false, headerLeft: () => null, gestureEnabled: false }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen name="areas" options={{ title: t('nav.areas'), headerShown: false }} />
          <Stack.Screen name="machines" options={{ title: t('nav.machines'), headerShown: false }} />
          <Stack.Screen name="part-info" options={{ title: t('nav.partInfo') }} />
          <Stack.Screen name="barcode/[step]" options={{ title: t('nav.barcodeScan') }} />
          <Stack.Screen name="barcode-verify" options={{ title: t('nav.barcodeVerify') }} />
          <Stack.Screen name="barcode-photos" options={{ title: t('nav.barcodePhotos') }} />
          <Stack.Screen name="checklist" options={{ title: t('nav.checklist'), headerShown: false }} />
          <Stack.Screen name="checkpoint/[id]" options={{ title: t('nav.checkpoint') }} />
          <Stack.Screen name="grades" options={{ title: t('nav.grades'), headerShown: false }} />
          <Stack.Screen name="camera" options={{ title: t('nav.camera') }} />
          <Stack.Screen name="image-preview" options={{ title: t('nav.photoPreview') }} />
          <Stack.Screen name="summary" options={{ title: t('nav.summary') }} />
          <Stack.Screen name="submit" options={{ title: t('nav.submit') }} />
          <Stack.Screen name="success" options={{ headerShown: false, gestureEnabled: false }} />
          <Stack.Screen name="rejection" options={{ headerShown: false, gestureEnabled: false }} />
          <Stack.Screen name="detail/[id]" options={{ title: t('nav.detail') }} />
          <Stack.Screen name="offline-drafts" options={{ title: t('nav.offlineDrafts'), headerShown: false }} />
          <Stack.Screen name="settings" options={{ title: t('nav.settings'), headerShown: false }} />
          <Stack.Screen name="alerts" options={{ title: t('nav.alerts'), headerShown: false }} />
          <Stack.Screen name="intelligence" options={{ title: t('nav.intelligence') }} />
          <Stack.Screen name="machine-health" options={{ title: t('nav.machineHealth') }} />
          <Stack.Screen name="shift-handover" options={{ title: t('nav.shiftHandover') }} />
          <Stack.Screen name="defect-history" options={{ title: t('nav.defectHistory') }} />
          <Stack.Screen name="golden-compare" options={{ title: t('nav.goldenCompare') }} />
          <Stack.Screen name="production-change" options={{ title: t('nav.productionChange') }} />
          <Stack.Screen name="containment" options={{ title: t('nav.containment'), headerShown: false }} />
          <Stack.Screen name="ncr" options={{ title: t('nav.ncr'), headerShown: false }} />
          <Stack.Screen name="complaints/[id]" options={{ title: t('complaints.title'), headerShown: false }} />
          <Stack.Screen name="patrol" options={{ title: t('nav.patrol'), headerShown: false }} />
          <Stack.Screen name="changeover" options={{ title: t('nav.changeover'), headerShown: false }} />
          <Stack.Screen name="grn-receive" options={{ title: t('nav.grn'), headerShown: false }} />
          <Stack.Screen name="iqc" options={{ title: t('nav.iqc'), headerShown: false }} />
          <Stack.Screen name="supplier-scorecard" options={{ title: t('nav.scorecard'), headerShown: false }} />
          <Stack.Screen name="dispatch-gate" options={{ title: t('nav.dispatchGate'), headerShown: false }} />
          <Stack.Screen name="skill-check" options={{ title: t('skills.title') }} />
          <Stack.Screen name="copq-summary" options={{ title: t('nav.copq'), headerShown: false }} />
    </Stack>
  );
}
function ThemedShell() {
  const { isDaylight } = useTheme();
  const headerLeft = useCallback(() => <HeaderBackButton />, []);
  const screenOptions = useMemo(() => ({
    headerStyle: { backgroundColor: C.bg }, headerTintColor: C.text,
    headerTitleStyle: { fontFamily: FONT.heading, fontWeight: '700' as const, color: C.text, letterSpacing: -0.2 },
    headerShadowVisible: false, contentStyle: { backgroundColor: C.bg },
    animation: 'slide_from_right' as const, headerLeft,
  }), [isDaylight, headerLeft]);
  const app = (
    <SafeAreaProvider>
      <AppProvider>
        <StatusBar style={isDaylight ? 'dark' : 'light'} />
        <AuthGuard />
        <StorageErrorBanner />
        <AppStack screenOptions={screenOptions} />
      </AppProvider>
    </SafeAreaProvider>
  );
  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: C.bg, alignItems: 'center' }}>
      {Platform.OS === 'web'
        ? <WebShellFrame>{app}</WebShellFrame>
        : <View style={{ flex: 1, width: '100%', backgroundColor: C.bg }}>{app}</View>}
    </GestureHandlerRootView>
  );
}

export default function RootLayout() {
  return (
    <ThemeProvider>
      <ThemedShell />
    </ThemeProvider>
  );
}
