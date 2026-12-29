/**
 * Compact FPA validity / release-gate badge (Phase 1).
 * Server-evaluated state only — the client never decides release.
 * Obsidian + Daylight via theme tokens; semantic colours only
 * (valid green check semantics, expiring amber, blocked/expired red).
 */
import React from 'react';
import { Text, View } from 'react-native';
import { C, FONT } from '../theme';
import { ReleaseGate, releaseGateBadgeText } from '../lib/fpaTriggers';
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
  if (!gate) return null;
  const tone = releaseGateTone(gate.state);
  const text = releaseGateBadgeText(gate);
  return (
    <View
      accessible
      accessibilityLabel={`Release gate: ${text}`}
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
