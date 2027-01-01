/**
 * Containment / Quarantine (Phase 2) — stack-route flow launched from
 * the rejection screen with machine/part/lot/inspection prefilled.
 * Backend RBAC + four-eyes are authoritative; pure helpers here are
 * unit-tested without an RN runtime.
 */
import { api } from './api';
import { fetchAllPages } from './pagination';

export type QuarantineStatus = 'HOLD' | 'PARTIAL_RELEASE' | 'RELEASED'
  | 'REWORKED' | 'SCRAPPED';

export interface QuarantineRecord {
  id: string; hold_tag_no: string; inspection_id: string | null;
  machine_id: string; machine_code: string | null;
  part_id: string; part_number: string | null;
  part_revision_id: string | null; revision_code: string | null;
  batch_lot: string; qty_initial: number; qty_remaining: number;
  qty_unit: string; status: QuarantineStatus; is_open: boolean;
  current_location: string; reason: string; held_by: string;
  held_by_name: string | null; age_hours: number | null;
  aging_over_24h: boolean; version: number; created_at: string;
  duplicate?: boolean;
}

export interface CreateHoldInput {
  client_event_id: string; inspection_id?: string | null;
  machine_id?: string | null; part_id?: string | null;
  part_revision_id?: string | null; batch_lot?: string | null;
  qty_initial: number; qty_unit: string;
  current_location: string; reason: string;
}

export function statusLabel(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'HOLD': return 'On hold';
    case 'PARTIAL_RELEASE': return 'Partially released';
    case 'RELEASED': return 'Released';
    case 'REWORKED': return 'Reworked';
    case 'SCRAPPED': return 'Scrapped';
    default: return status || 'Unknown';
  }
}

/**
 * KPI qty label for open holds. Quantities in different units
 * (PCS vs KG vs BIN) must never be summed into one number: a mixed
 * register shows the per-unit breakdown (or '—' when there are too
 * many units to fit), a single-unit register shows the sum + unit.
 */
export function containmentQtyLabel(
  holds: { qty_remaining: number; qty_unit: string }[] | null,
): string {
  if (!holds) return '—';
  const byUnit = new Map<string, number>();
  for (const h of holds) {
    const unit = (h.qty_unit || '').trim() || '—';
    byUnit.set(unit, (byUnit.get(unit) ?? 0)
      + (Number(h.qty_remaining) || 0));
  }
  const fmt = (n: number) => (Number.isInteger(n) ? String(n)
    : n.toFixed(2).replace(/\.?0+$/, ''));
  if (byUnit.size === 0) return '0';
  if (byUnit.size > 2) return '—';
  return [...byUnit.entries()]
    .map(([unit, n]) => `${fmt(n)} ${unit}`).join(' + ');
}

export function validateCreateHold(
  input: Partial<CreateHoldInput>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!input.inspection_id && !input.machine_id) {
    errors.machine_id = 'Machine is required';
  }
  if (!input.inspection_id && !input.part_id) {
    errors.part_id = 'Part is required';
  }
  if (!input.inspection_id && !(input.batch_lot ?? '').trim()) {
    errors.batch_lot = 'Batch / lot is required for traceability';
  }
  // Finite too: Infinity passes > 0, then JSON sends null.
  if (!(Number.isFinite(Number(input.qty_initial))
    && Number(input.qty_initial) > 0)) {
    errors.qty_initial = 'Quantity must be greater than zero';
  }
  if (!(input.current_location ?? '').trim()) {
    errors.current_location = 'Quarantine location is required';
  }
  if (!(input.reason ?? '').trim()) errors.reason = 'Reason is required';
  return errors;
}

/** Page-walked (summary from page 1): open holds past row 50 were
 * silently hidden — a quarantined lot must never vanish from the
 * register because the plant had >50 holds. */
export const fetchOpenHolds = async (machineId?: string): Promise<{
  data: QuarantineRecord[]; summary: { open_holds: number };
}> => {
  let summary = { open_holds: 0 };
  const data = await fetchAllPages<QuarantineRecord>(
    async (page, pageSize) => {
      const res = await api<{
        data: QuarantineRecord[]; total?: number;
        summary: { open_holds: number };
      }>(`/containment?status=HOLD,PARTIAL_RELEASE`
        + `&page=${page}&page_size=${pageSize}${
          machineId
            ? `&machine_id=${encodeURIComponent(machineId)}` : ''}`);
      if (page === 1 && res.summary) summary = res.summary;
      return res;
    });
  return { data, summary };
};

export const createHold = (input: CreateHoldInput) =>
  api<QuarantineRecord>('/containment', { method: 'POST', body: input });

// Move requires client_event_id (stable per form instance so a
// retry replays) + expected_version — backend 422s without either.
export const moveHold = (id: string, toLocation: string,
  remarks: string | undefined, expectedVersion: number,
  clientEventId: string) =>
  api<QuarantineRecord>(`/containment/${id}/move`, {
    method: 'POST',
    body: { to_location: toLocation,
      remarks: remarks?.trim() || null,
      client_event_id: clientEventId,
      expected_version: expectedVersion },
  });
