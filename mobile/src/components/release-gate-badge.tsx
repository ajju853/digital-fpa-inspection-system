/**
 * Compact FPA validity / release-gate badge (Phase 1).
 * Server-evaluated state only — the client never decides release.
 * Obsidian + Daylight via theme tokens; semantic colours only
 * (valid green check semantics, expiring amber, blocked/expired red).
 */
import React from 'react';
import { Text, View } from 'react-native';
import { C, FONT } from '../theme';
import { ReleaseGate } from '../lib/fpaTriggers';
import { useApp } from '../lib/store';
import { makeTranslator, TranslationKey } from '../i18n';
const EN_T = makeTranslator('en');
const GATE_KEYS: Record<string, TranslationKey> = {
  VALID: 'gate.valid', EXPIRING_SOON: 'gate.expiringSoon',
  EXPIRED: 'gate.expired', FPA_REQUIRED: 'gate.required',
  QUARANTINED: 'gate.quarantined',
  CHANGEOVER_OPEN: 'gate.changeoverOpen', BLOCKED: 'gate.blocked',
};
import { Icon } from './icons';

export function releaseGateTone(state?: string | null): {
  fg: string; bg: string; border: string;
} {
  switch ((state || '').toUpperCase()) {
    case 'VALID':
      return { fg: C.okDark, bg: C.okBg, border: C.ok };
    case 'EXPIRING_SOON':
      return { fg: C.amberDark, bg: C.amberBg, border: C.amber };
    case 'EXPIRED': case 'FPA_REQUIRED': case 'QUARANTINED':
    case 'CHANGEOVER_OPEN': case 'BLOCKED':
      return { fg: C.ngDark, bg: C.ngBg, border: C.ng };
    default:
      return { fg: C.muted, bg: C.card2, border: C.border };
  }
}

export function ReleaseGateBadge({ gate, compact = false }: {
  gate: ReleaseGate | null | undefined; compact?: boolean;
}) {
  const t = useApp()?.t ?? EN_T;
  if (!gate) return null;
  const tone = releaseGateTone(gate.state);
  const mins = gate.minutes_remaining;
  const left = (gate.state === 'VALID' || gate.state === 'EXPIRING_SOON')
      && mins != null && mins > 0
    ? (mins >= 60 ? t('gate.hoursLeft', { hours: Math.floor(mins / 60) })
      : t('gate.minsLeft', { mins })) : null;
  const text = t(GATE_KEYS[(gate.state || '').toUpperCase()]
      ?? 'gate.unknown') + (left ? ` · ${left}` : '');
  return (
    <View
      accessible
      accessibilityLabel={t('gate.a11y', { text })}
      style={{
        flexDirection: 'row', alignItems: 'center', gap: 4,
        alignSelf: 'flex-start', borderRadius: 999, borderWidth: 1,
        borderColor: tone.border, backgroundColor: tone.bg,
        paddingHorizontal: compact ? 7 : 10,
        paddingVertical: compact ? 2 : 4,
      }}>
      <Icon name={gate.state === 'VALID' ? 'checkCircle' : 'alertTriangle'}
        size={compact ? 11 : 13} color={tone.fg} />
      <Text
        maxFontSizeMultiplier={1.25}
        numberOfLines={1}
        style={{
          color: tone.fg, fontFamily: FONT.semibold, fontWeight: '600',
          fontSize: compact ? 10 : 12, lineHeight: compact ? 13 : 16,
          includeFontPadding: false, fontVariant: ['tabular-nums'],
        }}>
        {text}
      </Text>
    </View>
  );
}
