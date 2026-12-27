/** Offline bundled fonts (zero CDN): Inter UI, JetBrains Mono
 * numerals/IDs, Noto Sans Devanagari Hindi/Marathi. TTFs in
 * mobile/assets/fonts (OFL, licenses alongside), loaded with
 * expo-font NON-BLOCKING — first paint uses the system sans and
 * swaps when ready; a load failure never blocks or crashes the app.
 * Each weight is its own family (Android does not synthesize
 * fontWeight reliably for custom families). */
import * as Font from 'expo-font';

export const FONT_FAMILIES = {
  inter400: 'Inter_400Regular',
  inter500: 'Inter_500Medium',
  inter600: 'Inter_600SemiBold',
  inter700: 'Inter_700Bold',
  inter800: 'Inter_800ExtraBold',
  mono400: 'JetBrainsMono_400Regular',
  mono600: 'JetBrainsMono_600SemiBold',
  mono700: 'JetBrainsMono_700Bold',
  devanagari400: 'NotoSansDevanagari_400Regular',
  devanagari600: 'NotoSansDevanagari_600SemiBold',
  devanagari700: 'NotoSansDevanagari_700Bold',
} as const;

let started = false;
/** Fire-and-forget; safe to call once from the root layout. */
export function loadBundledFonts(): void {
  if (started) return;
  started = true;
  Font.loadAsync({
    Inter_400Regular: require('../../assets/fonts/Inter_400Regular.ttf'),
    Inter_500Medium: require('../../assets/fonts/Inter_500Medium.ttf'),
    Inter_600SemiBold: require('../../assets/fonts/Inter_600SemiBold.ttf'),
    Inter_700Bold: require('../../assets/fonts/Inter_700Bold.ttf'),
    Inter_800ExtraBold: require('../../assets/fonts/Inter_800ExtraBold.ttf'),
    JetBrainsMono_400Regular: require('../../assets/fonts/JetBrainsMono_400Regular.ttf'),
    JetBrainsMono_600SemiBold: require('../../assets/fonts/JetBrainsMono_600SemiBold.ttf'),
    JetBrainsMono_700Bold: require('../../assets/fonts/JetBrainsMono_700Bold.ttf'),
    NotoSansDevanagari_400Regular: require('../../assets/fonts/NotoSansDevanagari_400Regular.ttf'),
    NotoSansDevanagari_600SemiBold: require('../../assets/fonts/NotoSansDevanagari_600SemiBold.ttf'),
    NotoSansDevanagari_700Bold: require('../../assets/fonts/NotoSansDevanagari_700Bold.ttf'),
  }).catch(() => { /* system sans fallback stays; never block UI */ });
}
