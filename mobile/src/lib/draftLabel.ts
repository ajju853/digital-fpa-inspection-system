/** Human label for a draft/inspection in lists — machine + part, never a raw UUID. */
type DraftLike = {
  machine?: { name?: string; code?: string } | null; machine_name?: string;
  part?: { part_number?: string; name?: string } | null; part_number?: string;
};
/** Strip raw plant placeholder noise for display only — never mutate server data. */
export function cleanMachineName(name?: string | null): string {
  return (name || '').replace(/\s*\[PLANT TO CONFIRM NAME\]\s*/gi, ' ').replace(/\s+/g, ' ').trim();
}
export function draftLabel(d: DraftLike, compact = false): string {
  if (compact) return compactDraftLabel(d);
  const machine = cleanMachineName(d.machine?.name || d.machine_name) || 'Machine TBD';
  const part = d.part?.part_number || d.part_number || 'Part TBD';
  return `${machine} · ${part}`;
}
/** Compact list title: machine code (or cleaned name) + part, e.g. ASM-01 · DEMO-PN-0006. */
export function compactDraftLabel(d: DraftLike): string {
  const machine = d.machine?.code || cleanMachineName(d.machine?.name || d.machine_name) || 'Machine TBD';
  const part = d.part?.part_number || d.part_number || 'Part TBD';
  return `${machine} · ${part}`;
}
