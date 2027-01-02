/**
 * Obsidian & Acid-Lime — design tokens.
 * Canvas Obsidian #121412, hero/primary Acid-Lime #DCFF00 (black text
 * ONLY on lime), Pure White #FFFFFF nested cards (black text), Charcoal
 * #1E201E list cards & pills. Safety semantics are never lime: OK/Pass
 * #16A34A, NG/Reject #FF3B30, In Review amber #FBBF24.
 * Token names are stable: screens inherit the palette through these names.
 *
 * AA notes (small text needs >= 4.5:1):
 * - Black on lime is 16.2:1; white on lime is 1.1:1 — never put white
 *   text/icons on a lime fill. Use C.onPrimary (obsidian) there.
 * - muted #B4BCB4 is 8.4:1 on charcoal / 9.5:1 on obsidian; faint
 *   #A8B0A8 is 7.4:1 on charcoal / 8.3:1 on obsidian (the floor for
 *   muted text on black).
 * - Status pills pair a dark tint with a bright AA text variant (see
 *   statusBg / statusTextColor); the spec status colour is dot/icon and
 *   large fills. On a white nested card use obsidian text or the spec
 *   colour for large text/icons only.
 * - primaryDeep is lime *text* on dark surfaces (14.3:1 on charcoal);
 *   it is not a fill for white text.
 */
export const OBSIDIAN = {
  // Surfaces
  ink: '#121412', // obsidian canvas (legacy name)
  ink2: '#1E201E', // charcoal fill (legacy name)
  bg: '#121412', // obsidian canvas
  card: '#1E201E', // charcoal list card
  card2: '#2A2D2A', // segmented track / placeholder fill
  surfaceMuted: '#262A26', // raised charcoal / divider fill
  border: '#2E332E', // hairline on dark
  hairline: 'rgba(255,255,255,0.12)', // v2 crisp secondary outline
  neutralIcon: '#A6ABA6', // v2 secondary/generic list icons — never lime
  canvasAlt: '#161816', // v2 raised canvas step (avoid #000 halation)
  cardAlt: '#1C1F1C', // v2 card step within #1C1F1C-#1E211E
  onNestedMuted: '#4A4F4A', // v2 subtitle on white nested cards (AA)
  // Semantic aliases (new design names, same values)
  obsidian: '#121412',
  charcoal: '#1E201E',
  lime: '#DCFF00',
  nested: '#FFFFFF', // pure-white nested card inside a lime hero
  onNested: '#121412', // text on a white nested card
  onPrimary: '#121412', // text/icons on lime — black only
  // Text (on obsidian / charcoal)
  text: '#FFFFFF',
  muted: '#B0B5B0', // v2 AA muted on dark
  faint: '#A6ABA6', // v2 neutral secondary (icons/timestamps)
  white: '#FFFFFF',
  // Brand
  primary: '#DCFF00', // acid-lime hero/primary fill — black text only
  primaryDeep: '#DCFF00', // lime text/icon on dark (AA); never white-on-this
  primaryTint: '#23261A', // dark lime-tinted charcoal behind lime text/icons
  indigo: '#DCFF00', // legacy alias → acid-lime
  violet: '#C8F000', // legacy alias → gradient end (no purple)
  cyan: '#38BDF8', // legacy alias → sky accent (AA text on dark)
  sky: '#38BDF8',
  teal: '#2DD4BF', // AA icon/text on charcoal and obsidian
  // Hero (acid-lime moments: splash / login / home header / success)
  heroFrom: '#DCFF00',
  heroTo: '#C8F000',
  // Status — spec colour = dot/icon/fill, Dark = AA pill text on dark
  // tint, Bg = dark tint. (Legacy "Dark" names now hold the bright
  // variant because the canvas is dark.)
  ok: '#16A34A',
  okDark: '#4ADE80', // 8.8 on okBg, 9.4 on card
  okBg: '#0E2A18',
  ng: '#FF3B30',
  ngDark: '#FF7A70', // 6.9 on ngBg, 6.5 on card
  ngBg: '#2A1210',
  amber: '#FBBF24',
  amberDark: '#FBBF24', // 9.5 on amberBg, 9.8 on card
  amberBg: '#2A2108',
  orange: '#FB923C',
  orangeDark: '#FB923C', // 7.4 on orangeBg; distinct from amber + NG red
  orangeBg: '#2A1A08',
  slate: '#A6ABA6',
  slateBg: '#262A26', // muted text on it: 7.0
  accentText: '#DCFF00', tabBarBg: 'rgba(30,32,30,0.92)',
  inputBg: '#161816', overlayBg: 'rgba(0,0,0,0.6)',
  onNg: '#121412', // text on ng fill: black on #FF3B30 = 5.2:1
};
/** Live palette: ThemeProvider mutates these values on mode change and
 * re-renders the tree, so every inline style reading C.* follows. */
export const C: Record<keyof typeof OBSIDIAN, string> = { ...OBSIDIAN };
export const GRAD = ['#DCFF00', '#C8F000'] as const; // black text AA at both ends (16.2 / 14.4)
export const GRAD_HERO = ['#DCFF00', '#C8F000'] as const; // lime hero — black text only
export const GRAD_DANGER = ['#FF3B30', '#FF5A4E'] as const; // black text AA at both ends (5.2 / 6.2)
/** Hero containers 28–39, nested cards 18–28, controls/orbs fully round. */
export const R = { hero: 32, card: 24, ctrl: 18, pill: 999 };
export const S = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
/** Deep soft shadow for charcoal cards floating on the obsidian canvas. */
export const SHADOW = {
  shadowColor: '#000000',
  shadowOpacity: 0.22,
  shadowRadius: 6,
  shadowOffset: { width: 0, height: 2 },
  elevation: 2,
} as const;
/** Spec status colour — dots, icons and large fills, never small text. */
export function paletteFor(mode?: ThemeMode) { return mode === 'daylight' ? DAYLIGHT : OBSIDIAN; }
export function statusColor(status?: string | null, mode?: ThemeMode): string { const C = paletteFor(mode);
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.ok;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ng;
    case 'UNDER_REVIEW': case 'PENDING': case 'SUBMITTED': return C.amber;
    case 'LINE_CLEARED': return C.amber; // in-progress: line clear, setup still open — never grey/green
    case 'DRAFT': case 'NOT_CHECKED': return C.slate; // neutral grey — never lime/amber
    case 'QUEUED': case 'PENDING_SYNC': return C.orange;
    default: return C.slate;
  }
}
/** AA-safe text variant of the status colour (small pill text on its tint). */
export function statusTextColor(status?: string | null, mode?: ThemeMode): string { const C = paletteFor(mode);
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okDark;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngDark;
    case 'UNDER_REVIEW': case 'PENDING': case 'SUBMITTED': case 'LINE_CLEARED': return C.amberDark;
    case 'QUEUED': case 'PENDING_SYNC': return C.orangeDark;
    case 'DRAFT': case 'NOT_CHECKED': return C.muted; // neutral grey text
    default: return C.muted;
  }
}
/** Dark tint behind a status pill — pairs with statusTextColor at AA. */
export function statusBg(status?: string | null, mode?: ThemeMode): string { const C = paletteFor(mode);
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okBg;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngBg;
    case 'UNDER_REVIEW': case 'PENDING': case 'SUBMITTED': case 'LINE_CLEARED': return C.amberBg;
    case 'QUEUED': case 'PENDING_SYNC': return C.orangeBg;
    case 'DRAFT': case 'NOT_CHECKED': return C.slateBg; // neutral grey tint
    default: return C.slateBg;
  }
}
/**
 * Human status label, Title Case — never raw SCREAMING_SNAKE in the UI.
 * UNDER_REVIEW reads "In Review"; the offline queue states read "Queued"
 * (the "not approved until server confirms" caveat lives in the banner /
 * detail copy, not in this short pill label).
 */
export function statusLabel(status?: string | null): string {
  const s = (status || '').trim().toUpperCase();
  if (!s) return 'Unknown';
  switch (s) {
    case 'UNDER_REVIEW': return 'In Review';
    case 'LINE_CLEARED': return 'Line clear · open';
    case 'QUEUED': case 'PENDING_SYNC': return 'Queued';
    case 'OK': return 'OK';
    case 'NG': return 'NG';
    case 'NOT_CHECKED': return 'Not checked';
    default:
      return s.toLowerCase().split(/[_\s]+/).filter(Boolean)
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
  }
}

/** Font system: Inter UI / JetBrains Mono numerals / Noto Sans
 * Devanagari, TTFs bundled in assets/fonts and loaded non-blocking
 * via expo-font (src/lib/fonts.ts). Zero CDN, offline-safe. Each
 * weight is its own family name (Android custom-font weights).
 *
 * Inter has ZERO Devanagari glyphs, so hi/mr must not render through
 * it (that silently fell back to whatever system font the device
 * happened to ship, and the bundled Noto was never used). FONT is a
 * live object like C: applyLocaleFonts() swaps every UI weight to
 * the bundled Noto Sans Devanagari for hi/mr (its TTF also carries
 * Latin, so mixed IDs/labels stay in one family) and back to Inter
 * for en. Screens must read FONT.* — never a literal family name —
 * so the swap reaches every Text on the next render. Mono stays
 * JetBrains (IDs/barcodes are Latin/digits in every locale). */
export const FONT_EN = {
  heading: 'Inter_700Bold',
  body: 'Inter_400Regular',
  medium: 'Inter_500Medium',
  semibold: 'Inter_600SemiBold',
  extrabold: 'Inter_800ExtraBold',
  mono: 'JetBrainsMono_400Regular',
  monoSemibold: 'JetBrainsMono_600SemiBold',
  devanagari: 'NotoSansDevanagari_400Regular',
  devanagariSemibold: 'NotoSansDevanagari_600SemiBold',
} as const;
/** Noto ships 400/600/700 here: 500→400, 800→700 (nearest bundled). */
export const FONT_DEVANAGARI: Record<keyof typeof FONT_EN, string> = {
  heading: 'NotoSansDevanagari_700Bold',
  body: 'NotoSansDevanagari_400Regular',
  medium: 'NotoSansDevanagari_400Regular',
  semibold: 'NotoSansDevanagari_600SemiBold',
  extrabold: 'NotoSansDevanagari_700Bold',
  mono: 'JetBrainsMono_400Regular',
  monoSemibold: 'JetBrainsMono_600SemiBold',
  devanagari: 'NotoSansDevanagari_400Regular',
  devanagariSemibold: 'NotoSansDevanagari_600SemiBold',
};
export const FONT: Record<keyof typeof FONT_EN, string> = { ...FONT_EN };
export type FontLocale = 'en' | 'hi' | 'mr';
let activeFontLocale: FontLocale = 'en';
export function getActiveFontLocale(): FontLocale { return activeFontLocale; }
/** Swap the live FONT families in place (called by AppProvider on
 * hydration + every setLang, before the re-render it triggers). */
export function applyLocaleFonts(locale: string | null | undefined): void {
  activeFontLocale = locale === 'hi' || locale === 'mr' ? locale : 'en';
  Object.assign(FONT, activeFontLocale === 'en' ? FONT_EN : FONT_DEVANAGARI);
}
/** Tabular numerals for IDs/counts/metrics (pair with FONT.mono). */
export const TABULAR = { fontVariant: ['tabular-nums'] } as const;

/** Daylight palette — every OBSIDIAN key, AA on light surfaces.
 * #DCFF00 is fill-only (black text); accentText/primaryDeep are dark
 * olive/obsidian so lime is never text on white. Status text darkened
 * to match web daylight (OK #15803D, NG #B4232A, amber #B45309). */
export const DAYLIGHT: Record<keyof typeof OBSIDIAN, string> = {
  ink: '#F4F6F2', ink2: '#FFFFFF', bg: '#F4F6F2', card: '#FFFFFF',
  card2: '#E9ECE7', surfaceMuted: '#EEF1EC', border: '#D5DAD3',
  hairline: 'rgba(18,20,18,0.14)', neutralIcon: '#525852',
  canvasAlt: '#EEF1EC', cardAlt: '#FFFFFF', onNestedMuted: '#4A4F4A',
  obsidian: '#121412', charcoal: '#FFFFFF', lime: '#DCFF00',
  nested: '#FFFFFF', onNested: '#121412', onPrimary: '#121412',
  text: '#121412', muted: '#4A4F4A', faint: '#5A605A', white: '#FFFFFF',
  primary: '#DCFF00', primaryDeep: '#3F6212', primaryTint: '#EEF6D8',
  indigo: '#3F6212', violet: '#3F6212', cyan: '#0369A1', sky: '#0369A1',
  teal: '#0F766E', heroFrom: '#DCFF00', heroTo: '#C8F000',
  ok: '#16A34A', okDark: '#15803D', okBg: '#DCFCE7',
  ng: '#DC2626', ngDark: '#B4232A', ngBg: '#FEE4E2', // ngDark AA on ngBg (5.4) + canvas; #D92D20 was 4.0/4.4
  amber: '#D97706', amberDark: '#B45309', amberBg: '#FEF3C7',
  orange: '#EA580C', orangeDark: '#C2410C', orangeBg: '#FFEDD5',
  slate: '#4A4F4A', slateBg: '#E6EAE4',
  accentText: '#121412', tabBarBg: 'rgba(255,255,255,0.96)',
  inputBg: '#FFFFFF', overlayBg: 'rgba(18,20,18,0.45)',
  onNg: '#FFFFFF', // white on daylight ng #DC2626 = 4.8:1 (black = 3.9)
};
export type ThemeMode = 'obsidian' | 'daylight';
export function parseThemeMode(v: string | null | undefined): ThemeMode {
  return v === 'daylight' ? 'daylight' : 'obsidian';
}
export function resolveTheme(mode: ThemeMode) {
  return mode === 'daylight' ? DAYLIGHT : OBSIDIAN;
}
let activeMode: ThemeMode = 'obsidian';
export function getActiveThemeMode(): ThemeMode { return activeMode; }
/** Swap the live C palette in place (called by ThemeProvider). */
export function applyThemeMode(mode: ThemeMode): void {
  activeMode = mode;
  Object.assign(C, resolveTheme(mode));
}
