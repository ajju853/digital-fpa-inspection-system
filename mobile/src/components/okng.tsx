import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { ResultValue } from '../lib/types';
import { okNgSelectionStyle } from '../lib/checklist';
import { Icon } from './icons';
import { C, FONT } from '../theme';
import { useApp } from '../lib/store';
import { makeTranslator } from '../i18n';
const EN_T = makeTranslator('en');

/**
 * OK / NG targets — colour + SVG icon + label, never colour alone.
 * Obsidian & Lime: selected OK is solid safety green, selected NG is
 * solid safety red, both with obsidian-black text/icon (white on
 * the green/red fills is 3.3:1 / 3.6:1 — fails AA for the 14px
 * row label; black is 5.6:1 / 5.2:1); the unselected side is a charcoal
 * pill with muted text so the verdict reads at a glance. Lime is the
 * brand accent only and never carries an OK/NG verdict.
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
  const t = useApp()?.t ?? EN_T;
  const h = row ? 52 : compact ? 64 : 76;
  const btn = (v: 'OK' | 'NG') => {
    const s = okNgSelectionStyle(value, v);
    return (
      <Pressable key={v} accessibilityRole="button" accessibilityLabel={v === 'OK' ? (labels?.markOk ?? t('result.markOk')) : (labels?.markNg ?? t('result.markNg'))}
        accessibilityState={{ selected: s.selected }} onPress={() => onChange(v)}
        style={({ pressed }) => ({
          flex: row ? undefined : 1, minWidth: 0, width: row ? 60 : undefined, minHeight: h, paddingVertical: 6,
          borderRadius: row ? 999 : 20, alignItems: 'center', justifyContent: 'center',
          flexDirection: row ? 'column' : 'row', gap: row ? 1 : 8,
          // Unselected = charcoal glove pill; selected keeps the solid
          // safety fill from okNgSelectionStyle (green OK / red NG).
          backgroundColor: s.selected ? s.backgroundColor : C.surfaceMuted,
          borderWidth: s.selected ? 2 : 1.5, borderColor: s.selected ? s.borderColor : C.border,
          opacity: pressed ? 0.88 : 1, transform: [{ scale: pressed ? 0.97 : 1 }],
          shadowColor: C.obsidian, shadowOpacity: s.selected ? 0.18 : 0, shadowRadius: 4,
          shadowOffset: { width: 0, height: 5 }, elevation: s.selected ? 4 : 0,
        })}>
        <Icon name={v === 'OK' ? 'check' : 'x'} size={row ? 17 : compact ? 22 : 26} color={s.selected ? s.textColor : C.muted} />
        <Text numberOfLines={2} adjustsFontSizeToFit minimumFontScale={0.7}
          style={{ color: s.selected ? s.textColor : C.muted, fontSize: row ? 14 : 17, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: 0.4, flexShrink: 1, textAlign: 'center', lineHeight: row ? 17 : 22, paddingHorizontal: 4 }}>
          {row ? v : v === 'OK' ? (labels?.ok ?? t('result.okWord')) : (labels?.ng ?? t('result.ngWord'))}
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
