import hashlib
import json
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Header, Query, Request, Response, UploadFile
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import (ApiError, created_id_cursor, cursor_page, decode_cursor,
                   decode_created_id_cursor, encode_cursor, get_current_user,
                   require_permission, user_permissions)
from .routers_master import storage_path
from .schemas import utc_iso
from .serializers import (get_setting, inspection_out, resolve_template_version)
from .gauge_models import Gauge, GaugeUsage
from .gauge_service import (gauge_required, record_usage,
                            validate_gauge_for_checkpoint)
from .services import (audit, calculate_status, evaluate_checkpoint, inputs_hash,
                       normalize_barcode, notify, notify_role, utcnow,
                       validate_barcode_format)

router = APIRouter(tags=["inspections"])
settings = get_settings()
BARCODE_TYPES = ("INTERNAL", "EXTERNAL", "BIN_CARD")
# Barcode evidence photos: one READY photo per barcode type at submit.
BARCODE_PHOTO_TYPES = {t: f"BARCODE_{t}" for t in BARCODE_TYPES}
PHOTO_TYPES = ("CHECKPOINT", "SURFACE", "GENERAL", *BARCODE_PHOTO_TYPES.values())


def _approval_missing(db: Session, insp: models.Inspection) -> list[str]:
    """Completeness gate for APPROVE (defense in depth behind submit):
    every required checkpoint of the template version must have a result
    row with a verdict (not UNSET/missing), and READY INTERNAL / EXTERNAL
    / BIN_CARD barcode photos must exist. Legacy/seeded/imported records
    that reached UNDER_REVIEW/REJECTED without passing the submit gate
    must not be approvable."""
    missing: list[str] = []
    rows = {r.checkpoint_id: r for r in insp.checkpoint_results}
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(id=insp.template_version_id).first())
    required: dict = {}
    if tv:
        for cv in tv.checkpoint_versions:
            if cv.is_required:
                code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
                required[cv.checkpoint_id] = code
    for r in insp.checkpoint_results:
        if (r.snapshot or {}).get("is_required"):
            required.setdefault(r.checkpoint_id, r.checkpoint.code)
    for checkpoint_id, code in required.items():
        row = rows.get(checkpoint_id)
        if row is None or not row.verdict or row.verdict == "UNSET":
            missing.append(f"checkpoint:{code}")
    ready_photo_types = {p.photo_type for p in insp.photos
                         if p.upload_status == "READY"}
    for btype, ptype in BARCODE_PHOTO_TYPES.items():
        if ptype not in ready_photo_types:
            missing.append(f"barcode_photo:{btype}")
    return missing



def _same_measurement(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return float(a) == float(b)

def _load_inspection(db: Session, inspection_id: uuid.UUID) -> models.Inspection | None:
    return (db.query(models.Inspection)
            .options(joinedload(models.Inspection.machine),
                     joinedload(models.Inspection.area),
                     joinedload(models.Inspection.part_revision)
                     .joinedload(models.PartRevision.part),
                     joinedload(models.Inspection.inspector),
                     joinedload(models.Inspection.surface_grade),
                     joinedload(models.Inspection.checkpoint_results)
                     .joinedload(models.InspectionCheckpoint.checkpoint),
                     joinedload(models.Inspection.barcodes),
                     joinedload(models.Inspection.photos))
            .filter(models.Inspection.id == inspection_id).populate_existing().first())


def _list_load_options():
    """Eager loads for detail=False payloads (list / barcode-lookup /
    review queue). inspection_out(detail=False) only reads machine, area,
    part_revision.part and inspector; the barcodes / checkpoint_results /
    photos collections were joinedloaded and discarded, multiplying rows
    (~60x per page — docs/PERFORMANCE.md Finding 2)."""
    return (joinedload(models.Inspection.machine),
            joinedload(models.Inspection.area),
            joinedload(models.Inspection.part_revision)
            .joinedload(models.PartRevision.part),
            joinedload(models.Inspection.inspector))


def _visible(user: models.User, insp: models.Inspection) -> bool:
    perms = user_permissions(user)
    if "inspections:review" in perms or "dashboard:read" in perms:
        return True
    return insp.inspector_id == user.id


def _get_visible(db, user, inspection_id) -> models.Inspection:
    insp = _load_inspection(db, inspection_id)
    if not insp or not _visible(user, insp):
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    return insp


def _get_editable_draft(db, user, inspection_id, expected_version=None) -> models.Inspection:
    insp = _get_visible(db, user, inspection_id)
    if insp.inspector_id != user.id:
        # BH-03: owner-only draft mutation; reviewers must not silently
        # edit another inspector's draft before submit.
        raise ApiError(403, "FORBIDDEN", "Only the owner can edit this inspection")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Inspection is {insp.status}; submitted records are immutable — use revision flow")
    if expected_version is not None and expected_version != insp.version:
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current": inspection_out(db, insp)})
    return insp


def _snapshot(cv: models.CheckpointVersion) -> dict:
    return {"label": cv.label, "instruction": cv.instruction,
            "acceptance_criteria": cv.acceptance_criteria,
            "result_type": cv.result_type, "is_required": cv.is_required,
            "is_enabled": cv.is_enabled, "sort_order": cv.sort_order,
            "numeric_min": float(cv.numeric_min) if cv.numeric_min is not None else None,
            "numeric_max": float(cv.numeric_max) if cv.numeric_max is not None else None,
            "unit": cv.unit, "select_options": cv.select_options,
            "ng_values": cv.ng_values, "photo_required": cv.photo_required,
            "config": cv.config or {}}


def _idempotency_replay(db, user, key, endpoint, body_dict):
    if not key:
        return None
    request_hash = hashlib.sha256(json.dumps(body_dict, sort_keys=True, default=str).encode()).hexdigest()
    row = db.query(models.IdempotencyKey).filter_by(user_id=user.id, key=key).first()
    if row and row.endpoint != endpoint:
        # BH-02: key reuse on a different endpoint/resource must never
        # replay another operation's response.
        raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                       "Idempotency-Key already used for a different operation")
    if row:
        if row.request_hash != request_hash:
            raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                           "Idempotency-Key already used with a different payload")
        return row
    return ("new", request_hash)


def _idempotency_store(db, user, key, endpoint, request_hash, status, body, resource_id=None):
    if not key:
        return
    from datetime import timedelta
    db.add(models.IdempotencyKey(
        key=key, user_id=user.id, endpoint=endpoint, request_hash=request_hash,
        response_status=status, response_body=body, resource_id=resource_id,
        expires_at=utcnow() + timedelta(days=7)))


@router.post("/inspections", response_model=schemas.InspectionOut, status_code=201)
def create_inspection(body: schemas.InspectionCreate, response: Response,
                      idempotency_key: str | None = Header(default=None),
                      user: models.User = Depends(require_permission("inspections:create")),
                      db: Session = Depends(get_db)):
    replay = _idempotency_replay(db, user, idempotency_key, "POST /inspections",
                                 body.model_dump(mode="json"))
    if isinstance(replay, models.IdempotencyKey):
        return Response(content=json.dumps(replay.response_body),
                        status_code=replay.response_status, media_type="application/json",
                        headers={"Location": f"/api/v1/inspections/{replay.resource_id}"})
    machine = (db.query(models.Machine).options(joinedload(models.Machine.area))
               .filter(models.Machine.id == body.machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if not machine or not machine.is_active:
        raise ApiError(422, "VALIDATION_ERROR", "Machine not found or inactive",
                       {"fields": {"machine_id": ["not found or inactive"]}})
    part_rev = (db.query(models.PartRevision).options(joinedload(models.PartRevision.part))
                .filter(models.PartRevision.id == body.part_revision_id).first())
    if not part_rev or not part_rev.part.is_active or part_rev.part.deleted_at:
        raise ApiError(422, "VALIDATION_ERROR", "Part revision not found or inactive",
                       {"fields": {"part_revision_id": ["not found or inactive"]}})
    tv = resolve_template_version(db, machine, part_id=part_rev.part_id)
    if not tv:
        raise ApiError(422, "VALIDATION_ERROR", "No published inspection template applies",
                       {"fields": {"machine_id": ["no applicable template"]}})
    insp_id = body.id or uuid.uuid4()
    existing = _load_inspection(db, insp_id)
    if existing:  # offline retry with same client UUID
        if existing.inspector_id != user.id:
            raise ApiError(409, "CONFLICT", "Inspection id already exists")
        if (existing.machine_id != machine.id
                or existing.part_revision_id != part_rev.id):
            # BH-19: same client UUID, different payload != retry.
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different machine/part")
        response.headers["Location"] = f"/api/v1/inspections/{existing.id}"
        return inspection_out(db, existing)
    insp = models.Inspection(
        id=insp_id, machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=part_rev.id, template_version_id=tv.id,
        inspector_id=user.id, status="DRAFT", batch_lot=body.batch_lot,
        client_created_at=body.client_created_at, device_id=body.device_id)
    db.add(insp)
    db.flush()
    for cv in tv.checkpoint_versions:
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cv.checkpoint_id,
            checkpoint_version_id=cv.id, snapshot=_snapshot(cv), verdict="UNSET"))
    audit(db, user, "INSPECTION_CREATED", "inspection", insp.id,
          after={"machine": machine.code, "part": part_rev.part.part_number})
    db.flush()
    out = inspection_out(db, _load_inspection(db, insp.id))
    if isinstance(replay, tuple):
        # Store the exact serialized wire body (Z timestamps, GAP-C5)
        # so an idempotency replay is byte-identical to the live 201.
        _idempotency_store(
            db, user, idempotency_key, "POST /inspections", replay[1], 201,
            schemas.InspectionOut.model_validate(out).model_dump(mode="json"),
            insp.id)
    db.commit()
    response.headers["Location"] = f"/api/v1/inspections/{insp.id}"
    return out


@router.get("/inspections", response_model=schemas.CursorPageOut)
def list_inspections(cursor: str | None = None, limit: int = Query(25, ge=1, le=100),
                     status: str | None = None, area_id: uuid.UUID | None = None,
                     machine_id: uuid.UUID | None = None,
                     part_revision_id: uuid.UUID | None = None,
                     inspector_id: uuid.UUID | None = None,
                     submitted_from: datetime | None = None,
                     submitted_to: datetime | None = None,
                     date_from: datetime | None = None,
                     date_to: datetime | None = None,
                     search: str | None = Query(None, max_length=120),
                     barcode: str | None = None,
                     user: models.User = Depends(require_permission("inspections:read")),
                     db: Session = Depends(get_db)):
    query = db.query(models.Inspection).options(*_list_load_options())
    if not ({"inspections:review", "dashboard:read"} & user_permissions(user)):
        query = query.filter(models.Inspection.inspector_id == user.id)
    if status:
        statuses = [s.strip() for s in status.split(",")]
        invalid = [s for s in statuses if s not in models.INSPECTION_STATUSES]
        if invalid:
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown status: {invalid}",
                           {"fields": {"status": ["unknown value"]}})
        query = query.filter(models.Inspection.status.in_(statuses))
    if area_id:
        query = query.filter(models.Inspection.area_id == area_id)
    if machine_id:
        query = query.filter(models.Inspection.machine_id == machine_id)
    if part_revision_id:
        query = query.filter(models.Inspection.part_revision_id == part_revision_id)
    if inspector_id:
        query = query.filter(models.Inspection.inspector_id == inspector_id)
    # date_from/date_to are the register UI's names for the submitted range.
    effective_from = submitted_from or date_from
    effective_to = submitted_to or date_to
    if effective_from:
        query = query.filter(models.Inspection.submitted_at >= effective_from)
    if effective_to:
        query = query.filter(models.Inspection.submitted_at <= effective_to)
    if search and search.strip():
        # Server-side register search across the human identifiers shown in
        # the table. Escaped so %/_ in user input match literally.
        needle = "%" + search.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        query = (query
                 .join(models.Machine, models.Inspection.machine_id == models.Machine.id)
                 .join(models.ProductionArea, models.Inspection.area_id == models.ProductionArea.id)
                 .join(models.PartRevision, models.Inspection.part_revision_id == models.PartRevision.id)
                 .join(models.Part, models.PartRevision.part_id == models.Part.id)
                 .join(models.User, models.Inspection.inspector_id == models.User.id)
                 .filter(or_(
                     models.Inspection.inspection_number.ilike(needle, escape="\\"),
                     models.Inspection.batch_lot.ilike(needle, escape="\\"),
                     models.Machine.code.ilike(needle, escape="\\"),
                     models.Machine.name.ilike(needle, escape="\\"),
                     models.ProductionArea.name.ilike(needle, escape="\\"),
                     models.Part.part_number.ilike(needle, escape="\\"),
                     models.Part.name.ilike(needle, escape="\\"),
                     models.User.full_name.ilike(needle, escape="\\"),
                     models.User.username.ilike(needle, escape="\\"),
                 )).distinct())
    if barcode:
        # JOIN + DISTINCT: the barcode index drives the lookup (an EXISTS
        # made SQLite scan inspections in created order probing per row),
        # and DISTINCT collapses the duplicate if the same value sits
        # under two barcode types on one inspection (the old collection
        # joinedloads silently de-duplicated join duplicates).
        query = (query.join(models.InspectionBarcode)
                 .filter(models.InspectionBarcode.normalized_value ==
                         normalize_barcode(barcode)).distinct())
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.Inspection.created_at < cursor_created,
                                 (models.Inspection.created_at == cursor_created) &
                                 (models.Inspection.id < cursor_id)))
    rows = (query.order_by(models.Inspection.created_at.desc(), models.Inspection.id.desc())
            .limit(limit + 1).all())
    page = cursor_page(rows, limit,
                       lambda r: created_id_cursor(r.created_at, r.id))
    page["data"] = [inspection_out(db, r, detail=False) for r in page["data"]]
    return page


@router.get("/inspections/{inspection_id}", response_model=schemas.InspectionOut)
def get_inspection(inspection_id: uuid.UUID,
                   user: models.User = Depends(require_permission("inspections:read")),
                   db: Session = Depends(get_db)):
    return inspection_out(db, _get_visible(db, user, inspection_id))


@router.patch("/inspections/{inspection_id}", response_model=schemas.InspectionOut)
def patch_inspection(inspection_id: uuid.UUID, body: schemas.InspectionPatch,
                     user: models.User = Depends(require_permission("inspections:update")),
                     db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    if body.surface_grade_id and not db.query(models.SurfaceGrade).filter_by(
            id=body.surface_grade_id, is_active=True).first():
        raise ApiError(422, "VALIDATION_ERROR", "Unknown surface grade",
                       {"fields": {"surface_grade_id": ["not found"]}})
    for field in ("batch_lot", "surface_grade_id", "grade_note"):
        value = getattr(body, field)
        if value is not None:
            setattr(insp, field, value)
    insp.version += 1
    audit(db, user, "INSPECTION_UPDATED", "inspection", insp.id)
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.put("/inspections/{inspection_id}/checkpoints", response_model=schemas.InspectionOut)
def put_checkpoints(inspection_id: uuid.UUID, body: schemas.CheckpointResultsRequest,
                    user: models.User = Depends(require_permission("inspections:update")),
                    db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    by_cp = {r.checkpoint_id: r for r in insp.checkpoint_results}
    if len({i.checkpoint_id for i in body.results}) != len(body.results):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate checkpoint in payload",
                       {"fields": {"results": ["duplicate checkpoint_id"]}})
    # --- Gauge Calibration Tracker gate (backend-enforced, no bypass) ---
    # Validate EVERY gauge/measurement before mutating any row, so a
    # blocked (expired/inactive/unapproved) gauge never leaves a
    # partially-accepted measurement behind.
    existing_usage = {u.inspection_checkpoint_id: u for u in
                      db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
    planned = []  # (item, row, gauge|None, clear_usage)
    for item in body.results:
        row = by_cp.get(item.checkpoint_id)
        if not row:
            raise ApiError(422, "VALIDATION_ERROR", "Checkpoint not part of this inspection",
                           {"fields": {"checkpoint_id": [str(item.checkpoint_id)]}})
        snapshot = row.snapshot or {}
        has_result = item.result_value is not None or item.numeric_value is not None
        gauge_fields_sent = bool({"gauge_id", "gauge_code"} & item.model_fields_set)
        gauge = None
        clear_usage = False
        if gauge_fields_sent and (item.gauge_id or (item.gauge_code or "").strip()):
            if item.gauge_id:
                gauge = db.query(Gauge).filter_by(id=item.gauge_id).first()
            else:
                code = item.gauge_code.strip()
                gauge = (db.query(Gauge)
                         .filter(func.lower(Gauge.code) == code.lower())
                         .first()
                         or db.query(Gauge)
                         .filter(func.lower(Gauge.serial_number) == code.lower())
                         .first())
            if not gauge:
                raise ApiError(422, "GAUGE_NOT_FOUND",
                               "Gauge not found; scan or select a registered gauge",
                               {"fields": {"gauge_id": ["not found"]}})
            unit = item.measurement_unit or snapshot.get("unit") or gauge.range_unit
            # Expired -> exact blocking message; inactive / unapproved
            # type / range / out-of-range measurement likewise blocked.
            # Sole exception: re-saving the SAME unchanged measurement
            # that was already accepted while this gauge was valid keeps
            # its frozen snapshot (clients re-send the whole checklist);
            # any changed value is a new measurement and re-validates.
            prev = existing_usage.get(row.id)
            unchanged = (
                prev is not None and prev.gauge_id == gauge.id
                and (prev.snapshot or {}).get("calibration_status_at_use") == "VALID"
                and _same_measurement(prev.measurement_value, item.numeric_value))
            if not unchanged:
                validate_gauge_for_checkpoint(
                    gauge, snapshot, measurement_value=item.numeric_value,
                    measurement_unit=unit)
        elif gauge_fields_sent:
            clear_usage = True  # explicit null gauge = clear selection
        if gauge_required(snapshot) and has_result and gauge is None:
            kept = existing_usage.get(row.id) if not clear_usage else None
            if kept is None:
                raise ApiError(
                    422, "GAUGE_REQUIRED",
                    "This checkpoint requires a calibrated gauge; select "
                    "or scan a gauge before entering the measurement.",
                    {"fields": {"gauge_id": ["required for this checkpoint"]},
                     "checkpoint_id": str(item.checkpoint_id)})
            # Kept gauge from an earlier validated save: re-validate it
            # against the (possibly changed) measurement value, so an
            # out-of-range edit or a gauge expired/deactivated since
            # selection cannot slip through by omitting the gauge field.
            kept_gauge = db.query(Gauge).filter_by(id=kept.gauge_id).first()
            if kept_gauge is None:
                raise ApiError(422, "GAUGE_REQUIRED",
                               "This checkpoint requires a calibrated gauge; "
                               "select or scan a gauge before entering the "
                               "measurement.",
                               {"fields": {"gauge_id": ["required"]}})
            unit = item.measurement_unit or kept.measurement_unit \
                or snapshot.get("unit") or kept_gauge.range_unit
            if not _same_measurement(kept.measurement_value,
                                     item.numeric_value):
                validate_gauge_for_checkpoint(
                    kept_gauge, snapshot,
                    measurement_value=item.numeric_value,
                    measurement_unit=unit)
            gauge = kept_gauge
        planned.append((item, row, gauge, clear_usage))
    for item, row, gauge, clear_usage in planned:
        row.result_value = item.result_value
        row.numeric_value = item.numeric_value
        row.remark = item.remark
        if gauge is not None:
            unit = item.measurement_unit or (row.snapshot or {}).get("unit") \
                or gauge.range_unit
            prev = existing_usage.get(row.id)
            if prev is not None and prev.gauge_id == gauge.id and \
                    _same_measurement(prev.measurement_value,
                                      item.numeric_value) and \
                    (prev.snapshot or {}).get(
                        "calibration_status_at_use") == "VALID":
                pass  # unchanged accepted measurement: keep frozen snapshot
            else:
                record_usage(db, gauge=gauge, inspection_id=insp.id,
                             checkpoint_id=row.checkpoint_id,
                             inspection_checkpoint_id=row.id,
                             measurement_value=item.numeric_value,
                             measurement_unit=unit, used_by=user.id)
        elif clear_usage:
            db.query(GaugeUsage).filter_by(
                inspection_checkpoint_id=row.id).delete()
    insp.version += 1
    audit(db, user, "INSPECTION_CHECKPOINTS_UPDATED", "inspection", insp.id,
          after={"count": len(body.results)})
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.put("/inspections/{inspection_id}/barcodes", response_model=schemas.InspectionOut)
def put_barcodes(inspection_id: uuid.UUID, body: schemas.BarcodesRequest,
                 user: models.User = Depends(require_permission("inspections:update")),
                 db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    patterns = get_setting(db, "barcode.patterns", {}) or {}
    existing = {b.barcode_type: b for b in insp.barcodes}
    # Validate EVERY item before mutating any row (QA-11): a rejected
    # payload must never leave a partially-committed barcode behind.
    # scan_source itself is normalized/validated in the schema
    # (CAMERA -> SCAN, anything else 422 before we get here).
    seen_values: dict[str, str] = {}
    if len({i.barcode_type for i in body.barcodes}) != len(body.barcodes):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate barcode type in payload",
                       {"fields": {"barcode_type": ["duplicate type"]}})
    for item in body.barcodes:
        if item.barcode_type not in BARCODE_TYPES:
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown barcode type {item.barcode_type}",
                           {"fields": {"barcode_type": ["must be INTERNAL, EXTERNAL or BIN_CARD"]}})
        if item.scan_source == "MANUAL" and not (item.manual_reason or "").strip():
            raise ApiError(422, "VALIDATION_ERROR", "Manual barcode entry requires a reason",
                           {"fields": {"manual_reason": ["required for MANUAL entry"]}})
        normalized = normalize_barcode(item.value)
        if not normalized:
            raise ApiError(422, "VALIDATION_ERROR", "Barcode value is empty",
                           {"fields": {"value": ["empty"]}})
        if normalized in seen_values:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Same barcode value used for two barcode types",
                           {"fields": {"value": ["duplicate within inspection"]}})
        seen_values[normalized] = item.barcode_type
    for item in body.barcodes:
        normalized = normalize_barcode(item.value)
        valid_format = validate_barcode_format(normalized, patterns.get(item.barcode_type))
        duplicate = (db.query(models.InspectionBarcode)
                     .filter(models.InspectionBarcode.normalized_value == normalized,
                             models.InspectionBarcode.inspection_id != insp.id).first())
        validation = ("INVALID_FORMAT" if not valid_format
                      else "DUPLICATE_WARNING" if duplicate else "VALID")
        row = existing.get(item.barcode_type)
        if row is None:
            row = models.InspectionBarcode(inspection_id=insp.id,
                                           barcode_type=item.barcode_type,
                                           value=item.value, normalized_value=normalized)
            db.add(row)
        elif row.normalized_value != normalized:
            audit(db, user, "BARCODE_CORRECTED", "inspection", insp.id,
                  before={"type": item.barcode_type, "value": row.value},
                  after={"type": item.barcode_type, "value": item.value,
                         "reason": item.manual_reason})
            row.value = item.value
            row.normalized_value = normalized
        row.scan_source = item.scan_source
        row.manual_reason = item.manual_reason
        row.scanned_by = user.id
        row.scanned_at = item.scanned_at or utcnow()
        row.validation_status = validation
        row.validated_at = utcnow()
    insp.version += 1
    audit(db, user, "INSPECTION_BARCODES_UPDATED", "inspection", insp.id,
          after={"types": [b.barcode_type for b in body.barcodes]})
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.post("/inspections/{inspection_id}/submit", response_model=schemas.SubmitResponse)
def submit_inspection(inspection_id: uuid.UUID, body: schemas.SubmitRequest,
                      idempotency_key: str | None = Header(default=None),
                      user: models.User = Depends(require_permission("inspections:submit")),
                      db: Session = Depends(get_db)):
    replay = _idempotency_replay(db, user, idempotency_key,
                                 f"POST /inspections/{inspection_id}/submit",
                                 body.model_dump(mode="json"))
    if isinstance(replay, models.IdempotencyKey):
        return Response(content=json.dumps(replay.response_body),
                        status_code=replay.response_status, media_type="application/json")
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=insp.template_version_id).first()
    rule_set = tv.rule_set if tv else dict(models.DEFAULT_RULE_SET)

    cp_inputs = [{"code": r.checkpoint.code, "snapshot": r.snapshot or {},
                  "result_value": r.result_value,
                  "numeric_value": float(r.numeric_value) if r.numeric_value is not None else None}
                 for r in insp.checkpoint_results]
    barcode_inputs = [{"barcode_type": b.barcode_type, "normalized_value": b.normalized_value,
                       "validation_status": b.validation_status} for b in insp.barcodes]
    grade_code = insp.surface_grade.code if insp.surface_grade else None

    required_photo_cp = {r.checkpoint_id for r in insp.checkpoint_results
                         if (r.snapshot or {}).get("is_enabled") and (r.snapshot or {}).get("photo_required")}
    ready_photo_cp = {p.checkpoint_id for p in insp.photos if p.upload_status == "READY"}
    photos_ready = required_photo_cp.issubset(ready_photo_cp)
    if get_setting(db, "photos.allow_submit_with_pending", False):
        photos_ready = True

    result = calculate_status(cp_inputs, barcode_inputs, grade_code, rule_set,
                              required_photos_ready=photos_ready)
    # PRD FR-061 / AC-06 / BR-04 (QA-02): an NG checkpoint without remarks
    # blocks submit. Draft checkpoint saves stay permissive (offline
    # drafts may be half-filled); the submit gate is where it is enforced.
    missing = list(result["missing"])
    # Every required checkpoint of the template version must have a result
    # row (a missing row is as blocking as an UNSET verdict).
    if tv:
        present_cp = {r.checkpoint_id for r in insp.checkpoint_results}
        for cv in tv.checkpoint_versions:
            if cv.is_required and cv.checkpoint_id not in present_cp:
                code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
                if f"checkpoint:{code}" not in missing:
                    missing.append(f"checkpoint:{code}")
    # INTERNAL / EXTERNAL / BIN_CARD barcode photos are mandatory evidence.
    ready_photo_types = {p.photo_type for p in insp.photos
                         if p.upload_status == "READY"}
    for btype, ptype in BARCODE_PHOTO_TYPES.items():
        if ptype not in ready_photo_types:
            missing.append(f"barcode_photo:{btype}")
    for r in insp.checkpoint_results:
        snapshot = r.snapshot or {}
        if not (snapshot.get("is_enabled") or snapshot.get("is_required")):
            continue
        verdict = evaluate_checkpoint(
            snapshot, r.result_value,
            float(r.numeric_value) if r.numeric_value is not None else None)
        if verdict == "NG" and not (r.remark or "").strip():
            missing.append(f"remark:{r.checkpoint.code}")
    for b in insp.barcodes:
        if b.scan_source == "MANUAL" and not (b.manual_reason or "").strip():
            missing.append(f"manual_reason:{b.barcode_type}")
    # Gauge gate at submit (defense in depth behind the checkpoint-save
    # gate): a gauge-required checkpoint with a result must carry a
    # usage snapshot that was VALID when the measurement was accepted.
    # Validity is judged from the frozen snapshot, so a gauge expiring
    # after a valid measurement does not retroactively block submit,
    # and a renewal never rewrites the historical snapshot.
    usage_by_cp = {u.inspection_checkpoint_id: u for u in
                   db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
    for r in insp.checkpoint_results:
        if not gauge_required(r.snapshot):
            continue
        if r.result_value is None and r.numeric_value is None:
            continue  # UNSET handling above already blocks if required
        usage = usage_by_cp.get(r.id)
        if usage is None or (usage.snapshot or {}).get(
                "calibration_status_at_use") != "VALID":
            missing.append(f"gauge:{r.checkpoint.code}")
    if missing:
        raise ApiError(422, "INCOMPLETE_INSPECTION",
                       "Inspection is incomplete; complete missing items before submit",
                       {"missing": missing})

    # Persist verdicts + snapshot already stored; assign number; advance state
    for r in insp.checkpoint_results:
        r.verdict = result["verdicts"].get(r.checkpoint.code, "UNSET")
    if not insp.inspection_number:
        year = utcnow().year
        count = (db.query(func.count(models.Inspection.id))
                 .filter(models.Inspection.inspection_number.like(f"FPA-{year}-%")).scalar() or 0)
        insp.inspection_number = f"FPA-{year}-{count + 1:06d}"
    insp.status = result["status"]  # backend-calculated; client status never trusted
    insp.status_reasons = result["reasons"]
    insp.rule_set_version = tv.rule_set_version if tv else None
    insp.status_inputs_hash = inputs_hash(cp_inputs, barcode_inputs, grade_code,
                                          insp.rule_set_version)
    insp.submitted_at = utcnow()
    insp.version += 1
    audit(db, user, "INSPECTION_SUBMITTED", "inspection", insp.id,
          after={"status": insp.status, "inspection_number": insp.inspection_number,
                 "reasons": [r["code"] for r in result["reasons"]]})

    if insp.status in ("REJECTED", "UNDER_REVIEW"):
        notify_role(db, "QUALITY_ENGINEER",
                    "INSPECTION_REJECTED" if insp.status == "REJECTED" else "REVIEW_REQUESTED",
                    f"FPA {insp.inspection_number} {insp.status.replace('_', ' ').lower()}",
                    f"Machine {insp.machine.code if insp.machine else ''} inspection "
                    f"{insp.inspection_number} needs Quality review.",
                    entity_type="inspection", entity_id=insp.id,
                    dedupe_prefix=f"submit:{insp.id}:{insp.version}",
                    exclude_user_id=user.id)
    notify(db, user.id, "INSPECTION_SUBMITTED", f"FPA {insp.inspection_number} submitted",
           f"Status calculated by system: {insp.status}",
           entity_type="inspection", entity_id=insp.id,
           dedupe_key=f"submitted:{insp.id}:{insp.version}")

    out = {"id": str(insp.id), "inspection_number": insp.inspection_number,
           "status": insp.status, "status_reasons": insp.status_reasons,
           # Z-suffixed UTC so live and idempotency-replayed responses are
           # byte-identical (QA-12 observation, GAP-C5).
           "submitted_at": utc_iso(insp.submitted_at), "version": insp.version}
    if isinstance(replay, tuple):
        _idempotency_store(db, user, idempotency_key,
                           f"POST /inspections/{inspection_id}/submit",
                           replay[1], 200, out, insp.id)
    # Advanced Quality Intelligence: automatic repeat-defect detection on
    # submit. Detection failure must never fail the submission itself.
    try:
        db.flush()
        from .intelligence.defect_detection import run_detection
        with db.begin_nested():
            run_detection(db, machine_id=insp.machine_id, actor=user)
    except Exception:
        pass  # savepoint rolled back; submission proceeds, detection retries later
    db.commit()
    return out


@router.delete("/inspections/{inspection_id}", response_model=schemas.MessageOut)
def delete_inspection(inspection_id: uuid.UUID,
                      user: models.User = Depends(require_permission("inspections:delete")),
                      db: Session = Depends(get_db)):
    insp = _get_visible(db, user, inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can delete a draft")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Only DRAFT inspections can be deleted; history is preserved")
    audit(db, user, "INSPECTION_DRAFT_DELETED", "inspection", insp.id)
    db.query(GaugeUsage).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionCheckpoint).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionBarcode).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionPhoto).filter_by(inspection_id=insp.id).delete()
    db.delete(insp)
    db.commit()
    return {"message": "Draft deleted"}


@router.get("/inspections/{inspection_id}/revisions", response_model=list[dict])
def list_revisions(inspection_id: uuid.UUID,
                   user: models.User = Depends(require_permission("inspections:read")),
                   db: Session = Depends(get_db)):
    insp = _get_visible(db, user, inspection_id)
    rows = (db.query(models.InspectionRevision)
            .filter(or_(models.InspectionRevision.inspection_id == insp.id,
                        models.InspectionRevision.superseding_inspection_id == insp.id))
            .order_by(models.InspectionRevision.created_at).all())
    return [{"id": str(r.id), "inspection_id": str(r.inspection_id),
             "superseding_inspection_id": str(r.superseding_inspection_id) if r.superseding_inspection_id else None,
             "revision_number": r.revision_number, "reason": r.reason,
             "status": r.status, "created_at": utc_iso(r.created_at)} for r in rows]


@router.post("/inspections/barcode-lookup", response_model=schemas.CursorPageOut)
def barcode_lookup(value: str = Query(...),
                   limit: int = Query(50, ge=1, le=100),
                   cursor: str | None = None,
                   user: models.User = Depends(require_permission("inspections:review")),
                   db: Session = Depends(get_db)):
    # Real keyset cursor (GAP-C6), newest first like GET /inspections.
    # Same barcode value on several inspections (DUPLICATE_WARNING
    # traceability) pages instead of silently truncating at 50.
    normalized = normalize_barcode(value)
    query = (db.query(models.Inspection)
             .join(models.InspectionBarcode)
             .filter(models.InspectionBarcode.normalized_value == normalized)
             .distinct()
             .options(*_list_load_options(),
                      joinedload(models.Inspection.checkpoint_results)
                      .joinedload(models.InspectionCheckpoint.checkpoint),
                      joinedload(models.Inspection.barcodes),
                      joinedload(models.Inspection.photos),
                      joinedload(models.Inspection.surface_grade)))
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.Inspection.created_at < cursor_created,
                                 (models.Inspection.created_at == cursor_created) &
                                 (models.Inspection.id < cursor_id)))
    rows = (query.order_by(models.Inspection.created_at.desc(),
                           models.Inspection.id.desc())
            .limit(limit + 1).all())
    page = cursor_page(rows, limit,
                       lambda r: created_id_cursor(r.created_at, r.id))
    # Traceability lookup returns the full record: barcodes, checkpoints
    # and photos included (detail=True), not the list summary shape.
    page["data"] = [inspection_out(db, r, detail=True) for r in page["data"]]
    return page


# ---------------- Photos ----------------
@router.post("/inspections/{inspection_id}/photos", response_model=schemas.PhotoOut,
             status_code=201)
def create_photo(inspection_id: uuid.UUID, body: schemas.PhotoCreateRequest,
                 response: Response,
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id)
    if body.photo_type not in PHOTO_TYPES:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Unknown photo_type {body.photo_type}",
                       {"fields": {"photo_type": [f"must be one of {list(PHOTO_TYPES)}"]}})
    if body.photo_type == "CHECKPOINT" and not body.checkpoint_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Checkpoint photos must be linked to a checkpoint_id",
                       {"fields": {"checkpoint_id": ["required for CHECKPOINT photos"]}})
    if body.checkpoint_id and body.checkpoint_id not in {
            r.checkpoint_id for r in insp.checkpoint_results}:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Checkpoint is not part of this inspection",
                       {"fields": {"checkpoint_id": ["not part of inspection"]}})
    if body.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"content_type": ["invalid"]}})
    photo_id = body.id or uuid.uuid4()
    existing = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if existing:
        if existing.inspection_id != insp.id:
            raise ApiError(409, "CONFLICT",
                           "Photo id already exists on another inspection")
        response.headers["Location"] = f"/api/v1/photos/{existing.id}"
        return _photo_out(existing)
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[body.content_type]
    photo = models.InspectionPhoto(
        id=photo_id, inspection_id=insp.id, checkpoint_id=body.checkpoint_id,
        photo_type=body.photo_type, object_key=f"inspections/{insp.id}/{photo_id}.{ext}",
        content_type=body.content_type, caption=body.caption,
        captured_at=body.captured_at, uploaded_by=user.id,
        upload_status="PENDING_UPLOAD")
    db.add(photo)
    audit(db, user, "PHOTO_UPLOAD_STARTED", "inspection", insp.id,
          after={"photo_id": str(photo_id), "photo_type": body.photo_type})
    db.commit()
    db.refresh(photo)
    out = _photo_out(photo)
    out["upload_url"] = f"/api/v1/photos/{photo.id}/upload"
    response.headers["Location"] = f"/api/v1/photos/{photo.id}"
    return out


def _photo_out(p: models.InspectionPhoto) -> dict:
    return {"id": p.id, "inspection_id": p.inspection_id,
            "checkpoint_id": p.checkpoint_id, "photo_type": p.photo_type,
            "content_type": p.content_type, "size_bytes": p.size_bytes,
            "sha256": p.sha256, "upload_status": p.upload_status,
            "caption": p.caption, "upload_url": None, "created_at": p.created_at}


@router.post("/photos/{photo_id}/upload", response_model=schemas.PhotoOut)
def upload_photo(photo_id: uuid.UUID, file: UploadFile = File(...),
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can upload evidence")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos can only be added to DRAFT inspections")
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR", "Photo too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"file": ["invalid content type"]}})
    # Magic-byte check (do not trust declared content type alone)
    magic_ok = (content[:3] == b"\xff\xd8\xff" or content[:8] == b"\x89PNG\r\n\x1a\n"
                or (content[:4] == b"RIFF" and content[8:12] == b"WEBP"))
    if not magic_ok:
        photo.upload_status = "QUARANTINED"
        audit(db, user, "PHOTO_QUARANTINED", "inspection", insp.id,
              after={"photo_id": str(photo_id), "reason": "magic byte mismatch"})
        db.commit()
        raise ApiError(422, "VALIDATION_ERROR", "File content is not a valid image",
                       {"fields": {"file": ["invalid image content"]}})
    with open(storage_path(photo.object_key), "wb") as fh:
        fh.write(content)
    photo.size_bytes = len(content)
    photo.sha256 = hashlib.sha256(content).hexdigest()
    photo.upload_status = "READY"
    photo.finalized_at = utcnow()
    audit(db, user, "PHOTO_UPLOADED", "inspection", insp.id,
          after={"photo_id": str(photo_id), "size_bytes": len(content)})
    db.commit()
    db.refresh(photo)
    return _photo_out(photo)


@router.post("/photos/{photo_id}/finalize", response_model=schemas.PhotoOut)
def finalize_photo(photo_id: uuid.UUID,
                   user: models.User = Depends(require_permission("photos:upload")),
                   db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can finalize evidence")
    if insp.status != "DRAFT":
        # BH-06: submitted evidence is immutable.
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos of submitted inspections cannot be finalized")
    path = os.path.join(settings.storage_dir, photo.object_key)
    if photo.upload_status == "PENDING_UPLOAD" and os.path.exists(path):
        photo.upload_status = "READY"
        photo.finalized_at = utcnow()
        db.commit()
        db.refresh(photo)
    return _photo_out(photo)


@router.get("/photos/{photo_id}/download-url", response_model=schemas.DownloadUrlOut)
def photo_download_url(photo_id: uuid.UUID,
                       user: models.User = Depends(require_permission("inspections:read")),
                       db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    _get_visible(db, user, photo.inspection_id)
    return {"url": f"/api/v1/photos/{photo.id}/content", "expires_in_seconds": 900}


@router.get("/photos/{photo_id}/content")
def photo_content(photo_id: uuid.UUID,
                  user: models.User = Depends(require_permission("inspections:read")),
                  db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo or photo.upload_status != "READY":
        raise ApiError(404, "NOT_FOUND", "Photo not available")
    _get_visible(db, user, photo.inspection_id)
    path = os.path.join(settings.storage_dir, photo.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Photo file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    return Response(content=content, media_type=photo.content_type,
                    headers={"Content-Disposition": f'inline; filename="{photo.id}"',
                             "X-Content-Type-Options": "nosniff"})


@router.delete("/photos/{photo_id}", response_model=schemas.MessageOut)
def delete_photo(photo_id: uuid.UUID,
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can delete evidence")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos of submitted inspections cannot be deleted")
    audit(db, user, "PHOTO_DELETED", "inspection", insp.id,
          after={"photo_id": str(photo_id)})
    db.delete(photo)
    db.commit()
    return {"message": "Photo deleted"}


# ---------------- Reviews ----------------
@router.get("/reviews/queue", response_model=schemas.CursorPageOut)
def review_queue(status: str = "REJECTED,UNDER_REVIEW",
                 limit: int = Query(25, ge=1, le=100),
                 cursor: str | None = None,
                 user: models.User = Depends(require_permission("inspections:review")),
                 db: Session = Depends(get_db)):
    # Real keyset cursor (GAP-C6). FIFO order is preserved:
    # (submitted_at, created_at, id) ascending, NULL submitted_at
    # first (SQLite/Postgres ASC default for the queue's statuses is
    # non-null in practice; drafts only appear if explicitly asked).
    statuses = [s.strip() for s in status.split(",")]
    query = (db.query(models.Inspection)
             .options(*_list_load_options())
             .filter(models.Inspection.status.in_(statuses)))
    if cursor:
        parts = decode_cursor(cursor)
        try:
            submitted_raw, created_raw, id_raw = parts
            cursor_submitted = (datetime.fromisoformat(submitted_raw)
                                if submitted_raw else None)
            cursor_created = datetime.fromisoformat(created_raw)
            cursor_id = uuid.UUID(id_raw)
        except Exception:
            raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                           {"fields": {"cursor": ["invalid"]}})
        after_tiebreak = or_(
            models.Inspection.created_at > cursor_created,
            (models.Inspection.created_at == cursor_created) &
            (models.Inspection.id > cursor_id))
        if cursor_submitted is None:
            query = query.filter(or_(
                models.Inspection.submitted_at.is_not(None),
                models.Inspection.submitted_at.is_(None) & after_tiebreak))
        else:
            query = query.filter(or_(
                models.Inspection.submitted_at > cursor_submitted,
                (models.Inspection.submitted_at == cursor_submitted) &
                after_tiebreak))
    rows = (query.order_by(models.Inspection.submitted_at.asc(),
                           models.Inspection.created_at.asc(),
                           models.Inspection.id.asc())
            .limit(limit + 1).all())
    page = cursor_page(
        rows, limit,
        lambda r: encode_cursor(
            r.submitted_at.isoformat() if r.submitted_at else "",
            r.created_at.isoformat(), str(r.id)))
    page["data"] = [inspection_out(db, r, detail=False) for r in page["data"]]
    return page


@router.post("/inspections/{inspection_id}/reviews", response_model=schemas.ReviewResponse)
def review_inspection(inspection_id: uuid.UUID, body: schemas.ReviewRequest,
                      user: models.User = Depends(require_permission("inspections:review")),
                      db: Session = Depends(get_db)):
    insp = _load_inspection(db, inspection_id)
    if not insp:
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    action = body.action.upper()
    if action not in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION", "CLOSE",
                      "ESCALATE", "COMMENT"):
        raise ApiError(422, "VALIDATION_ERROR", f"Unknown review action {action}",
                       {"fields": {"action": ["unknown"]}})
    four_eyes = get_setting(db, "review.four_eyes", True)
    if four_eyes and insp.inspector_id == user.id and action != "COMMENT":
        raise ApiError(403, "FORBIDDEN",
                       "Four-eyes rule: reviewer cannot be the inspector who submitted")
    from_status = insp.status
    revision_id = None
    transitions = {
        "APPROVE": ({"UNDER_REVIEW", "REJECTED"}, "APPROVED"),
        "REJECT_CONFIRM": ({"UNDER_REVIEW", "REJECTED"}, "REJECTED"),
        "ESCALATE": ({"REJECTED"}, "UNDER_REVIEW"),
        "CLOSE": ({"APPROVED", "REJECTED", "UNDER_REVIEW"}, "CLOSED"),
        "REQUEST_REVISION": ({"REJECTED", "UNDER_REVIEW"}, None),
        "COMMENT": (set(models.INSPECTION_STATUSES), None),
    }
    allowed_from, to_status = transitions[action]
    if from_status not in allowed_from:
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Cannot {action} an inspection in {from_status} state")
    if action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION", "CLOSE") and not (body.comment or "").strip():
        raise ApiError(422, "VALIDATION_ERROR", "Review comment is required",
                       {"fields": {"comment": ["required"]}})
    if action == "APPROVE":
        # Same completeness gate as submit: no approval with UNSET/missing
        # required verdicts or missing barcode evidence photos.
        missing = _approval_missing(db, insp)
        if missing:
            raise ApiError(422, "INCOMPLETE_INSPECTION",
                           "Inspection is incomplete; it cannot be approved "
                           "until missing items are completed",
                           {"missing": missing})

    if action == "REQUEST_REVISION":
        open_revision = (db.query(models.InspectionRevision)
                         .filter_by(inspection_id=insp.id, status="IN_PROGRESS")
                         .first())
        if open_revision:
            # BH-08: one open correction at a time; second request is a
            # clean 409, never a unique-constraint 500.
            raise ApiError(409, "CONFLICT",
                           "A correction revision is already in progress")
        # New draft record pre-filled from original; original immutable (LLD §6)
        new_insp = models.Inspection(
            machine_id=insp.machine_id, area_id=insp.area_id,
            part_revision_id=insp.part_revision_id,
            template_version_id=insp.template_version_id,
            inspector_id=insp.inspector_id, status="DRAFT",
            surface_grade_id=insp.surface_grade_id, batch_lot=insp.batch_lot,
            revision_number=insp.revision_number + 1)
        db.add(new_insp)
        db.flush()
        old_usage = {u.inspection_checkpoint_id: u for u in
                     db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
        for r in insp.checkpoint_results:
            new_row = models.InspectionCheckpoint(
                inspection_id=new_insp.id, checkpoint_id=r.checkpoint_id,
                checkpoint_version_id=r.checkpoint_version_id, snapshot=dict(r.snapshot or {}),
                result_value=r.result_value, numeric_value=r.numeric_value,
                remark=r.remark, verdict="UNSET")
            db.add(new_row)
            db.flush()
            prev_usage = old_usage.get(r.id)
            if prev_usage is not None:
                db.add(GaugeUsage(
                    gauge_id=prev_usage.gauge_id, inspection_id=new_insp.id,
                    checkpoint_id=r.checkpoint_id,
                    inspection_checkpoint_id=new_row.id,
                    calibration_record_id=prev_usage.calibration_record_id,
                    measurement_value=prev_usage.measurement_value,
                    measurement_unit=prev_usage.measurement_unit,
                    snapshot=dict(prev_usage.snapshot or {}),
                    used_by=prev_usage.used_by, used_at=prev_usage.used_at))
        for b in insp.barcodes:
            db.add(models.InspectionBarcode(
                inspection_id=new_insp.id, barcode_type=b.barcode_type, value=b.value,
                normalized_value=b.normalized_value, scan_source=b.scan_source,
                manual_reason=b.manual_reason, scanned_by=b.scanned_by,
                scanned_at=b.scanned_at,
                validation_status=b.validation_status))
        db.add(models.InspectionRevision(
            inspection_id=insp.id, superseding_inspection_id=new_insp.id,
            revision_number=new_insp.revision_number, requested_by=user.id,
            reason=body.comment, status="IN_PROGRESS"))
        revision_id = new_insp.id
        to_status = from_status
        notify(db, insp.inspector_id, "CORRECTION_REQUESTED",
               f"Correction requested for {insp.inspection_number}",
               body.comment, entity_type="inspection", entity_id=new_insp.id,
               dedupe_key=f"revision:{new_insp.id}")
    elif action == "COMMENT":
        to_status = from_status
    else:
        insp.status = to_status
        if to_status == "CLOSED":
            insp.closed_at = utcnow()
        insp.version += 1
        notify(db, insp.inspector_id,
               "INSPECTION_APPROVED" if to_status == "APPROVED"
               else "INSPECTION_REJECTED" if to_status == "REJECTED" else "REVIEW_UPDATED",
               f"FPA {insp.inspection_number}: {to_status.replace('_', ' ').lower()}",
               body.comment or f"Quality review action: {action}",
               entity_type="inspection", entity_id=insp.id,
               dedupe_key=f"review:{insp.id}:{insp.version}:{action}")

    review = models.QualityReview(
        inspection_id=insp.id, reviewer_id=user.id, action=action,
        from_status=from_status, to_status=to_status,
        reason_code=body.reason_code, comment=body.comment)
    db.add(review)
    db.flush()
    audit(db, user, f"REVIEW_{action}", "inspection", insp.id,
          before={"status": from_status}, after={"status": to_status})
    db.commit()
    return {"inspection_id": insp.id, "from_status": from_status,
            "to_status": to_status, "review_id": review.id,
            "revision_inspection_id": revision_id}


@router.post("/inspections/{inspection_id}/close", response_model=schemas.ReviewResponse)
def close_inspection(inspection_id: uuid.UUID, body: schemas.ReviewRequest,
                     user: models.User = Depends(require_permission("inspections:review")),
                     db: Session = Depends(get_db)):
    body.action = "CLOSE"
    return review_inspection(inspection_id, body, user, db)
