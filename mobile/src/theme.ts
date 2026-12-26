/**
 * Precision Industrial Light — design tokens.
 * Light-first body (#EDF1F7), white cards, ink text, royal-blue primary.
 * Dark navy is reserved for hero moments (splash / login / home header / success).
 * Token names are stable: screens inherit the palette through these names.
 */
export const C = {
  // Surfaces
  ink: '#EDF1F7', // app background (legacy name)
  ink2: '#EEF3FA', // subtle fill (legacy name)
  bg: '#EDF1F7',
  card: '#FFFFFF',
  card2: '#E6EDF7', // track / placeholder fill
  surfaceMuted: '#F4F7FC',
  border: '#D9E2EE', // hairline
  // Text
  text: '#0A1B33',
  muted: '#54677F',
  faint: '#5B6B82', // AA on white (5.43) + bg (4.79); was #7C8DA6 (3.38, fail)
  white: '#FFFFFF',
  // Brand
  primary: '#0B5CE6',
  primaryDeep: '#0848B8',
  indigo: '#0B5CE6', // legacy alias → royal blue
  violet: '#0096C7', // legacy alias → gradient end (no purple)
  cyan: '#0284C7', // legacy alias → sky accent
  sky: '#0284C7',
  teal: '#007A66', // AA icon/text on #E6F7F3 tint (4.77); was #00A88F (2.71)
  // Hero (dark navy moments only)
  heroFrom: '#07182E',
  heroTo: '#0B3B7A',
  // Status
  ok: '#079455',
  okDark: '#05603A',
  okBg: '#ECFDF3',
  ng: '#E5484D',
  ngDark: '#B42318',
  ngBg: '#FEF3F2',
  amber: '#DC8A03',
  amberDark: '#B54708',
  amberBg: '#FFFAEB',
  orange: '#DC6803',
  orangeDark: '#9A4A00', // AA text variant (6.26 on white); orange is large-text only
  slate: '#54677F',
};
export const GRAD = ['#0B5CE6', '#0070B8'] as const; // white text AA at both ends (5.69 / 5.24); #0096C7 was 3.39
export const GRAD_HERO = ['#07182E', '#0B3B7A'] as const;
export const GRAD_DANGER = ['#D92D20', '#E5484D'] as const;
export const R = { card: 20, ctrl: 16, pill: 999 };
export const S = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
/** Soft layered shadow for white cards on the light background. */
export const SHADOW = {
  shadowColor: '#0A1B33',
  shadowOpacity: 0.07,
  shadowRadius: 16,
  shadowOffset: { width: 0, height: 4 },
  elevation: 2,
} as const;
export function statusColor(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.ok;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ng;
    case 'UNDER_REVIEW': return C.amber;
    case 'DRAFT': return C.sky;
    case 'QUEUED': case 'PENDING_SYNC': return C.orange;
    default: return C.slate;
  }
}
/** AA-safe text variant of the status colour (for small pill text on tint). */
export function statusTextColor(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'APPROVED': case 'OK': case 'VALID': return C.okDark;
    case 'REJECTED': case 'NG': case 'INVALID': case 'FAILED': case 'CONFLICT': return C.ngDark;
    case 'UNDER_REVIEW': case 'QUEUED': case 'PENDING_SYNC': return C.amberDark;
    case 'DRAFT': return '#026AA2';
    default: return C.muted;
  }
}
export function statusLabel(status?: string | null): string {
  const s = (status || 'UNKNOWN').toUpperCase();
  return s.replace(/_/g, ' ');
}
