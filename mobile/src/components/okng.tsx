import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { C } from '../theme';
import { ResultValue } from '../lib/types';
import { Icon } from './icons';

/** Extra-large OK / NG targets (64–76px) — colour + SVG icon + label, never colour alone. */
export function OkNg({ value, onChange, compact }: { value: ResultValue; onChange: (v: 'OK' | 'NG') => void; compact?: boolean }) {
  const h = compact ? 64 : 76;
  const btn = (v: 'OK' | 'NG', bg: string, bgTint: string, textDark: string) => {
    const active = value === v;
    return (
      <Pressable key={v} accessibilityRole="button" accessibilityLabel={`Mark ${v}`}
        accessibilityState={{ selected: active }} onPress={() => onChange(v)}
        style={({ pressed }) => ({
          flex: 1, height: h, borderRadius: 18, alignItems: 'center', justifyContent: 'center',
          flexDirection: 'row', gap: 8,
          backgroundColor: active ? bg : bgTint,
          borderWidth: active ? 2 : 1.5, borderColor: active ? bg : bg + '66',
          opacity: pressed ? 0.88 : 1, transform: [{ scale: pressed ? 0.97 : 1 }],
          shadowColor: bg, shadowOpacity: active ? 0.3 : 0, shadowRadius: 12,
          shadowOffset: { width: 0, height: 5 }, elevation: active ? 4 : 0,
        })}>
        <Icon name={v === 'OK' ? 'check' : 'x'} size={compact ? 22 : 26} color={active ? '#fff' : textDark} strokeWidth={2.4} />
        <Text style={{ color: active ? '#fff' : textDark, fontSize: compact ? 19 : 23, fontWeight: '900', letterSpacing: 0.4 }}>{v}</Text>
      </Pressable>
    );
  };
  return (
    <View style={{ flexDirection: 'row', gap: 12 }}>
      {btn('OK', C.ok, C.okBg, C.okDark)}
      {btn('NG', C.ng, C.ngBg, C.ngDark)}
    </View>
  );
}
