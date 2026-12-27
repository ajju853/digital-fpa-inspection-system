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
export const C = {
  // Surfaces
  ink: '#121412', // obsidian canvas (legacy name)
  ink2: '#1E201E', // charcoal fill (legacy name)
  bg: '#121412', // obsidian canvas
  card: '#1E201E', // charcoal list card
  card2: '#2A2D2A', // segmented track / placeholder fill
  surfaceMuted: '#262A26', // raised charcoal / divider fill
  border: '#2E332E', // hairline on dark
  // Semantic aliases (new design names, same values)
  obsidian: '#121412',
  charcoal: '#1E201E',
  lime: '#DCFF00',
  nested: '#FFFFFF', // pure-white nested card inside a lime hero
  onNested: '#121412', // text on a white nested card
  onPrimary: '#121412', // text/icons on lime — black only
  // Text (on obsidian / charcoal)
  text: '#FFFFFF',
  muted: '#B4BCB4',
  faint: '#A8B0A8', // AA floor on black: 8.3 on bg, 7.4 on card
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
  slate: '#A8B0A8',
  slateBg: '#262A26', // muted text on it: 7.0
};
export const GRAD = ['#DCFF00', '#C8F000'] as const; // black text AA at both ends (16.2 / 14.4)
export const GRAD_HERO = ['#DCFF00', '#C8F000'] as const; // lime hero — black text only
export const GRAD_DANGER = ['#FF3B30', '#FF5A4E'] as const; // black text AA at both ends (5.2 / 6.2)
/** Hero containers 28–39, nested cards 18–28, controls/orbs fully round. */
export const R = { hero: 32, card: 24, ctrl: 18, pill: 999 };
export const S = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
/** Deep soft shadow for charcoal cards floating on the obsidian canvas. */
export const SHADOW = {
  shadowColor: '#000000',
  shadowOpacity: 0.35,
  shadowRadius: 20,
  shadowOffset: { width: 0, height: 8 },
  elevation: 4,
} as const;
/** Spec status colour — dots, icons and large fills, never small text. */
export function statusColor(status?: string | null): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.ok;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ng;
    case 'UNDER_REVIEW': return C.amber;
    case 'DRAFT': return C.slate; // neutral grey — never lime/amber
    case 'QUEUED': case 'PENDING_SYNC': return C.orange;
    default: return C.slate;
  }
}
/** AA-safe text variant of the status colour (small pill text on its tint). */
export function statusTextColor(status?: string | null): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okDark;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngDark;
    case 'UNDER_REVIEW': return C.amberDark;
    case 'QUEUED': case 'PENDING_SYNC': return C.orangeDark;
    case 'DRAFT': return C.muted; // neutral grey text
    default: return C.muted;
  }
}
/** Dark tint behind a status pill — pairs with statusTextColor at AA. */
export function statusBg(status?: string | null): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okBg;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngBg;
    case 'UNDER_REVIEW': return C.amberBg;
    case 'QUEUED': case 'PENDING_SYNC': return C.orangeBg;
    case 'DRAFT': return C.slateBg; // neutral grey tint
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
    case 'QUEUED': case 'PENDING_SYNC': return 'Queued';
    case 'OK': return 'OK';
    case 'NG': return 'NG';
    default:
      return s.toLowerCase().split(/[_\s]+/).filter(Boolean)
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
  }
}
