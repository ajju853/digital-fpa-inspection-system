"""Gauge Calibration Tracker routes.

RBAC (backend-enforced; UI hiding is only clarity):
- gauges:read   — list / detail / scan-lookup / calibration history /
                  certificate download. Granted to every role so an
                  inspector can select a gauge and see its status.
- gauges:manage — register / edit / deactivate gauges, calibration
                  renewals, certificate uploads, expiry reminders,
                  expired + upcoming reports, usage history.
                  Quality Manager + Administrator only (permissions.py);
                  inspectors and Quality Engineers cannot create/edit
                  gauges, and nobody has an expired-gauge bypass.

Calibration dates / certificate numbers change ONLY through
POST /gauges/{id}/calibrations (append-only history); PATCH rejects
those fields (extra=forbid) so history cannot be rewritten in place.
"""
import hashlib
import os
import re
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import ApiError, require_permission
from .gauge_models import Gauge, GaugeCalibrationRecord, GaugeUsage
from .gauge_service import (STATUS_EXPIRED, STATUS_VALID,
                            calibration_record_out, calibration_status,
                            gauge_out, today_utc, usage_out)
from .routers_master import storage_path
from .serializers import get_setting
from .services import audit, notify
from .upload_validation import InvalidImageError, validate_image_bytes

router = APIRouter(tags=["gauges"])
settings = get_settings()

CERTIFICATE_TYPES = {"application/pdf": "pdf", "image/jpeg": "jpg",
                     "image/png": "png"}


class GaugeCreate(schemas.RequestModel):
    code: str
    name: str
    gauge_type: str
    serial_number: str | None = None
    range_min: float | None = Field(default=None, allow_inf_nan=False)
    range_max: float | None = Field(default=None, allow_inf_nan=False)
    range_unit: str | None = None
    resolution: float | None = Field(default=None, allow_inf_nan=False)
    resolution_unit: str | None = None
    # Optional initial calibration; all three together or none.
    certificate_number: str | None = None
    last_calibration_date: date | None = None
    calibration_due_date: date | None = None
    calibrated_by: str | None = None
    is_active: bool = True
    notes: str | None = None

    @field_validator("code", "name", "gauge_type", mode="before")
    @classmethod
    def _required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("must not be empty")
        return value


class GaugePatch(schemas.RequestModel):
    name: str | None = None
    gauge_type: str | None = None
    serial_number: str | None = None
    range_min: float | None = Field(default=None, allow_inf_nan=False)
    range_max: float | None = Field(default=None, allow_inf_nan=False)
    range_unit: str | None = None
    resolution: float | None = Field(default=None, allow_inf_nan=False)
    resolution_unit: str | None = None
    is_active: bool | None = None
    notes: str | None = None
    expected_version: int | None = None


class CalibrationCreate(schemas.RequestModel):
    certificate_number: str
    calibration_date: date
    due_date: date
    calibrated_by: str | None = None
    notes: str | None = None

    @field_validator("certificate_number", mode="before")
    @classmethod
    def _cert(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("certificate_number must not be empty")
        return value


class ReminderRun(schemas.RequestModel):
    # Reminder window is company configuration, never an assumed
    # calibration interval: pass it, or set gauges.reminder_window_days.
    within_days: int | None = Field(default=None, ge=0, le=3650)


def _get_gauge(db: Session, gauge_id: uuid.UUID) -> Gauge:
    gauge = db.query(Gauge).filter_by(id=gauge_id).first()
    if not gauge:
        raise ApiError(404, "NOT_FOUND", "Gauge not found")
    return gauge


def _validate_gauge_fields(db: Session, values: dict,
                           exclude_id: uuid.UUID | None = None) -> None:
    if values.get("range_min") is not None and values.get("range_max") is not None \
            and values["range_min"] > values["range_max"]:
        raise ApiError(422, "VALIDATION_ERROR", "range_min must be <= range_max",
                       {"fields": {"range_min": ["greater than range_max"]}})
    if values.get("resolution") is not None and values["resolution"] <= 0:
        raise ApiError(422, "VALIDATION_ERROR", "resolution must be positive",
                       {"fields": {"resolution": ["must be > 0"]}})
    for field in ("code", "serial_number"):
        value = (values.get(field) or "").strip() if values.get(field) else None
        if not value:
            continue
        # Case-insensitive: scan lookup matches code/serial
        # case-insensitively, so case-variant duplicates would make
        # lookup ambiguous.
        query = db.query(Gauge).filter(
            func.lower(getattr(Gauge, field)) == value.lower())
        if exclude_id:
            query = query.filter(Gauge.id != exclude_id)
        if query.first():
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Gauge {field} already exists",
                           {"fields": {field: ["duplicate"]}})


def _apply_calibration(db: Session, gauge: Gauge, *, certificate_number: str,
                       calibration_date: date, due_date: date,
                       calibrated_by: str | None, notes: str | None,
                       user: models.User) -> GaugeCalibrationRecord:
    if due_date < calibration_date:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Calibration due date must be on/after the "
                       "calibration date",
                       {"fields": {"due_date": ["before calibration_date"]}})
    record = GaugeCalibrationRecord(
        gauge_id=gauge.id, certificate_number=certificate_number.strip(),
        calibration_date=calibration_date, due_date=due_date,
        calibrated_by=calibrated_by, notes=notes, recorded_by=user.id)
    db.add(record)
    # Denormalised current-calibration copy follows the newest record by
    # calibration date; back-filling an older record must not regress it.
    if gauge.last_calibration_date is None or \
            calibration_date >= gauge.last_calibration_date:
        gauge.certificate_number = record.certificate_number
        gauge.last_calibration_date = calibration_date
        gauge.calibration_due_date = due_date
    gauge.version += 1
    gauge.updated_by = user.id
    db.flush()
    return record


# ---------------- Reports / lookup (before /gauges/{id}) ----------------
@router.get("/gauges/expired", response_model=schemas.PageOut)
def expired_gauges(page: int = Query(1, ge=1),
                   page_size: int = Query(50, ge=1, le=200),
                   include_inactive: bool = False,
                   user: models.User = Depends(require_permission("gauges:manage")),
                   db: Session = Depends(get_db)):
    """Expired-gauge report (QM/Admin): calibration due date has passed."""
    query = db.query(Gauge).filter(
        Gauge.calibration_due_date.is_not(None),
        Gauge.calibration_due_date < today_utc())
    if not include_inactive:
        query = query.filter(Gauge.is_active.is_(True))
    total = query.count()
    rows = (query.order_by(Gauge.calibration_due_date, Gauge.code)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [gauge_out(g) for g in rows], "total": total,
            "page": page, "page_size": page_size}


@router.get("/gauges/upcoming", response_model=schemas.PageOut)
def upcoming_gauges(within_days: int = Query(..., ge=0, le=3650),
                    page: int = Query(1, ge=1),
                    page_size: int = Query(50, ge=1, le=200),
                    user: models.User = Depends(require_permission("gauges:manage")),
                    db: Session = Depends(get_db)):
    """Upcoming-calibration report (QM/Admin): active gauges due within
    the caller-supplied window (inclusive), soonest first. The window is
    a report parameter, not an assumed calibration interval."""
    horizon = today_utc() + timedelta(days=within_days)
    query = db.query(Gauge).filter(
        Gauge.is_active.is_(True),
        Gauge.calibration_due_date.is_not(None),
        Gauge.calibration_due_date >= today_utc(),
        Gauge.calibration_due_date <= horizon)
    total = query.count()
    rows = (query.order_by(Gauge.calibration_due_date, Gauge.code)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [gauge_out(g) for g in rows], "total": total,
            "page": page, "page_size": page_size}


@router.get("/gauges/lookup", response_model=dict)
def lookup_gauge(code: str = Query(..., min_length=1, max_length=128),
                 user: models.User = Depends(require_permission("gauges:read")),
                 db: Session = Depends(get_db)):
    """Scan/select lookup by gauge code or serial number. Returns the
    derived status so the client can block expired gauges with the exact
    message; the server re-validates on measurement save regardless."""
    needle = code.strip()
    gauge = (db.query(Gauge)
             .filter(or_(func.lower(Gauge.code) == needle.lower(),
                         func.lower(Gauge.serial_number) == needle.lower()))
             .first())
    if not gauge:
        raise ApiError(404, "NOT_FOUND", f"No gauge found for code '{needle}'")
    return gauge_out(gauge)


@router.post("/gauges/reminders/run", response_model=dict)
def run_expiry_reminders(body: ReminderRun,
                         user: models.User = Depends(
                             require_permission("gauges:manage")),
                         db: Session = Depends(get_db)):
    """Create in-app expiry reminders for Quality Managers + Admins.

    Idempotent: dedupe_key per gauge + due date + kind, so re-running
    never duplicates a notification. No external notification is sent.
    """
    within = body.within_days
    if within is None:
        configured = get_setting(db, "gauges.reminder_window_days", None)
        if configured is None:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Reminder window not configured: pass within_days or set "
                "the gauges.reminder_window_days setting",
                {"fields": {"within_days": ["required"]}})
        within = int(configured)
    today = today_utc()
    horizon = today + timedelta(days=within)
    gauges = (db.query(Gauge)
              .filter(Gauge.is_active.is_(True),
                      Gauge.calibration_due_date.is_not(None),
                      Gauge.calibration_due_date <= horizon)
              .order_by(Gauge.calibration_due_date, Gauge.code).all())
    recipients = (db.query(models.User)
                  .join(models.UserRole, models.UserRole.user_id == models.User.id)
                  .join(models.Role, models.Role.id == models.UserRole.role_id)
                  .filter(models.Role.code.in_(
                      ("QUALITY_MANAGER", "ADMINISTRATOR")),
                      models.User.is_active.is_(True))
                  .distinct().all())
    created = 0
    flagged = []
    for gauge in gauges:
        expired = gauge.calibration_due_date < today
        kind = "GAUGE_CALIBRATION_EXPIRED" if expired else "GAUGE_CALIBRATION_DUE"
        title = (f"Gauge {gauge.code} calibration expired" if expired
                 else f"Gauge {gauge.code} calibration due soon")
        body_text = (f"Gauge {gauge.code} ({gauge.name}) calibration "
                     f"{'expired on' if expired else 'is due on'} "
                     f"{gauge.calibration_due_date.isoformat()} "
                     f"(certificate {gauge.certificate_number or '—'}). "
                     + ("It cannot be used for inspections until renewed."
                        if expired else "Plan recalibration."))
        flagged.append({"gauge_id": str(gauge.id), "code": gauge.code,
                        "calibration_status": calibration_status(gauge),
                        "calibration_due_date":
                            gauge.calibration_due_date.isoformat()})
        for recipient in recipients:
            dedupe = (f"gauge-expiry:{gauge.id}:"
                      f"{gauge.calibration_due_date.isoformat()}:"
                      f"{kind}:{recipient.id}")
            if notify(db, recipient.id, kind, title, body_text,
                      entity_type="gauge", entity_id=gauge.id,
                      dedupe_key=dedupe) is None:
                continue  # dedupe: already notified for this event
            created += 1
    audit(db, user, "GAUGE_REMINDERS_RUN", "gauge", None,
          after={"within_days": within, "gauges_flagged": len(flagged),
                 "notifications_created": created})
    db.commit()
    return {"within_days": within, "gauges_flagged": flagged,
            "notifications_created": created,
            "recipients": len(recipients)}


# ---------------- Master data CRUD ----------------
@router.get("/gauges", response_model=schemas.PageOut)
def list_gauges(page: int = Query(1, ge=1),
                page_size: int = Query(50, ge=1, le=200),
                q: str | None = None, gauge_type: str | None = None,
                is_active: bool | None = None, status: str | None = None,
                user: models.User = Depends(require_permission("gauges:read")),
                db: Session = Depends(get_db)):
    query = db.query(Gauge)
    if is_active is not None:
        query = query.filter(Gauge.is_active.is_(is_active))
    if gauge_type:
        query = query.filter(func.lower(Gauge.gauge_type) == gauge_type.lower())
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Gauge.code.ilike(like), Gauge.name.ilike(like),
                                 Gauge.serial_number.ilike(like),
                                 Gauge.gauge_type.ilike(like)))
    rows = query.order_by(Gauge.code).all()
    if status:
        wanted = status.strip().upper()
        if wanted not in (STATUS_VALID, STATUS_EXPIRED, "INACTIVE",
                          "NO_CALIBRATION"):
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown status: {status}",
                           {"fields": {"status": ["unknown value"]}})
        rows = [g for g in rows if calibration_status(g) == wanted]
    total = len(rows)
    page_rows = rows[(page - 1) * page_size: page * page_size]
    return {"data": [gauge_out(g) for g in page_rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/gauges", response_model=dict, status_code=201)
def create_gauge(body: GaugeCreate, response: Response,
                 user: models.User = Depends(require_permission("gauges:manage")),
                 db: Session = Depends(get_db)):
    values = body.model_dump()
    _validate_gauge_fields(db, values)
    initial = [body.certificate_number, body.last_calibration_date,
               body.calibration_due_date]
    if any(v is not None for v in initial) and not all(
            v is not None and str(v).strip() for v in initial):
        raise ApiError(
            422, "VALIDATION_ERROR",
            "Initial calibration needs certificate_number, "
            "last_calibration_date and calibration_due_date together",
            {"fields": {"certificate_number": ["incomplete initial calibration"]}})
    gauge = Gauge(
        code=body.code, name=body.name, gauge_type=body.gauge_type,
        serial_number=(body.serial_number or "").strip() or None,
        range_min=body.range_min, range_max=body.range_max,
        range_unit=(body.range_unit or "").strip() or None,
        resolution=body.resolution,
        resolution_unit=(body.resolution_unit or "").strip() or None,
        is_active=body.is_active, notes=body.notes,
        created_by=user.id, updated_by=user.id)
    db.add(gauge)
    db.flush()
    if all(v is not None for v in initial):
        _apply_calibration(
            db, gauge, certificate_number=body.certificate_number,
            calibration_date=body.last_calibration_date,
            due_date=body.calibration_due_date,
            calibrated_by=body.calibrated_by, notes=None, user=user)
    audit(db, user, "GAUGE_CREATED", "gauge", gauge.id,
          after={"code": gauge.code, "gauge_type": gauge.gauge_type,
                 "calibration_status": calibration_status(gauge)})
    db.commit()
    db.refresh(gauge)
    response.headers["Location"] = f"/api/v1/gauges/{gauge.id}"
    return gauge_out(gauge)


@router.get("/gauges/{gauge_id}", response_model=dict)
def get_gauge(gauge_id: uuid.UUID,
              user: models.User = Depends(require_permission("gauges:read")),
              db: Session = Depends(get_db)):
    return gauge_out(_get_gauge(db, gauge_id))


@router.patch("/gauges/{gauge_id}", response_model=dict)
def patch_gauge(gauge_id: uuid.UUID, body: GaugePatch,
                user: models.User = Depends(require_permission("gauges:manage")),
                db: Session = Depends(get_db)):
    gauge = _get_gauge(db, gauge_id)
    if body.expected_version is not None and \
            body.expected_version != gauge.version:
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current": gauge_out(gauge)})
    updates = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    merged = {"range_min": updates.get("range_min", gauge.range_min),
              "range_max": updates.get("range_max", gauge.range_max),
              "resolution": updates.get("resolution", gauge.resolution),
              "serial_number": updates.get("serial_number",
                                           gauge.serial_number)}
    _validate_gauge_fields(db, {**merged,
                                "range_min": float(merged["range_min"])
                                if merged["range_min"] is not None else None,
                                "range_max": float(merged["range_max"])
                                if merged["range_max"] is not None else None},
                           exclude_id=gauge.id)
    for field, value in updates.items():
        if field in ("name", "gauge_type") and not (value or "").strip():
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be empty",
                           {"fields": {field: ["cannot be empty"]}})
        if isinstance(value, str):
            value = value.strip() or None
        setattr(gauge, field, value)
    gauge.version += 1
    gauge.updated_by = user.id
    audit(db, user, "GAUGE_UPDATED", "gauge", gauge.id,
          after={k: str(v) for k, v in updates.items()})
    db.commit()
    db.refresh(gauge)
    return gauge_out(gauge)


@router.delete("/gauges/{gauge_id}", response_model=schemas.MessageOut)
def deactivate_gauge(gauge_id: uuid.UUID,
                     user: models.User = Depends(
                         require_permission("gauges:manage")),
                     db: Session = Depends(get_db)):
    """Soft-deactivate only — gauge + calibration + usage history is
    preserved for traceability; hard delete is never offered."""
    gauge = _get_gauge(db, gauge_id)
    gauge.is_active = False
    gauge.version += 1
    gauge.updated_by = user.id
    audit(db, user, "GAUGE_DEACTIVATED", "gauge", gauge.id,
          after={"code": gauge.code})
    db.commit()
    return {"message": f"Gauge {gauge.code} deactivated"}


# ---------------- Calibration history + certificates ----------------
@router.get("/gauges/{gauge_id}/calibrations", response_model=list[dict])
def list_calibrations(gauge_id: uuid.UUID,
                      user: models.User = Depends(
                          require_permission("gauges:read")),
                      db: Session = Depends(get_db)):
    gauge = _get_gauge(db, gauge_id)
    rows = (db.query(GaugeCalibrationRecord).filter_by(gauge_id=gauge.id)
            .order_by(GaugeCalibrationRecord.calibration_date.desc(),
                      GaugeCalibrationRecord.created_at.desc()).all())
    return [calibration_record_out(r) for r in rows]


@router.post("/gauges/{gauge_id}/calibrations", response_model=dict,
             status_code=201)
def add_calibration(gauge_id: uuid.UUID, body: CalibrationCreate,
                    response: Response,
                    user: models.User = Depends(
                        require_permission("gauges:manage")),
                    db: Session = Depends(get_db)):
    """Record a calibration / renewal. Append-only: previous records and
    historical usage snapshots are preserved exactly as they were."""
    gauge = _get_gauge(db, gauge_id)
    before_status = calibration_status(gauge)
    record = _apply_calibration(
        db, gauge, certificate_number=body.certificate_number,
        calibration_date=body.calibration_date, due_date=body.due_date,
        calibrated_by=body.calibrated_by, notes=body.notes, user=user)
    audit(db, user, "GAUGE_CALIBRATION_RECORDED", "gauge", gauge.id,
          before={"calibration_status": before_status},
          after={"certificate_number": record.certificate_number,
                 "calibration_date": record.calibration_date.isoformat(),
                 "due_date": record.due_date.isoformat(),
                 "calibration_status": calibration_status(gauge)})
    db.commit()
    db.refresh(record)
    response.headers["Location"] = (
        f"/api/v1/gauges/{gauge.id}/calibrations/{record.id}")
    out = calibration_record_out(record)
    out["gauge"] = gauge_out(gauge)
    return out


def _get_record(db: Session, gauge_id: uuid.UUID,
                record_id: uuid.UUID) -> GaugeCalibrationRecord:
    _get_gauge(db, gauge_id)
    record = (db.query(GaugeCalibrationRecord)
              .filter_by(id=record_id, gauge_id=gauge_id).first())
    if not record:
        raise ApiError(404, "NOT_FOUND", "Calibration record not found")
    return record


@router.post("/gauges/{gauge_id}/calibrations/{record_id}/certificate",
             response_model=dict)
def upload_certificate(gauge_id: uuid.UUID, record_id: uuid.UUID,
                       file: UploadFile = File(...),
                       user: models.User = Depends(
                           require_permission("gauges:manage")),
                       db: Session = Depends(get_db)):
    record = _get_record(db, gauge_id, record_id)
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Certificate file too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR", "Certificate file is empty",
                       {"fields": {"file": ["empty"]}})
    if file.content_type not in CERTIFICATE_TYPES:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only PDF/JPEG/PNG certificates allowed",
                       {"fields": {"file": ["invalid content type"]}})
    # Magic-byte check (never trust the declared content type / filename);
    # image certificates additionally decode-verify (FPA-QA-011). PDFs
    # keep the magic check only — no PDF parser is bundled.
    if file.content_type == "application/pdf":
        magic_ok = content[:5] == b"%PDF-"
    else:
        try:
            validate_image_bytes(content, file.content_type)
            magic_ok = True
        except InvalidImageError:
            magic_ok = False
    if not magic_ok:
        raise ApiError(422, "VALIDATION_ERROR",
                       "File content does not match its declared type",
                       {"fields": {"file": ["invalid file content"]}})
    ext = CERTIFICATE_TYPES[file.content_type]
    object_key = f"gauges/{gauge_id}/certificates/{record.id}-{uuid.uuid4()}.{ext}"
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    old_key = record.certificate_object_key
    record.certificate_object_key = object_key
    record.certificate_file_name = re.sub(
        r"[^A-Za-z0-9._-]", "_",
        os.path.basename(file.filename or f"certificate.{ext}"))[:255]
    record.certificate_content_type = file.content_type
    record.certificate_size_bytes = len(content)
    record.certificate_sha256 = hashlib.sha256(content).hexdigest()
    audit(db, user, "GAUGE_CERTIFICATE_UPLOADED", "gauge", gauge_id,
          after={"calibration_record_id": str(record.id),
                 "certificate_number": record.certificate_number,
                 "size_bytes": len(content)})
    db.commit()
    if old_key and old_key != object_key:
        try:
            os.remove(os.path.join(settings.storage_dir, old_key))
        except OSError:
            pass  # orphan cleanup is best-effort; DB is the record
    db.refresh(record)
    return calibration_record_out(record)


@router.get("/gauges/{gauge_id}/calibrations/{record_id}/certificate",
            responses={200: {"description": "Calibration certificate file",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def download_certificate(gauge_id: uuid.UUID, record_id: uuid.UUID,
                         user: models.User = Depends(
                             require_permission("gauges:read")),
                         db: Session = Depends(get_db)):
    record = _get_record(db, gauge_id, record_id)
    if not record.certificate_object_key:
        raise ApiError(404, "NOT_FOUND", "No certificate attached to this record")
    path = os.path.join(settings.storage_dir, record.certificate_object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Certificate file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    return Response(
        content=content, media_type=record.certificate_content_type,
        headers={"Content-Disposition":
                 f'attachment; filename="{record.certificate_file_name}"',
                 "X-Content-Type-Options": "nosniff"})


# ---------------- Usage history ----------------
@router.get("/gauges/{gauge_id}/usage", response_model=schemas.PageOut)
def gauge_usage(gauge_id: uuid.UUID,
                page: int = Query(1, ge=1),
                page_size: int = Query(50, ge=1, le=200),
                user: models.User = Depends(require_permission("gauges:manage")),
                db: Session = Depends(get_db)):
    gauge = _get_gauge(db, gauge_id)
    query = db.query(GaugeUsage).filter_by(gauge_id=gauge.id)
    total = query.count()
    rows = (query.order_by(GaugeUsage.used_at.desc(), GaugeUsage.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    data = []
    for row in rows:
        out = usage_out(row)
        insp = db.query(models.Inspection).filter_by(
            id=row.inspection_id).first()
        cp = db.query(models.Checkpoint).filter_by(id=row.checkpoint_id).first()
        out["inspection_number"] = insp.inspection_number if insp else None
        out["inspection_status"] = insp.status if insp else None
        out["checkpoint_code"] = cp.code if cp else None
        data.append(out)
    return {"data": data, "total": total, "page": page, "page_size": page_size}
