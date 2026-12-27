import { C } from '../theme';

/** Surface-grade colours. A = green, B = amber, C = red #FF3B30.
 * Colour is never the only signal: the grade letter is always shown as
 * text, and grade never auto-decides approval. GRADE_COLORS.C is the
 * exact spec red for dots/fills/borders; small text on dark uses the
 * AA ngDark variant (GRADE_COLORS_ON_DARK.C), small text on white uses
 * a darker red in the pill itself. */
export const GRADE_COLORS: Record<string, string> = {
  A: C.okDark,
  B: C.amberDark,
  C: '#FF3B30',
};
export const GRADE_COLORS_ON_DARK: Record<string, string> = {
  A: C.okDark,
  B: C.amberDark,
  C: C.ngDark, // AA text variant of #FF3B30 on charcoal
};
export const GRADE_TINTS: Record<string, string> = {
  A: C.okBg,
  B: C.amberBg,
  C: C.ngBg,
};
export function gradeColor(code?: string | null): string {
  return GRADE_COLORS[(code || '').toUpperCase()] ?? C.muted;
}
export function gradeTint(code?: string | null): string {
  return GRADE_TINTS[(code || '').toUpperCase()] ?? C.surfaceMuted;
}
