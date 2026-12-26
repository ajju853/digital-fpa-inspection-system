export interface User { id: string; username: string; full_name?: string; roles: string[]; permissions: string[]; }
export interface Area { id: string; code?: string; name: string; machine_count?: number; }
export interface Machine { id: string; code?: string; name: string; area_id?: string; area_name?: string; status?: string; }
export interface PartRevision { id: string; revision_code: string; is_current?: boolean; }
export interface Part { id: string; part_number: string; name: string; revisions: PartRevision[]; }
export interface Grade { id: string; code: string; name?: string; description?: string; reference_photos?: { id: string; url?: string }[]; }
export interface Checkpoint { checkpoint_id: string; code: string; label: string; is_enabled: boolean; is_required: boolean; sort_order: number; }
export type ResultValue = 'OK' | 'NG' | null;
export interface CheckpointResult { checkpoint_id: string; result_value: ResultValue; numeric_value?: number | null; remark?: string; }
export interface BarcodeEntry { barcode_type: string; value: string; scan_source: 'CAMERA' | 'MANUAL'; manual_reason?: string; validation_status?: string; }
export interface Inspection {
  id: string; inspection_number?: string; status: string; version: number;
  machine_id?: string; machine_name?: string; part_revision_id?: string; batch_lot?: string;
  surface_grade_id?: string; checkpoints?: Checkpoint[]; results?: CheckpointResult[];
  barcodes?: BarcodeEntry[]; photos?: { id: string; photo_type: string; url?: string }[];
  status_reasons?: string[]; created_at?: string; submitted_at?: string; inspector_name?: string;
  reviews?: { id: string; action: string; comment?: string; reviewer_name?: string; created_at?: string }[];
}
/** Local draft — minimum data, no secrets, wiped on logout. */
export interface Draft {
  localId: string; serverId?: string; version?: number; machine?: Machine;
  part?: Part; revision?: PartRevision; batchLot: string;
  barcodes: BarcodeEntry[]; checkpoints: Checkpoint[]; results: Record<string, CheckpointResult>;
  gradeId?: string; photoUris: { uri: string; photo_type: string; serverPhotoId?: string }[];
  idempotencyKey: string; updatedAt: number; queuedSubmit?: boolean;
}
export interface AppNotification { id: string; title: string; body?: string; is_read: boolean; created_at?: string; }
