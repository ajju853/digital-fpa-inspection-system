/**
 * Display helpers for the part picker. Display only — never mutates
 * server data, and unapproved demo parts stay honestly flagged.
 */

/**
 * Revision label without the "Rev Rev A" duplicate: backend
 * revision_code may already carry the "Rev " prefix ("Rev A") or be a
 * bare code ("A"). Both render as one crisp "Rev A".
 */
export function formatRevisionLabel(code?: string | null): string {
  const c = (code ?? '').trim();
  if (!c) return '';
  return /^rev\b/i.test(c) ? c : `Rev ${c}`;
}

/**
 * Clean part display name: strip the raw
 * "[UNAPPROVED - synthetic demo data]" bracket tag into a flag so the
 * screen can show a calm amber "Unapproved" chip instead of repeating
 * bracket noise on every row.
 */
export function cleanPartDisplayName(name?: string | null): { name: string; isUnapproved: boolean } {
  const raw = name ?? '';
  const isUnapproved = /\[UNAPPROVED[^\]]*\]/i.test(raw);
  const cleaned = raw.replace(/\s*\[UNAPPROVED[^\]]*\]\s*/gi, ' ').replace(/\s+/g, ' ').trim();
  return { name: cleaned || raw.trim(), isUnapproved };
}
