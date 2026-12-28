import { C } from '../theme';

/** Surface-grade colours. A = green, B = amber, C = red #FF3B30.
 * Colour is never the only signal: the grade letter is always shown as
 * text, and grade never auto-decides approval. GRADE_COLORS.C is the
 * exact spec red for dots/fills/borders; small text on dark uses the
 * AA ngDark variant (GRADE_COLORS_ON_DARK.C), small text on white uses
 * a darker red in the pill itself.
 *
 * A/B/tints are getters over the live C palette: plain values captured
 * at import time froze the Obsidian variants (#4ADE80/#FBBF24), which
 * are ~1.6:1 on Daylight white cards. Getters re-read C on every
 * access, so a Daylight flip reaches grade letters/pills. */
export const GRADE_COLORS: Record<string, string> = {
  get A() { return C.okDark; },
  get B() { return C.amberDark; },
  C: '#FF3B30',
};
export const GRADE_COLORS_ON_DARK: Record<string, string> = {
  get A() { return C.okDark; },
  get B() { return C.amberDark; },
  get C() { return C.ngDark; }, // AA text variant of #FF3B30 on charcoal / daylight red on white
};
export const GRADE_TINTS: Record<string, string> = {
  get A() { return C.okBg; },
  get B() { return C.amberBg; },
  get C() { return C.ngBg; },
};
export function gradeColor(code?: string | null): string {
  return GRADE_COLORS[(code || '').toUpperCase()] ?? C.muted;
}
export function gradeTint(code?: string | null): string {
  return GRADE_TINTS[(code || '').toUpperCase()] ?? C.surfaceMuted;
}
