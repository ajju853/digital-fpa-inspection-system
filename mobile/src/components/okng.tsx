import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { ResultValue } from '../lib/types';
import { okNgSelectionStyle } from '../lib/checklist';
import { Icon } from './icons';

/**
 * OK / NG targets — colour + SVG icon + label, never colour alone.
 * Selected OK is solid green, selected NG is solid red; the unselected
 * side stays a pale tint so the choice reads at a glance.
 *
 * Variants:
 * - default: extra-large (76px) side-by-side, checkpoint detail.
 * - compact: 64px side-by-side.
 * - row: compact right-hand pair for checklist rows (52px tall × 60px
 *   wide — still above the 44px touch-target minimum — bare OK/NG
 *   tokens so 5–6 checkpoints fit per screen; localized wording stays
 *   in the accessibility label).
 */
export function OkNg({ value, onChange, compact, row, labels }: {
  value: ResultValue; onChange: (v: 'OK' | 'NG') => void; compact?: boolean; row?: boolean;
  /** Localized display labels; OK/NG tokens remain visible in every
   * language (e.g. "OK — ठीक है"). Defaults to the bare tokens. */
  labels?: { ok: string; ng: string; markOk?: string; markNg?: string };
}) {
  const h = row ? 52 : compact ? 64 : 76;
  const btn = (v: 'OK' | 'NG') => {
    const s = okNgSelectionStyle(value, v);
    return (
      <Pressable key={v} accessibilityRole="button" accessibilityLabel={v === 'OK' ? (labels?.markOk ?? 'Mark OK') : (labels?.markNg ?? 'Mark NG')}
        accessibilityState={{ selected: s.selected }} onPress={() => onChange(v)}
        style={({ pressed }) => ({
          flex: row ? undefined : 1, width: row ? 60 : undefined, height: h,
          borderRadius: row ? 13 : 18, alignItems: 'center', justifyContent: 'center',
          flexDirection: row ? 'column' : 'row', gap: row ? 1 : 8,
          backgroundColor: s.backgroundColor,
          borderWidth: s.selected ? 2 : 1.5, borderColor: s.borderColor,
          opacity: pressed ? 0.88 : 1, transform: [{ scale: pressed ? 0.97 : 1 }],
          shadowColor: s.backgroundColor, shadowOpacity: s.selected ? 0.3 : 0, shadowRadius: 12,
          shadowOffset: { width: 0, height: 5 }, elevation: s.selected ? 4 : 0,
        })}>
        <Icon name={v === 'OK' ? 'check' : 'x'} size={row ? 17 : compact ? 22 : 26} color={s.textColor} strokeWidth={2.4} />
        <Text style={{ color: s.textColor, fontSize: row ? 14 : compact ? 19 : 23, fontWeight: '700', letterSpacing: 0.4 }}>
          {row ? v : v === 'OK' ? (labels?.ok ?? v) : (labels?.ng ?? v)}
        </Text>
      </Pressable>
    );
  };
  return (
    <View style={{ flexDirection: 'row', gap: row ? 6 : 12 }}>
      {btn('OK')}
      {btn('NG')}
    </View>
  );
}
