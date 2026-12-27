/** Display-only checkpoint label parser (Detail checkpoints polish).
 * Raw API labels repeat the code and carry the honest unapproved
 * marker, e.g. code "CP-01" + label "DEMO Checkpoint CP-01
 * [UNAPPROVED]" rendered as "CP-01 — DEMO Checkpoint CP-01
 * [UNAPPROVED]". This strips the duplicate code + bracket tag for
 * display and surfaces isUnapproved so the UI can show a calm
 * "Criteria unapproved" micro-note instead. Server data is never
 * mutated; unapproved criteria status is never hidden. */
export interface CheckpointRowLabel {
  code: string;
  title: string;
  isUnapproved: boolean;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function formatCheckpointRow(code: string, rawLabel: string): CheckpointRowLabel {
  const cleanCode = (code || '').trim();
  const raw = rawLabel || '';
  const isUnapproved = /\[UNAPPROVED\]/i.test(raw);
  // Fallback title: raw label minus the bracket tag only.
  const fallback = raw.replace(/\s*\[UNAPPROVED\]\s*/gi, ' ').replace(/\s+/g, ' ').trim();
  let title = fallback;
  if (cleanCode) {
    const c = escapeRegExp(cleanCode);
    title = title
      // Leading "CP-01 —" / "CP-01 -" / "CP-01 ·" prefix.
      .replace(new RegExp(`^${c}\\s*[—–\\-·:]\\s*`, 'i'), '')
      // Trailing "- CP-01" / "· CP-01" suffix.
      .replace(new RegExp(`\\s*[—–\\-·:]\\s*${c}$`, 'i'), '')
      // Any remaining standalone duplicate code occurrence.
      .replace(new RegExp(`\\s*\\b${c}\\b\\s*`, 'gi'), ' ')
      .replace(/\s+/g, ' ')
      .replace(/^[\s—–\-·:]+|[\s—–\-·:]+$/g, '')
      .trim();
  }
  if (!title) title = fallback || cleanCode;
  return { code: cleanCode, title, isUnapproved };
}
