/** Raw-text numeric field parsing (checkpoint measurement, IQC spec /
 * measured). The field must keep the user's raw text while typing:
 * deriving the displayed value from the parsed number eats the
 * decimal point ("12." -> 12, next digit makes 123 instead of 12.3)
 * and clears a leading "." / "-". Only a finite number is stored;
 * partial text ("", ".", "-", "12.") stores null / the finite prefix
 * value respectively, never Infinity/NaN (JSON would send null and
 * silently clear a server value). */
export function parseNumericText(text: string): number | null {
  const trimmed = (text ?? '').trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
}

/** Display text for a stored value when (re)entering a field. */
export function numericTextOf(value: number | null | undefined): string {
  return value != null && Number.isFinite(value) ? String(value) : '';
}
