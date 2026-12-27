/**
 * Global banner for local-persistence failures. When setJSON rejects
 * (storage full, encryption key unavailable, …) the store records
 * storageError; this makes it visible on every screen instead of the
 * old silent swallow that lost offline drafts on app kill.
 */
import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { useApp } from '../lib/store';
import { C, FONT, S } from '../theme';
import { Icon } from './icons';

export function StorageErrorBanner() {
  const { storageError, clearStorageError } = useApp();
  if (!storageError) return null;
  return (
    <View
      accessibilityLiveRegion="assertive"
      style={{
        flexDirection: 'row', alignItems: 'center', gap: S.sm,
        backgroundColor: C.ngBg, borderBottomWidth: 1, borderBottomColor: '#FECDCA',
        paddingHorizontal: S.md, paddingVertical: 10,
      }}>
      <Icon name="alertTriangle" size={18} color={C.ngDark} />
      <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13, lineHeight: 18, flex: 1 }}>
        {`Not saved on this device: ${storageError}`}
      </Text>
      <Pressable
        accessibilityRole="button" accessibilityLabel="Dismiss storage error"
        onPress={clearStorageError}
        style={{ minWidth: 48, minHeight: 48, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="x" size={18} color={C.ngDark} />
      </Pressable>
    </View>
  );
}
