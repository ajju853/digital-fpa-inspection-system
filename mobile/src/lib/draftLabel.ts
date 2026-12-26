/** Human label for a draft/inspection in lists — machine + part, never a raw UUID. */
export function draftLabel(d: {
  machine?: { name?: string; code?: string } | null; machine_name?: string;
  part?: { part_number?: string; name?: string } | null; part_number?: string;
}): string {
  const machine = d.machine?.name || d.machine_name || 'Machine TBD';
  const part = d.part?.part_number || d.part_number || 'Part TBD';
  return `${machine} · ${part}`;
}
