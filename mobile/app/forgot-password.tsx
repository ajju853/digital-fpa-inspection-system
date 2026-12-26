/** Screen 3 — Forgot password (admin-reset notice; no email service in v1) */
import React from 'react';
import { Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { Card, PrimaryButton, Screen } from '../src/components/ui';
import { C, S } from '../src/theme';

export default function ForgotPassword() {
  const router = useRouter();
  return (
    <Screen><View style={{ padding: S.lg }}>
      <Text style={{ fontSize: 48, marginBottom: S.md }}>🔐</Text>
      <Text style={{ color: C.text, fontSize: 24, fontWeight: '900' }}>Password reset is admin-managed</Text>
      <Card style={{ marginTop: S.lg }}>
        <Text style={{ color: C.muted, lineHeight: 22, fontSize: 15 }}>
          For plant security there is no email self-reset. Ask your Quality Manager or Administrator to reset your password from the web Admin panel, then sign in with the temporary password and change it in Settings.
        </Text>
      </Card>
      <View style={{ marginTop: S.lg }}><PrimaryButton title="Back to sign in" onPress={() => router.back()} /></View>
    </View></Screen>
  );
}
