import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { C } from '../theme';
import { ResultValue } from '../lib/types';

/** Extra-large OK / NG targets (min 72px) — colour + icon + label, never colour alone. */
export function OkNg({ value, onChange, compact }: { value: ResultValue; onChange: (v: 'OK' | 'NG') => void; compact?: boolean }) {
  const h = compact ? 56 : 76;
  const btn = (v: 'OK' | 'NG', bg: string, icon: string) => {
    const active = value === v;
    return (
      <Pressable key={v} accessibilityRole="button" accessibilityLabel={`Mark ${v}`} accessibilityState={{ selected: active }} onPress={() => onChange(v)}
        style={({ pressed }) => ({ flex: 1, height: h, borderRadius: 18, alignItems: 'center', justifyContent: 'center', backgroundColor: active ? bg : bg + '26', borderWidth: 2, borderColor: active ? bg : bg + '55', opacity: pressed ? 0.85 : 1, transform: [{ scale: pressed ? 0.97 : 1 }] })}>
        <Text style={{ color: active ? '#fff' : bg, fontSize: compact ? 19 : 24, fontWeight: '900' }}>{icon} {v}</Text>
      </Pressable>
    );
  };
  return <View style={{ flexDirection: 'row', gap: 12 }}>{btn('OK', C.ok, '✓')}{btn('NG', C.ng, '✕')}</View>;
}
