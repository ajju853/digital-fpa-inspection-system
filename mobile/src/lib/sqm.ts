/** SQM Phase 1 GRN receiving (mobile stack route, 5 tabs unchanged).
 * Store Receiver/QE/QM create GRN + lots only; lots land PENDING_IQC
 * fully quarantined. Inspector never receives; receiver != IQC
 * inspector (SQM-2). Backend RBAC authoritative. */
import { api } from './api';
import { fetchAllPages } from './pagination';
import { isValidDateOnlyString } from './dates';

export type SupplierStatus = 'PROBATION' | 'APPROVED' | 'CONDITIONAL'
  | 'BLOCKED' | 'INACTIVE';
export type MaterialCategory = 'RAW_MATERIAL' | 'BOUGHT_OUT'
  | 'SUB_ASSEMBLY' | 'PACKAGING';

export const MATERIAL_CATEGORIES: MaterialCategory[] = [
  'RAW_MATERIAL', 'BOUGHT_OUT', 'SUB_ASSEMBLY', 'PACKAGING',
];
export const CATEGORY_LABELS: Record<MaterialCategory, string> = {
  RAW_MATERIAL: 'Raw material', BOUGHT_OUT: 'Bought out',
  SUB_ASSEMBLY: 'Sub-assembly', PACKAGING: 'Packaging',
};
export const STATUS_LABELS: Record<SupplierStatus, string> = {
  PROBATION: 'Probation', APPROVED: 'Approved',
  CONDITIONAL: 'Conditional', BLOCKED: 'Blocked',
  INACTIVE: 'Inactive',
};

export interface SupplierOption {
  id: string; supplier_code: string; legal_name: string;
  approval_status: SupplierStatus; quality_tier: string;
  cached_score: number | null;
}
export interface PartOption {
  id: string; part_number: string; name: string;
  revisions?: { id: string; revision_code: string;
    is_current?: boolean }[];
}
export interface GrnResult {
  id: string; grn_number: string; duplicate?: boolean;
  waiver_reason: string | null;
  batches?: {
    id: string; internal_lot_code: string; iqc_status: string;
    qty_received: number; unit: string;
  }[];
}

/** Only APPROVED/CONDITIONAL vendors receive without a QM
 * waiver (PROBATION/BLOCKED/INACTIVE cannot) — the form must
 * say so before submit, not after a 409. */
export function receivingBlocked(
  supplier: SupplierOption | null | undefined,
): boolean {
  return !!supplier
    && supplier.approval_status !== 'APPROVED'
    && supplier.approval_status !== 'CONDITIONAL';
}

export function grnFormValid(form: {
  supplier_id: string; part_id: string;
  supplier_batch_no: string; qty_received: string;
  expiry_date?: string;
}): boolean {
  const qty = Number(form.qty_received);
  const expiry = (form.expiry_date ?? '').trim();
  return !!form.supplier_id && !!form.part_id
    && !!form.supplier_batch_no.trim()
    // Finite: 'Infinity' / '1e999' pass a bare > 0 check, then JSON
    // sends null and the server rejects the whole GRN.
    && Number.isFinite(qty) && qty > 0
    && (!expiry || isValidDateOnlyString(expiry));
}

/** IQC sample/inspected/rejected quantities, mirroring the server
 * rules (ge=0, rejected <= inspected, sample/inspected <= lot qty)
 * so an offline-queued submission can never be dropped at flush
 * for a quantity the form could have caught. Empty = invalid
 * (never silently submitted as 0). */
export function iqcQtysValid(
  qtys: { sample: string; inspected: string; rejected: string },
  qtyReceived?: number | null,
  mode?: InspectionMode | string | null,
): boolean {
  const parse = (v: string) => {
    const n = Number(v);
    return v.trim() !== '' && Number.isFinite(n) && n >= 0 ? n : null;
  };
  const sample = parse(qtys.sample);
  const inspected = parse(qtys.inspected);
  const rejected = parse(qtys.rejected);
  if (sample === null || inspected === null || rejected === null) {
    return false;
  }
  if (rejected > inspected) return false;
  // Server submit rules (sqm_service): outside SKIP_LOT, sample and
  // inspected must both be > 0; TIGHTENED inspected must cover the
  // full sample. Catching these here keeps an offline-queued IQC
  // from being dropped at flush for a form-visible quantity.
  if (mode !== 'SKIP_LOT' && (sample <= 0 || inspected <= 0)) {
    return false;
  }
  if (mode === 'TIGHTENED' && inspected < sample) return false;
  if (qtyReceived != null && Number.isFinite(qtyReceived)
    && (sample > qtyReceived || inspected > qtyReceived)) return false;
  return true;
}

/** Page-walked: a single page_size=200 fetch silently hid every
 * supplier/part past row 200 from the GRN pickers. */
export const fetchSuppliers = (): Promise<SupplierOption[]> =>
  fetchAllPages<SupplierOption>((page, pageSize) =>
    api<{ data: SupplierOption[]; total?: number }>(
      `/sqm/suppliers?page=${page}&page_size=${pageSize}`));

export const fetchParts = (): Promise<PartOption[]> =>
  fetchAllPages<PartOption>((page, pageSize) =>
    api<{ data: PartOption[]; total?: number }>(
      `/parts?page=${page}&page_size=${pageSize}`));

export const createGrn = (body: {
  client_event_id: string; supplier_id: string;
  invoice_no?: string; po_no?: string;
  lines: {
    part_id: string; part_revision_id?: string;
    material_category: MaterialCategory;
    supplier_batch_no: string; qty_received: number;
    unit?: string; storage_bin?: string; expiry_date?: string;
  }[];
}) => api<GrnResult>('/sqm/grn', { method: 'POST', body });

/* ---------------- SQM Phase 2: IQC ---------------- */
import { ApiError, apiMultipart } from './api';
import { KEYS, currentWipeEpoch, getJSON, setJSON } from './storage';
import {
  deleteVaultPhoto, persistCapturedPhoto, resolvePhotoForUse,
} from './photoVault';

export type InspectionMode = 'NORMAL' | 'TIGHTENED' | 'SKIP_LOT';
export type IqcVerdict = 'DRAFT' | 'ACCEPTED' | 'ON_HOLD' | 'REJECTED';
export type IqcPhotoKind = 'PACKAGING' | 'LABEL' | 'COA' | 'DEFECT'
  | 'SAMPLE';
export const MODE_LABELS: Record<InspectionMode, string> = {
  NORMAL: 'Normal', TIGHTENED: 'Tightened (COA + photo mandatory)',
  SKIP_LOT: 'Skip-lot (doc check)',
};

export interface MaterialBatch {
  id: string; internal_lot_code: string; grn_id: string;
  grn_number: string | null; supplier_name: string | null;
  supplier_status?: SupplierStatus | null;
  part_id: string; part_number: string | null;
  part_name: string | null; supplier_batch_no: string;
  qty_received: number; qty_available: number;
  qty_quarantined: number; unit: string;
  expiry_date: string | null; storage_bin: string | null;
  iqc_status: string; inspection_mode: InspectionMode;
  expired: boolean; coa_present: boolean;
  received_by: string | null;
}
export interface IqcResultRow {
  check_label: string; is_mandatory: boolean;
  spec_min: number | null; spec_max: number | null;
  unit: string | null; measured_value: number | null;
  verdict: 'OK' | 'NG' | 'NA'; remark: string | null;
}
export interface IqcRecord {
  id: string; iqc_number: string; batch_id: string;
  internal_lot_code: string | null; verdict: IqcVerdict;
  inspection_mode: InspectionMode;
  decision_reasons: { code: string; message: string }[];
  quarantine_id: string | null; draft_scar_prompt: boolean;
  duplicate?: boolean;
}

export const DEFAULT_IQC_CHECKS: IqcResultRow[] = [
  { check_label: 'Packaging intact / no damage', is_mandatory: true,
    spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'Label & supplier batch match GRN',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'COA verified against specification',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'Visual / dimensional sample check',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
];

/** Parse a scanned lot QR payload to an internal lot code.
 * Accepts the raw MAT-YYYY-XXXX code or a label payload containing
 * it; anything else is not a lot tag. */
export function parseLotCode(scanned: string): string | null {
  const match = (scanned || '').toUpperCase()
    .match(/MAT-\d{4}-\d{4,}/);
  return match ? match[0] : null;
}

/** Client-side verdict preview mirroring the server rules (server
 * verdict is authoritative): expired lot rejects; mandatory NG /
 * rejected qty rejects; non-mandatory NG, mandatory NA, no OK
 * check at all, numeric mandatory check without a measurement,
 * and a since-blocked supplier hold; TIGHTENED needs COA + an
 * evidence photo (PACKAGING/LABEL/SAMPLE/DEFECT — a COA photo
 * alone does not count, so photoCount must exclude COA). */
export function previewVerdict(input: {
  mode: InspectionMode; results: IqcResultRow[];
  rejectedQty: number; coaPresent: boolean; photoCount: number;
  expired?: boolean; supplierBlocked?: boolean;
}): IqcVerdict {
  if (input.expired) return 'REJECTED';
  const forced = input.results.map((r) => (
    r.measured_value !== null
    && ((r.spec_min !== null && r.measured_value < r.spec_min)
      || (r.spec_max !== null && r.measured_value > r.spec_max))
      ? 'NG' : r.verdict));
  if (input.rejectedQty > 0) return 'REJECTED';
  let hold = !!input.supplierBlocked;
  if (input.results.length > 0
    && !forced.some((v) => v === 'OK')) hold = true;
  input.results.forEach((r, i) => {
    if (forced[i] === 'NG') hold = true;
    if (forced[i] === 'NA'
      && (r.is_mandatory || input.mode === 'TIGHTENED')) hold = true;
    if (r.is_mandatory
      && (r.spec_min !== null || r.spec_max !== null)
      && r.measured_value === null) hold = true;
  });
  const reject = input.results.some((r, i) => forced[i] === 'NG'
    && (r.is_mandatory || input.mode === 'TIGHTENED'));
  if (reject) return 'REJECTED';
  if ((input.mode === 'TIGHTENED' || input.mode === 'SKIP_LOT')
    && !input.coaPresent) hold = true;
  if (input.mode === 'TIGHTENED' && input.photoCount === 0) {
    hold = true;
  }
  return hold ? 'ON_HOLD' : 'ACCEPTED';
}

/** Page-walked: pending lots past row 200 were silently unpickable. */
export const fetchPendingBatches = (): Promise<MaterialBatch[]> =>
  fetchAllPages<MaterialBatch>((page, pageSize) =>
    api<{ data: MaterialBatch[]; total?: number }>(
      `/sqm/batches?bucket=pending&page=${page}&page_size=${pageSize}`));

export const fetchBatchByLotCode = async (
  lotCode: string,
): Promise<MaterialBatch | null> => {
  const res = await api<{ data: MaterialBatch[] }>(
    `/sqm/batches?search=${encodeURIComponent(lotCode)}&page_size=20`);
  return (res.data ?? []).find(
    (b) => b.internal_lot_code === lotCode) ?? null;
};

export const createIqc = (body: {
  batch_id?: string; internal_lot_code?: string;
  client_event_id?: string; sample_qty?: number;
}) => api<IqcRecord>('/sqm/iqc', { method: 'POST', body });

export const putIqcResults = (id: string, body: {
  results: IqcResultRow[]; sample_qty: number;
  inspected_qty: number; rejected_qty: number;
}) => api<IqcRecord>(`/sqm/iqc/${id}/results`,
  { method: 'PUT', body });

export const submitIqc = (id: string) =>
  api<IqcRecord>(`/sqm/iqc/${id}/submit`,
    { method: 'POST', body: {} });

export async function uploadIqcPhoto(
  id: string, kind: IqcPhotoKind, photoUri: string,
): Promise<void> {
  // Vault URIs (queued offline, see queueIqcOffline) decrypt to a
  // short-lived temp; legacy cache URIs upload as-is and a purged
  // file throws PhotoMissingError instead of a fake NETWORK error
  // that auto-sync would retry every 30s forever.
  const resolved = await resolvePhotoForUse(photoUri);
  try {
    await apiMultipart(`/sqm/iqc/${id}/photos`, () => {
      const form = new FormData();
      form.append('kind', kind);
      form.append('file', {
        uri: resolved.uri, name: `${kind.toLowerCase()}.jpg`,
        type: 'image/jpeg',
      } as any);
      return form;
    }, { errorMessage: 'Photo upload failed.' });
  } finally {
    await resolved.cleanup();
  }
}

/* Offline-safe IQC queue: a submission made with no connection is
 * stored (encrypted, KEYS.iqcQueue) with a stable client_event_id
 * and replayed create -> results -> photos -> submit when the IQC
 * screen next opens online. Server idempotency (client_event_id +
 * decided-IQC replay) makes a double flush safe. */
export interface QueuedIqc {
  /** Owner at queue time (quarantine): global auto-sync only ever
   * flushes the signed-in user's own items. Legacy items queued
   * before owner stamping have no owner_id. */
  owner_id?: string | null;
  client_event_id: string; internal_lot_code: string;
  results: IqcResultRow[]; sample_qty: number;
  inspected_qty: number; rejected_qty: number;
  photos: { kind: IqcPhotoKind; uri: string }[];
  queued_at: number;
}

export function enqueueIqc(
  queue: QueuedIqc[], item: QueuedIqc,
): QueuedIqc[] {
  if (queue.some((q) => q.client_event_id === item.client_event_id)) {
    return queue;
  }
  return [...queue, item];
}

export const loadIqcQueue = () =>
  getJSON<QueuedIqc[]>(KEYS.iqcQueue, []);

export async function queueIqcOffline(item: QueuedIqc): Promise<number> {
  // Seal photos into the encrypted vault BEFORE queueing (mirrors
  // NCR completeActionOfflineSafe): the queue record is encrypted
  // but a raw picker/manipulator cache URI is plaintext on disk and
  // purgeable by the OS — a purged photo wedged the flush in a
  // 30s NETWORK retry loop and the IQC never submitted. Already-
  // vault / web blob URIs pass through unchanged. If sealing fails
  // the error propagates and nothing is queued half-secured; any
  // photos sealed before the failure are removed again.
  const sealed: { kind: IqcPhotoKind; uri: string }[] = [];
  try {
    for (let i = 0; i < item.photos.length; i += 1) {
      const photo = item.photos[i];
      sealed.push({
        kind: photo.kind,
        uri: await persistCapturedPhoto(
          photo.uri, `${item.client_event_id}-${photo.kind}-${i}`),
      });
    }
  } catch (e) {
    for (const photo of sealed) {
      await deleteVaultPhoto(photo.uri).catch(() => {});
    }
    throw e;
  }
  // Stamp the owner for quarantine-scoped auto-sync; fall back to
  // the cached signed-in user when the caller did not pass one.
  const owner = item.owner_id
    ?? (await getJSON<{ id?: string } | null>(
      KEYS.userCache, null).catch(() => null))?.id ?? null;
  const queue = enqueueIqc(await loadIqcQueue(),
    { ...item, photos: sealed, owner_id: owner });
  await setJSON(KEYS.iqcQueue, queue);
  return queue.length;
}

/** Replay queued IQC submissions. Called on screen focus AND
 * globally by the store auto-sync (foreground / online / 30s
 * timer), so a queued IQC syncs without revisiting the IQC screen.
 * Returns how many were decided; network failures keep the item
 * queued, server refusals (403/409/422) drop it with the reason
 * reported — never silently retried forever.
 *
 * Quarantine: when ownerId is given, only that user's stamped
 * items flush — another user's queued IQC never submits under this
 * session (receiver/inspector identity would be wrong). Legacy
 * unstamped items flush only on the explicit screen-focus path
 * (includeLegacy), never from background auto-sync. isCurrent is
 * checked before each item so a logout/user-switch mid-flush
 * stops it. Concurrent flushes dedupe onto one in-flight run.
 * `remaining` counts items still queued after the flush
 * (including other users' quarantined items, which stay put). */
export interface FlushIqcOptions {
  ownerId?: string | null;
  includeLegacy?: boolean;
  isCurrent?: () => boolean;
}

let flushIqcInFlight: Promise<{
  done: IqcRecord[]; dropped: { lot: string; reason: string }[];
  remaining: number;
}> | null = null;

export function flushIqcQueue(
  opts: FlushIqcOptions = {},
): Promise<{
  done: IqcRecord[]; dropped: { lot: string; reason: string }[];
  remaining: number;
}> {
  if (flushIqcInFlight) return flushIqcInFlight;
  const run = (async () => {
    const epoch = currentWipeEpoch();
    const queue = await loadIqcQueue();
    const done: IqcRecord[] = [];
    const dropped: { lot: string; reason: string }[] = [];
    const keep: QueuedIqc[] = [];
    const eligible = (item: QueuedIqc) => {
      if (!opts.ownerId) return true;
      if (item.owner_id) return item.owner_id === opts.ownerId;
      return !!opts.includeLegacy;
    };
    for (const item of queue) {
      if (!eligible(item) || currentWipeEpoch() !== epoch
        || (opts.isCurrent && !opts.isCurrent())) {
        keep.push(item);
        continue;
      }
      try {
        const iqc = await createIqc({
          internal_lot_code: item.internal_lot_code,
          client_event_id: item.client_event_id,
          sample_qty: item.sample_qty,
        });
        if (iqc.verdict === 'DRAFT') {
          await putIqcResults(iqc.id, {
            results: item.results, sample_qty: item.sample_qty,
            inspected_qty: item.inspected_qty,
            rejected_qty: item.rejected_qty,
          });
          for (const photo of item.photos) {
            await uploadIqcPhoto(iqc.id, photo.kind, photo.uri);
          }
        }
        done.push(await submitIqc(iqc.id));
        // Evidence is server-side now; the vault copies must not
        // outlive the queue item.
        for (const photo of item.photos) {
          await deleteVaultPhoto(photo.uri).catch(() => {});
        }
      } catch (e: any) {
        // A missing photo file can never sync — retrying it as a
        // network error loops auto-sync forever. Drop with the
        // retake reason, like a server refusal.
        if (e instanceof ApiError && e.status === 0) keep.push(item);
        else {
          dropped.push({
            lot: item.internal_lot_code,
            reason: e?.message ?? 'Server refused queued IQC',
          });
          for (const photo of item.photos) {
            await deleteVaultPhoto(photo.uri).catch(() => {});
          }
        }
      }
    }
    // Merge with anything queued while this flush was in flight
    // instead of overwriting it with the stale snapshot.
    const fresh = await loadIqcQueue().catch(() => queue);
    const seen = new Set(queue.map((q) => q.client_event_id));
    const merged = [...keep,
      ...fresh.filter((q) => !seen.has(q.client_event_id))];
    // Logout wipe landed mid-flush: writing merged back would
    // resurrect the previous user's queued IQCs after the wipe.
    if (currentWipeEpoch() !== epoch) {
      return { done, dropped, remaining: 0 };
    }
    await setJSON(KEYS.iqcQueue, merged);
    return { done, dropped, remaining: merged.length };
  })();
  flushIqcInFlight = run;
  run.finally(() => {
    if (flushIqcInFlight === run) flushIqcInFlight = null;
  }).catch(() => {});
  return run;
}

/* ---------------- SQM Phase 3: scorecard / SCAR (view) ---------------- */

export type QualityTier = 'A' | 'B' | 'C' | 'CRITICAL' | 'UNRATED';

export interface Scorecard {
  supplier_id: string; supplier_code: string; supplier_name: string;
  decided_lots: number; accepted_lots: number; rejected_lots: number;
  acceptance_rate: number | null; rejection_rate: number | null;
  defect_ppm: number | null; on_time_scar_pct: number | null;
  composite_score: number | null; tier: QualityTier;
  score_label: string; open_scars: number; overdue_scars: number;
  config_is_demo: boolean; disclaimer: string;
  min_lots?: number; approval_status?: string;
}

export interface Scar {
  id: string; ncr_number: string;
  scar_discipline: 'QUICK_CAPA' | 'FULL_8D' | null;
  supplier_code: string | null; internal_lot_code: string | null;
  defect_category: string | null; severity: string; status: string;
  supplier_response_due_at: string | null;
  supplier_response_overdue: boolean;
  effectiveness_status: string;
  effectiveness_clean_lots_required: number | null;
  effectiveness_clean_lots_count: number;
  reopened_count: number;
}

/** Null metric = honest No Data, never a fake 0/100. */
export function fmtMetric(v: number | null | undefined,
                          suffix = '%'): string {
  return v === null || v === undefined ? 'No Data' : `${v}${suffix}`;
}

/** Singular/plural i18n keys — clean keys, no fragile string
 * replace on a "(s)" template. */
export function decidedLotsKey(count: number):
  'scorecard.decidedLotOne' | 'scorecard.decidedLotMany' {
  return count === 1
    ? 'scorecard.decidedLotOne' : 'scorecard.decidedLotMany';
}
export function openScarsKey(count: number):
  'scorecard.openScarsZero' | 'scorecard.openScarsOne'
  | 'scorecard.openScarsMany' {
  if (count === 0) return 'scorecard.openScarsZero';
  return count === 1
    ? 'scorecard.openScarsOne' : 'scorecard.openScarsMany';
}
export function moreLotsToRateKey(count: number):
  'scorecard.moreLotToRateOne' | 'scorecard.moreLotToRateMany' {
  return count === 1
    ? 'scorecard.moreLotToRateOne' : 'scorecard.moreLotToRateMany';
}
/** Honest rating progress from the backend's real min_lots.
 * Missing/invalid min_lots -> null (caller shows decided lots
 * only, never an invented denominator or score). */
export function ratingProgress(
  decidedLots: number, minLots: number | undefined,
): { ratio: number; remaining: number } | null {
  if (typeof minLots !== 'number' || !(minLots > 0)) return null;
  return {
    ratio: Math.min(1, decidedLots / minLots),
    remaining: Math.max(0, minLots - decidedLots),
  };
}

export function tierLabel(tier: QualityTier): string {
  if (tier === 'UNRATED') return 'Unrated';
  if (tier === 'CRITICAL') return 'Critical';
  return `Tier ${tier}`;
}

export const fetchScorecards = async (): Promise<Scorecard[]> => {
  const res = await api<{ data: Scorecard[] }>(
    '/sqm/suppliers/reports');
  return res.data ?? [];
};

/** Page-walked: SCARs past row 100 were silently hidden. */
export const fetchScars = (): Promise<Scar[]> =>
  fetchAllPages<Scar>((page, pageSize) =>
    api<{ data: Scar[]; total?: number }>(
      `/sqm/scars?page=${page}&page_size=${pageSize}`));
