import { api, apiBlob, qs } from './api';

// Containment / Quarantine (Phase 2, backend /containment).
// Backend RBAC + four-eyes are authoritative; helpers here are pure
// presentation/validation mirrors for unit tests.

export type QuarantineStatus = 'HOLD' | 'PARTIAL_RELEASE' | 'RELEASED'
  | 'REWORKED' | 'SCRAPPED';
export type Disposition = 'RELEASE' | 'PARTIAL_RELEASE' | 'REWORK' | 'SCRAP';

export interface QuarantineMovement {
  id: string; quarantine_id: string; movement_type: string;
  qty_delta: number; qty_after: number;
  from_location: string | null; to_location: string | null;
  remarks: string | null; performed_by: string;
  performed_by_name: string | null; created_at: string;
}

export interface QuarantineRecord {
  id: string; hold_tag_no: string; inspection_id: string | null;
  inspection_number: string | null; ncr_id: string | null;
  machine_id: string; machine_code: string | null;
  machine_name: string | null; area_id: string; area_code: string | null;
  part_id: string; part_number: string | null;
  part_revision_id: string | null; revision_code: string | null;
  batch_lot: string; material_lot: string | null;
  supplier_lot: string | null; internal_barcode: string | null;
  external_barcode: string | null; bin_card_barcode: string | null;
  qty_initial: number; qty_remaining: number; qty_unit: string;
  status: QuarantineStatus; is_open: boolean;
  current_location: string; reason: string;
  held_by: string; held_by_name: string | null;
  released_by: string | null; released_by_name: string | null;
  released_at: string | null; release_remarks: string | null;
  disposition: string | null; age_hours: number | null;
  aging_over_24h: boolean; version: number;
  created_at: string; updated_at: string;
  movements?: QuarantineMovement[]; duplicate?: boolean;
}

export interface ContainmentList {
  data: QuarantineRecord[]; total: number; page: number;
  page_size: number;
  summary: { open_holds: number; qty_held: number;
    aging_over_24h: number; released_7d: number };
}

export interface CreateHoldInput {
  client_event_id: string; inspection_id?: string | null;
  machine_id?: string | null; part_id?: string | null;
  part_revision_id?: string | null; batch_lot?: string | null;
  qty_initial: number; qty_unit: string;
  current_location: string; reason: string;
}

export const OPEN_STATUSES: QuarantineStatus[] = ['HOLD', 'PARTIAL_RELEASE'];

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

/** Safety semantics: open hold is red (NG), released/reworked green,
 * scrapped neutral-dark — never lime for a hold. */
export function statusPillClass(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'HOLD': return 'pill-ng';
    case 'PARTIAL_RELEASE': return 'pill-warn';
    case 'RELEASED': case 'REWORKED': return 'pill-ok';
    default: return 'pill-muted';
  }
}

export function dispositionLabel(d: Disposition): string {
  return { RELEASE: 'Release all', PARTIAL_RELEASE: 'Partial release',
    REWORK: 'Send to rework', SCRAP: 'Scrap' }[d];
}

export function validateCreateHold(
  input: Partial<CreateHoldInput>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!input.inspection_id && !input.machine_id) {
    errors.machine_id = 'Select a machine';
  }
  if (!input.inspection_id && !input.part_id) {
    errors.part_id = 'Select a part';
  }
  if (!input.inspection_id && !(input.batch_lot ?? '').trim()) {
    errors.batch_lot = 'Batch / lot is required for traceability';
  }
  if (!(Number(input.qty_initial) > 0)) {
    errors.qty_initial = 'Quantity must be greater than zero';
  }
  if (!(input.current_location ?? '').trim()) {
    errors.current_location = 'Quarantine location is required';
  }
  if (!(input.reason ?? '').trim()) errors.reason = 'Reason is required';
  return errors;
}

export function validateDispose(
  record: Pick<QuarantineRecord, 'qty_remaining'>,
  disposition: Disposition, qty: string, remarks: string,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!remarks.trim()) errors.remarks = 'Remarks are mandatory';
  const value = qty.trim() === '' ? null : Number(qty);
  if (disposition === 'PARTIAL_RELEASE') {
    if (value === null || !(value > 0) || value >= record.qty_remaining) {
      errors.qty = 'Partial qty must be > 0 and less than qty remaining';
    }
  } else if (value !== null && (!(value > 0)
      || value > record.qty_remaining)) {
    errors.qty = 'Qty must be > 0 and no more than qty remaining';
  }
  return errors;
}

/** Four-eyes mirror: holder never sees dispose actions for own hold. */
export function canDisposeRecord(
  userId: string | null | undefined,
  record: Pick<QuarantineRecord, 'held_by' | 'is_open'>,
  hasReleasePermission: boolean,
): boolean {
  return !!userId && hasReleasePermission && record.is_open
    && record.held_by !== userId;
}

export const fetchContainment = (params: {
  status?: string; q?: string; aging_over_24h?: boolean;
  page?: number; page_size?: number;
} = {}) => api<ContainmentList>(`/containment${qs({
  status: params.status, q: params.q,
  aging_over_24h: params.aging_over_24h || undefined,
  page: params.page ?? 1, page_size: params.page_size ?? 100,
})}`);

export const fetchContainmentDetail = (id: string) =>
  api<QuarantineRecord>(`/containment/${id}`);

export const createHold = (input: CreateHoldInput) =>
  api<QuarantineRecord>('/containment', { method: 'POST', body: input });

// Move/dispose require client_event_id (idempotency identity,
// stable per form instance so a retry replays) + expected_version
// (optimistic lock) — the backend 422s without either.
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

export const disposeHold = (id: string, disposition: Disposition,
  qty: number | null, remarks: string, expectedVersion: number,
  clientEventId: string) =>
  api<QuarantineRecord>(`/containment/${id}/dispose`, {
    method: 'POST',
    body: { disposition, qty, remarks: remarks.trim(),
      client_event_id: clientEventId,
      expected_version: expectedVersion },
  });

export const downloadHoldTag = (id: string) =>
  apiBlob(`/containment/${id}/tag-pdf`);
