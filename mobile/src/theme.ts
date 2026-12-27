/**
 * iOS Liquid Precision — design tokens.
 * Soft blue-grey ground (#F4F6FB), white cards (radius 22) with a hairline
 * (#E5E9F2) and a diffuse shadow, iOS blue primary (#0A66FF).
 * Dark navy is reserved for hero moments (splash / login / home header / success).
 * Token names are stable: screens inherit the palette through these names.
 *
 * AA notes (small text needs >= 4.5:1):
 * - primary #0A66FF is 4.82:1 on white (fills, icons, white-on-primary text)
 *   but 4.46:1 on the #F4F6FB ground, so small primary *text* on the ground
 *   or on a tint uses primaryDeep #0856D6 (5.86:1 on ground, 5.59:1 on tint).
 * - muted #5A6577 is 5.89:1 on white / 5.45:1 on ground; faint #5F6B7D is
 *   5.40:1 on white / 5.00:1 on ground.
 * - Status pills pair a soft tint with a dark AA text variant (see
 *   statusBg / statusTextColor); the bright status colour is dot/icon only.
 */
export const C = {
  // Surfaces
  ink: '#F4F6FB', // app background (legacy name)
  ink2: '#EEF1F8', // subtle fill (legacy name)
  bg: '#F4F6FB',
  card: '#FFFFFF',
  card2: '#E8EBF1', // segmented track / placeholder fill
  surfaceMuted: '#EEF1F6',
  border: '#E5E9F2', // hairline
  // Text
  text: '#0A1B33',
  muted: '#5A6577',
  faint: '#5F6B7D', // AA on white (5.40) + bg (5.00)
  white: '#FFFFFF',
  // Brand
  primary: '#0A66FF',
  primaryDeep: '#0856D6', // AA small-text variant on bg/tints
  primaryTint: '#EAF1FF',
  indigo: '#0A66FF', // legacy alias → iOS blue
  violet: '#0856D6', // legacy alias → gradient end (no purple)
  cyan: '#0284C7', // legacy alias → sky accent
  sky: '#0284C7',
  teal: '#007A66', // AA icon/text on #E6F7F3 tint (4.77)
  // Hero (dark navy moments only)
  heroFrom: '#07182E',
  heroTo: '#0B3B7A',
  // Status — bright = dot/icon, Dark = AA pill text, Bg = soft tint
  ok: '#079455',
  okDark: '#05603A', // 6.75 on okBg
  okBg: '#E6F4EA',
  ng: '#E5484D',
  ngDark: '#B42318', // 5.75 on ngBg
  ngBg: '#FDECEA',
  amber: '#DC8A03',
  amberDark: '#B54708', // 4.95 on amberBg
  amberBg: '#FFF3DF',
  orange: '#DC6803',
  orangeDark: '#9A4A00', // 5.61 on orangeBg; orange is large-text only
  orangeBg: '#FFF0E2',
  slate: '#5A6577',
  slateBg: '#EEF1F6', // muted text on it: 5.21
};
export const GRAD = ['#0A66FF', '#0856D6'] as const; // white text AA at both ends (4.82 / 6.34)
export const GRAD_HERO = ['#07182E', '#0B3B7A'] as const;
export const GRAD_DANGER = ['#D92D20', '#E5484D'] as const;
export const R = { card: 22, ctrl: 16, pill: 999 };
export const S = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
/** Soft, diffuse shadow for white cards on the light ground (iOS-like). */
export const SHADOW = {
  shadowColor: '#0A1B33',
  shadowOpacity: 0.06,
  shadowRadius: 20,
  shadowOffset: { width: 0, height: 6 },
  elevation: 2,
} as const;
/** Bright status colour — dots and icons only, never small text. */
export function statusColor(status?: string | null): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.ok;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ng;
    case 'UNDER_REVIEW': return C.amber;
    case 'DRAFT': return C.primary;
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
    case 'DRAFT': return C.primaryDeep;
    default: return C.muted;
  }
}
/** Soft tint behind a status pill — pairs with statusTextColor at AA. */
export function statusBg(status?: string | null): string {
  switch ((status || '').trim().toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okBg;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngBg;
    case 'UNDER_REVIEW': return C.amberBg;
    case 'QUEUED': case 'PENDING_SYNC': return C.orangeBg;
    case 'DRAFT': return C.primaryTint;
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
