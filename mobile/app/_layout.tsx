import React from 'react';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { AppProvider } from '../src/lib/store';
import { C } from '../src/theme';

export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: C.ink }}>
      <AppProvider>
        <StatusBar style="light" />
        <Stack screenOptions={{ headerStyle: { backgroundColor: C.ink }, headerTintColor: C.text, headerTitleStyle: { fontWeight: '800' }, contentStyle: { backgroundColor: C.ink }, animation: 'slide_from_right' }}>
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="login" options={{ headerShown: false }} />
          <Stack.Screen name="forgot-password" options={{ title: 'Forgot password' }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen name="areas" options={{ title: 'Production areas' }} />
          <Stack.Screen name="machines" options={{ title: 'Machines' }} />
          <Stack.Screen name="scan-qr" options={{ title: 'Scan machine QR' }} />
          <Stack.Screen name="part-info" options={{ title: 'Part information' }} />
          <Stack.Screen name="barcode/[step]" options={{ title: 'Barcode scan' }} />
          <Stack.Screen name="barcode-verify" options={{ title: 'Barcode verification' }} />
          <Stack.Screen name="checklist" options={{ title: 'Inspection checklist' }} />
          <Stack.Screen name="checkpoint/[id]" options={{ title: 'Checkpoint' }} />
          <Stack.Screen name="grades" options={{ title: 'Surface grade references' }} />
          <Stack.Screen name="camera" options={{ title: 'Capture photo' }} />
          <Stack.Screen name="image-preview" options={{ title: 'Photo preview' }} />
          <Stack.Screen name="summary" options={{ title: 'Inspection summary' }} />
          <Stack.Screen name="submit" options={{ title: 'Submit inspection' }} />
          <Stack.Screen name="success" options={{ headerShown: false }} />
          <Stack.Screen name="rejection" options={{ headerShown: false }} />
          <Stack.Screen name="detail/[id]" options={{ title: 'Inspection detail' }} />
          <Stack.Screen name="offline-drafts" options={{ title: 'Offline drafts & sync' }} />
          <Stack.Screen name="profile" options={{ title: 'Profile' }} />
          <Stack.Screen name="settings" options={{ title: 'Settings' }} />
        </Stack>
      </AppProvider>
    </GestureHandlerRootView>
  );
}
