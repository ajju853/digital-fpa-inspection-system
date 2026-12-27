/**
 * Language selector (en/hi/mr) — iOS segmented control: grey track,
 * white thumb on the selected segment, no borders.
 * Switching is display-only: it calls setLang and never touches the
 * active draft, so it is safe to use mid-inspection without losing
 * progress or changing results.
 */
import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { LOCALE_OPTIONS, Locale, translate } from '../i18n';
import { useApp } from '../lib/store';
import { C, FONT } from '../theme';
import { Icon } from './icons';

export function LanguageSelector({ compact }: { compact?: boolean }) {
  const { lang, setLang, t } = useApp();
  return (
    <View>
      {/* Visible label so the switcher is never three mystery pills. */}
      <Text style={{ color: C.muted, fontFamily: FONT.devanagariSemibold, fontWeight: '700', fontSize: 11.5, letterSpacing: 1, marginBottom: 6 }}>
        {t('language.title').toUpperCase()} / भाषा
      </Text>
      <View style={{
        flexDirection: 'row', backgroundColor: C.card2,
        borderRadius: 14, padding: 3,
      }}
        accessibilityRole="radiogroup"
        accessibilityLabel={t('language.title')}>
        {LOCALE_OPTIONS.map(({ code, labelKey }) => {
          const selected = lang === code;
          return (
            <Pressable key={code} accessibilityRole="radio"
              accessibilityLabel={translate(code as Locale, labelKey)}
              accessibilityState={{ selected }}
              onPress={() => setLang(code as Locale)}
              style={({ pressed }) => ({
                flex: 1, minHeight: compact ? 44 : 48, borderRadius: 11,
                alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 5,
                paddingHorizontal: 6,
                backgroundColor: selected ? C.primary : 'transparent',
                opacity: pressed && !selected ? 0.6 : 1,
                ...(selected ? {
                  shadowColor: '#000000', shadowOpacity: 0.12, shadowRadius: 6,
                  shadowOffset: { width: 0, height: 2 }, elevation: 2,
                } : null),
              })}>
              {selected ? <Icon name="check" size={13} color={C.onPrimary} /> : null}
              <Text style={{
                fontFamily: code === 'en' ? FONT.semibold : FONT.devanagariSemibold,
                color: selected ? C.onPrimary : C.muted,
                fontWeight: selected ? '700' : '600',
                fontSize: compact ? 13 : 15, textAlign: 'center',
              }}>{compact ? ({ en: 'EN', hi: 'हिन्दी', mr: 'मराठी' } as Record<string,string>)[code] : translate(code as Locale, labelKey)}</Text>
            </Pressable>
          );
        })}
      </View>
      {!compact ? (
        <Text style={{ color: C.muted, fontSize: 12, marginTop: 8, lineHeight: 17 }}>
          {t('language.note')} {t('language.reviewNote')}
        </Text>
      ) : null}
    </View>
  );
}
