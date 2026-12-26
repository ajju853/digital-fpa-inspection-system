export interface User { id: string; username: string; full_name?: string; roles: string[]; permissions: string[]; must_change_password?: boolean; }
export interface Area { id: string; code?: string; name: string; machine_count?: number; }
export interface Machine { id: string; code?: string; name: string; area_id?: string; area_name?: string; area?: { id: string; code?: string; name: string } | null; status?: string; is_active?: boolean; }
export interface PartRevision { id: string; revision_code: string; is_current?: boolean; }
export interface Part { id: string; part_number: string; name: string; revisions: PartRevision[]; is_active?: boolean; }
export interface Grade { id: string; code: string; name?: string; description?: string; reference_photos?: { id: string; url?: string }[]; }
export interface Checkpoint { checkpoint_id: string; code: string; label: string; instruction?: string | null; is_enabled: boolean; is_required: boolean; sort_order: number; photo_required?: boolean; result_value?: string | null; numeric_value?: number | null; verdict?: string | null; remark?: string | null; snapshot?: { config?: { gauge_required?: boolean; gauge_types?: string[]; gauge_range?: { min?: number; max?: number; unit?: string } }; unit?: string | null; result_type?: string }; gauge?: { gauge_id: string; measurement_value?: number | null; measurement_unit?: string | null; snapshot?: Record<string, any> } | null; }
/** Backend status_reasons shape: [{code, message, ...}] — never plain strings (QA-06). */
export interface StatusReason { code: string; message: string; checkpoint?: string; grade?: string; }
export type ResultValue = 'OK' | 'NG' | null;
export interface CheckpointResult { checkpoint_id: string; result_value: ResultValue; numeric_value?: number | null; remark?: string; gauge_id?: string | null; gauge_code?: string | null; measurement_unit?: string | null; }
export interface BarcodeEntry { barcode_type: string; value: string; scan_source: 'SCAN' | 'MANUAL'; manual_reason?: string; validation_status?: string; }
export interface Inspection {
  id: string; inspection_number?: string; status: string; version: number;
  machine_id?: string; machine_name?: string; part_revision_id?: string; batch_lot?: string;
  machine?: { id: string; code?: string; name?: string } | null;
  inspector?: { id: string; full_name?: string; username?: string } | null;
  area_name?: string;
  surface_grade_id?: string; checkpoints?: Checkpoint[]; results?: CheckpointResult[];
  barcodes?: BarcodeEntry[]; photos?: { id: string; photo_type: string; url?: string; checkpoint_id?: string | null }[];
  status_reasons?: StatusReason[]; created_at?: string; submitted_at?: string; inspector_name?: string;
  reviews?: { id: string; action: string; comment?: string; reviewer_name?: string; created_at?: string }[];
}
/** Local draft — minimum data, no secrets, wiped on logout. */
export interface Draft {
  localId: string; ownerId?: string; serverId?: string; version?: number; machine?: Machine;
  part?: Part; revision?: PartRevision; batchLot: string;
  barcodes: BarcodeEntry[]; checkpoints: Checkpoint[]; results: Record<string, CheckpointResult>;
  gradeId?: string; photoUris: { uri: string; photo_type: string; checkpoint_id?: string; serverPhotoId?: string }[];
  idempotencyKey: string; updatedAt: number; queuedSubmit?: boolean;
}
export interface AppNotification { id: string; title: string; body?: string; is_read: boolean; created_at?: string; }
