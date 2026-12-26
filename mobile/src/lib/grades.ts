import { C } from '../theme';

/** Surface-grade colours. A = green, B = amber, C = violet — C must be
 * unmistakably distinct from B's amber at a glance. Colour is never the
 * only signal: the grade letter is always shown as text, and grade never
 * auto-decides approval. Text variants are AA on white. */
export const GRADE_COLORS: Record<string, string> = {
  A: C.okDark,
  B: C.amberDark,
  C: '#5925DC', // deep violet — distinct from amber B and red NG
};

export const GRADE_TINTS: Record<string, string> = {
  A: C.okBg,
  B: C.amberBg,
  C: '#F4F3FF',
};

export function gradeColor(code?: string | null): string {
  return GRADE_COLORS[(code || '').toUpperCase()] ?? C.muted;
}

export function gradeTint(code?: string | null): string {
  return GRADE_TINTS[(code || '').toUpperCase()] ?? C.surfaceMuted;
}
