/**
 * Language selector (en/hi/mr). Switching is display-only: it calls
 * setLang and never touches the active draft, so it is safe to use
 * mid-inspection without losing progress or changing results.
 */
import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { LOCALE_OPTIONS, Locale, translate } from '../i18n';
import { useApp } from '../lib/store';
import { C, S } from '../theme';

export function LanguageSelector({ compact }: { compact?: boolean }) {
  const { lang, setLang, t } = useApp();
  return (
    <View>
      <View style={{ flexDirection: 'row', gap: S.sm }}
        accessibilityRole="radiogroup"
        accessibilityLabel={t('language.title')}>
        {LOCALE_OPTIONS.map(({ code, labelKey }) => {
          const selected = lang === code;
          return (
            <Pressable key={code} accessibilityRole="radio"
              accessibilityLabel={translate(code as Locale, labelKey)}
              accessibilityState={{ selected }}
              onPress={() => setLang(code as Locale)}
              style={{
                flex: 1, minHeight: compact ? 44 : 52, borderRadius: 16,
                alignItems: 'center', justifyContent: 'center',
                paddingHorizontal: 6,
                backgroundColor: selected ? C.primary : C.surfaceMuted,
                borderWidth: 1,
                borderColor: selected ? C.primary : C.border,
              }}>
              <Text style={{
                color: selected ? '#fff' : C.muted, fontWeight: '800',
                fontSize: compact ? 13 : 15, textAlign: 'center',
              }}>{translate(code as Locale, labelKey)}</Text>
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
