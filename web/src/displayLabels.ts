// Display-only label cleanup, mirroring mobile (src/lib/machines.ts,
// parts.ts, checkpointLabel.ts). Seed/master data carries honest raw
// markers — "[PLANT TO CONFIRM NAME]" on machines,
// "[UNAPPROVED - synthetic demo data]" on parts, "[UNAPPROVED]" on
// checkpoint labels — which must not leak as bracket noise into
// operational screens. The flags stay surfaced so the UI can show a
// calm "Name to confirm" / "Unapproved" tag instead: status is never
// hidden, server data is never mutated. The QE template editor
// (Templates.tsx) intentionally keeps the raw label for configuration
// and does not use these helpers.

/**
 * Machine display name without the "[PLANT TO CONFIRM NAME]"
 * placeholder. Never blank: falls back to `fallback` (callers pass the
 * machine code) or a neutral placeholder phrase.
 */
export function cleanMachineDisplayName(
  name?: string | null,
  fallback = 'Machine name to confirm',
): { name: string; needsConfirm: boolean } {
  const needsConfirm = /\[PLANT TO CONFIRM NAME\]/i.test(name ?? '');
  const cleaned = (name ?? '')
    .replace(/\s*\[PLANT TO CONFIRM NAME\]\s*/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return { name: cleaned || fallback, needsConfirm };
}

/**
 * Part display name without the "[UNAPPROVED - synthetic demo data]"
 * bracket tag. Never blank.
 */
export function cleanPartDisplayName(
  name?: string | null,
  fallback = '—',
): { name: string; isUnapproved: boolean } {
  const raw = name ?? '';
  const isUnapproved = /\[UNAPPROVED[^\]]*\]/i.test(raw);
  const cleaned = raw
    .replace(/\s*\[UNAPPROVED[^\]]*\]\s*/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return { name: cleaned || fallback, isUnapproved };
}

export interface CheckpointRowLabel {
  code: string;
  title: string;
  isUnapproved: boolean;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Checkpoint row label: strips the "[UNAPPROVED...]" tag and any
 * duplicate occurrence of the checkpoint code (the code is rendered
 * as its own tag), e.g. code "CP-01" + "DEMO Checkpoint CP-01
 * [UNAPPROVED]" -> title "DEMO Checkpoint", isUnapproved true.
 * Title is never blank (falls back to the code, then "Checkpoint").
 */
export function formatCheckpointRow(
  code?: string | null,
  rawLabel?: string | null,
): CheckpointRowLabel {
  const cleanCode = (code ?? '').trim();
  const raw = rawLabel ?? '';
  const isUnapproved = /\[UNAPPROVED[^\]]*\]/i.test(raw);
  const fallback = raw
    .replace(/\s*\[UNAPPROVED[^\]]*\]\s*/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  let title = fallback;
  if (cleanCode) {
    const c = escapeRegExp(cleanCode);
    title = title
      .replace(new RegExp(`^${c}\\s*[—–\\-·:]\\s*`, 'i'), '')
      .replace(new RegExp(`\\s*[—–\\-·:]\\s*${c}$`, 'i'), '')
      .replace(new RegExp(`\\s*\\b${c}\\b\\s*`, 'gi'), ' ')
      .replace(/\s+/g, ' ')
      .replace(/^[\s—–\-·:]+|[\s—–\-·:]+$/g, '')
      .trim();
  }
  if (!title) title = fallback || cleanCode || 'Checkpoint';
  return { code: cleanCode, title, isUnapproved };
}

/**
 * Revision label without the "Rev Rev A" duplicate: backend
 * revision_code may already carry the "Rev " prefix ("Rev A", the
 * seed value) or be a bare code ("A"). Both render as one "Rev A".
 * Empty/missing is safe and renders "—", never "Rev " or "Rev —".
 */
export function formatRevisionLabel(code?: string | null): string {
  const c = (code ?? '').trim();
  if (!c) return '—';
  return /^rev\b/i.test(c) ? c : `Rev ${c}`;
}
