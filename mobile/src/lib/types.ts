export interface User { id: string; username: string; full_name?: string; roles: string[]; permissions: string[]; must_change_password?: boolean; is_active?: boolean; }
export interface Area { id: string; code?: string; name: string; machine_count?: number; }
export interface Machine { id: string; code?: string; name: string; area_id?: string; area_name?: string; area?: { id: string; code?: string; name: string } | null; status?: string; is_active?: boolean; }
export interface PartRevision { id: string; revision_code: string; is_current?: boolean; }
export interface Part { id: string; part_number: string; name: string; revisions: PartRevision[]; is_active?: boolean; }
export interface Grade { id: string; code: string; name?: string; description?: string; reference_photos?: { id: string; url?: string }[]; }
export interface Checkpoint { checkpoint_id: string; code: string; label: string; instruction?: string | null; is_enabled: boolean; is_required: boolean; sort_order: number; photo_required?: boolean; result_value?: string | null; numeric_value?: number | null; verdict?: string | null; remark?: string | null; snapshot?: { config?: { gauge_required?: boolean; gauge_types?: string[]; gauge_range?: { min?: number; max?: number; unit?: string } }; unit?: string | null; result_type?: string }; gauge?: { gauge_id: string; measurement_value?: number | null; measurement_unit?: string | null; snapshot?: Record<string, any> } | null; }
/** Backend status_reasons shape: [{code, message, ...}] — never plain strings (QA-06). */
export interface StatusReason { code: string; message: string; checkpoint?: string; grade?: string; }
export type ResultValue = 'OK' | 'NG' | null;
export interface CheckpointResult { checkpoint_id: string; result_value: ResultValue; numeric_value?: number | null; remark?: string | null; gauge_id?: string | null; gauge_code?: string | null; measurement_unit?: string | null; }
export interface BarcodeEntry { barcode_type: string; value: string; scan_source: 'SCAN' | 'MANUAL'; manual_reason?: string; validation_status?: string; }
export interface Inspection {
  id: string; inspection_number?: string; status: string; version: number;
  inspection_kind?: string;
  machine_id?: string; machine_name?: string; part_revision_id?: string; batch_lot?: string;
  material_batch_id?: string | null;
  machine?: { id: string; code?: string; name?: string } | null;
  inspector?: { id: string; full_name?: string; username?: string } | null;
  area_name?: string;
  surface_grade_id?: string; grade_note?: string; checkpoints?: Checkpoint[]; results?: CheckpointResult[];
  part?: { id?: string; part_number?: string; name?: string; revision_code?: string; part_revision_id?: string } | null;
  barcodes?: BarcodeEntry[]; photos?: { id: string; photo_type: string; url?: string; checkpoint_id?: string | null; upload_status?: string }[];
  status_reasons?: StatusReason[]; created_at?: string; submitted_at?: string; closed_at?: string; updated_at?: string; inspector_name?: string;
  reviews?: { id: string; action: string; comment?: string; reviewer_name?: string; created_at?: string }[];
}
export interface DraftPhoto { uri: string; photo_type: string; checkpoint_id?: string; serverPhotoId?: string; clientPhotoId?: string }
/** Local draft — minimum data, no secrets, wiped on logout. */
export interface Draft {
  localId: string; ownerId?: string; serverId?: string; version?: number; machine?: Machine;
  /** Server inspection_kind ('FPA' | 'PATROL') when hydrated from a
   * server-created record (patrol start); undefined for local FPA. */
  inspectionKind?: string;
  part?: Part; revision?: PartRevision; batchLot: string;
  /** SQM-2 active material lot linked at FPA start (genealogy). */
  materialBatchId?: string | null; internalLotCode?: string | null;
  barcodes: BarcodeEntry[]; checkpoints: Checkpoint[]; results: Record<string, CheckpointResult>;
  gradeId?: string;
  photoUris: DraftPhoto[];
  /** Tombstones (FPA-QA-006): server photo ids deleted locally while
   * offline. Sync DELETEs them (DRAFT only) and clears this list, so a
   * removed photo does not silently survive on the server. */
  deletedServerPhotoIds?: string[];
  idempotencyKey: string; updatedAt: number; queuedSubmit?: boolean;
  /** Stable client UUID sent as body.id on create — makes offline-create
   * retries idempotent (backend returns the existing inspection). */
  clientInspectionId?: string;
  /** Fingerprint of the content last confirmed pushed to the server
   * (set by offlineSync before submit); detects edits since sync and
   * already-submitted retries. */
  lastSyncedFingerprint?: string;
  /** Surfaced sync conflict (409) — draft is kept until resolved/discarded. */
  syncConflict?: string;
}
export interface AppNotification { id: string; type?: string; title: string; body?: string; entity_type?: string | null; entity_id?: string | null; is_read: boolean; created_at?: string; }
