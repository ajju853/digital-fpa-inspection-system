/** Screen 4 — Profile (GET /auth/me).
 * DEF-014: this screen lives ONLY under (tabs). It used to also exist as
 * app/profile.tsx (root stack) with this file re-exporting it, so a direct
 * navigation to /profile resolved to the root-stack copy — outside the
 * tab navigator — and the bottom tab bar disappeared. Keeping a single
 * route under (tabs) makes /profile always render inside the tabs.
 * Reference layout: in-page title, centred identity card with the sapphire
 * monogram overlapping its top edge, grouped menu with squircle tiles,
 * LANGUAGE card, standalone white Log out row. */
import React, { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../../src/lib/api';
import { useApp } from '../../src/lib/store';
import { User } from '../../src/lib/types';
import { formatRoles } from '../../src/lib/format';
import { Card, IconTile, Screen, Skeleton } from '../../src/components/ui';
import { Icon, IconName } from '../../src/components/icons';
import { LanguageSelector } from '../../src/components/LanguageSelector';
import { LinearGradient } from 'expo-linear-gradient';
import { C, GRAD, R, S, SHADOW } from '../../src/theme';
import { useLogoutFlow } from '../../src/components/useLogoutFlow';

const MENU: { icon: IconName; label: string; href: string; bg: string; color: string }[] = [
  { icon: 'gear', label: 'Settings', href: '/settings', bg: '#E7F0FE', color: C.primary },
  { icon: 'wifiOff', label: 'Offline drafts & sync', href: '/offline-drafts', bg: '#FFF4E5', color: C.orangeDark },
  { icon: 'layers', label: 'Grade references', href: '/grades', bg: '#E0E7FF', color: '#4338CA' },
];

export default function Profile() {
  const { user } = useApp(); const router = useRouter(); const confirmLogout = useLogoutFlow();
  const [me, setMe] = useState<User | null>(user); const [loading, setLoading] = useState(!user);
  useEffect(() => { api<User>('/auth/me').then(setMe).catch(() => {}).finally(() => setLoading(false)); }, []);
  const doLogout = confirmLogout; // pending-sync aware: warns with counts, sync-or-discard
  if (loading) return <Screen><View style={{ padding: S.md }}><Skeleton height={140} /><Skeleton /></View></Screen>;
  const displayName = me?.full_name || me?.username || '—';
  const monogram = displayName.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
  const roleLabel = formatRoles(me?.roles ?? []);
  return (
    <Screen><ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 120 }}>
      <Text accessibilityRole="header" style={{ color: C.text, fontSize: 28, fontWeight: '700', letterSpacing: -0.6, lineHeight: 34 }}>Profile</Text>
      {/* Sapphire monogram overlapping the identity card's top edge. */}
      <View style={{ alignItems: 'center', marginTop: S.lg, zIndex: 1 }}>
        <LinearGradient colors={[...GRAD]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
          accessible accessibilityLabel={`Profile photo placeholder for ${displayName}`}
          style={{
            width: 88, height: 88, borderRadius: 44, alignItems: 'center', justifyContent: 'center',
            borderWidth: 4, borderColor: C.card, marginBottom: -44, zIndex: 1, elevation: 4,
            shadowColor: C.primary, shadowOpacity: 0.35, shadowRadius: 14, shadowOffset: { width: 0, height: 6 },
          }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: '#fff', fontSize: 32, fontWeight: '700', letterSpacing: 0.5 }}>{monogram}</Text>
        </LinearGradient>
      </View>
      <Card style={{ alignItems: 'center', paddingTop: 58, paddingBottom: S.lg }}>
        <Text style={{ color: C.text, fontSize: 21, fontWeight: '700', letterSpacing: -0.4, textAlign: 'center' }} numberOfLines={1} ellipsizeMode="tail">{displayName}</Text>
        {me?.username ? <Text style={{ color: C.muted, marginTop: 3, fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">@{me.username}</Text> : null}
        {roleLabel ? (
          <View accessible accessibilityLabel={`Role: ${roleLabel}`}
            style={{ backgroundColor: '#E7F0FE', borderWidth: 1, borderColor: '#B9D2FB', borderRadius: R.pill, paddingHorizontal: 13, paddingVertical: 5, marginTop: 12, maxWidth: '100%' }}>
            <Text maxFontSizeMultiplier={1.3} numberOfLines={1} style={{ color: C.primaryDeep, fontWeight: '800', fontSize: 12, letterSpacing: 0.3 }}>{roleLabel}</Text>
          </View>
        ) : null}
      </Card>
      <Card style={{ marginTop: S.md, paddingVertical: 4 }}>
        {MENU.map(({ icon, label, href, bg, color }, i) => (
          <Pressable key={href} accessibilityRole="button" accessibilityLabel={label} onPress={() => router.push(href as any)}
            style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: S.md, minHeight: 60, paddingVertical: 8, opacity: pressed ? 0.7 : 1, borderTopWidth: i ? 1 : 0, borderTopColor: C.surfaceMuted })}>
            <IconTile name={icon} size={44} iconSize={22} radius={13} bg={bg} color={color} />
            <Text style={{ color: C.text, fontWeight: '700', fontSize: 15.5, flex: 1 }} numberOfLines={1} ellipsizeMode="tail">{label}</Text>
            <Icon name="chevronRight" size={20} color={C.faint} />
          </Pressable>
        ))}
      </Card>
      <Text accessibilityRole="header" style={{ color: C.muted, fontSize: 12, fontWeight: '800', letterSpacing: 1, marginTop: S.lg, marginBottom: S.sm, marginLeft: 4 }}>LANGUAGE</Text>
      <Card>
        <LanguageSelector compact />
      </Card>
      <Pressable accessibilityRole="button" accessibilityLabel="Log out" onPress={doLogout}
        style={({ pressed }) => ({
          marginTop: S.lg, minHeight: 56, borderRadius: R.card, borderWidth: 1, borderColor: C.border,
          backgroundColor: C.card, flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
          gap: 8, opacity: pressed ? 0.75 : 1, ...SHADOW,
        })}>
        <Icon name="logout" size={20} color={C.ngDark} strokeWidth={2} />
        <Text maxFontSizeMultiplier={1.3} style={{ color: C.ngDark, fontSize: 16, fontWeight: '800' }}>Log out</Text>
      </Pressable>
    </ScrollView></Screen>
  );
}
