"""Gauge Calibration Tracker routes.

RBAC (backend-enforced; UI hiding is only clarity):
- gauges:read   — list / detail / scan-lookup. Granted to every role
                  so an inspector can select a gauge and see its status
                  operationally (matrix Gauges No = no management page).
- gauges:manage — register / edit / deactivate gauges, calibration
                  renewals + history, certificate upload/download,
                  expiry reminders, expired + upcoming reports, usage
                  history. QE + QM + Administrator (matrix Gauges
                  No/Yes/Yes/Yes); nobody has an expired-gauge bypass.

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
from sqlalchemy import func, or_, update
from sqlalchemy.orm import Session, load_only

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import ApiError, require_permission
from .gauge_models import Gauge, GaugeCalibrationRecord, GaugeUsage
from .gauge_service import (STATUS_EXPIRED, STATUS_VALID,
                            calibration_record_out, calibration_status,
                            gauge_out, today_ist, usage_out)
from .routers_master import storage_path
from .security import escape_like, safe_download_filename
from .serializers import get_setting
from .services import audit, notify
from .upload_validation import (InvalidUploadError, sanitize_image_bytes,
                                validate_pdf_bytes)

router = APIRouter(tags=["gauges"])
settings = get_settings()

CERTIFICATE_TYPES = {"application/pdf": "pdf", "image/jpeg": "jpg",
                     "image/png": "png"}

# Cap on the gauges_flagged list echoed in the reminders response
# (the web caller only reads its length); the true total rides in
# gauges_flagged_count so nothing is silently under-reported.
REMINDERS_FLAGGED_CAP = 200


class GaugeCreate(schemas.RequestModel):
    # String bounds match the DB column widths (gauge_models.py) so
    # overlong values are a 422 here, never a PostgreSQL truncation
    # 500 (SQLite silently stored a 65-char code in String(64)).
    code: str = Field(max_length=64)
    name: str = Field(max_length=255)
    gauge_type: str = Field(max_length=128)
    serial_number: str | None = Field(default=None, max_length=128)
    range_min: float | None = Field(default=None, allow_inf_nan=False)
    range_max: float | None = Field(default=None, allow_inf_nan=False)
    range_unit: str | None = Field(default=None, max_length=32)
    resolution: float | None = Field(default=None, allow_inf_nan=False)
    resolution_unit: str | None = Field(default=None, max_length=32)
    # Optional initial calibration; all three together or none.
    certificate_number: str | None = Field(default=None, max_length=128)
    last_calibration_date: date | None = None
    calibration_due_date: date | None = None
    calibrated_by: str | None = Field(default=None, max_length=255)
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
    name: str | None = Field(default=None, max_length=255)
    gauge_type: str | None = Field(default=None, max_length=128)
    serial_number: str | None = Field(default=None, max_length=128)
    range_min: float | None = Field(default=None, allow_inf_nan=False)
    range_max: float | None = Field(default=None, allow_inf_nan=False)
    range_unit: str | None = Field(default=None, max_length=32)
    resolution: float | None = Field(default=None, allow_inf_nan=False)
    resolution_unit: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None
    notes: str | None = None
    expected_version: int | None = None


class CalibrationCreate(schemas.RequestModel):
    certificate_number: str = Field(max_length=128)
    calibration_date: date
    due_date: date
    calibrated_by: str | None = Field(default=None, max_length=255)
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
    code_value = (values.get("code") or "").strip() \
        if values.get("code") else None
    serial_value = (values.get("serial_number") or "").strip() \
        if values.get("serial_number") else None
    if code_value and serial_value \
            and code_value.lower() == serial_value.lower():
        raise ApiError(422, "VALIDATION_ERROR",
                       "Gauge code and serial_number must differ",
                       {"fields": {"serial_number": [
                           "same as code"]}})
    for field in ("code", "serial_number"):
        value = (values.get(field) or "").strip() if values.get(field) else None
        if not value:
            continue
        # Union uniqueness, case-insensitive: scan lookup matches
        # code OR serial, so a code equal to another gauge's serial
        # (or vice versa) would make lookup ambiguous.
        query = db.query(Gauge).filter(or_(
            func.lower(Gauge.code) == value.lower(),
            func.lower(Gauge.serial_number) == value.lower()))
        if exclude_id:
            query = query.filter(Gauge.id != exclude_id)
        if query.first():
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Gauge {field} already exists as a "
                           "code or serial_number",
                           {"fields": {field: ["duplicate"]}})


def _apply_calibration(db: Session, gauge: Gauge, *, certificate_number: str,
                       calibration_date: date, due_date: date,
                       calibrated_by: str | None, notes: str | None,
                       user: models.User) -> GaugeCalibrationRecord:
    if calibration_date > today_ist():
        # A calibration not yet performed cannot make the gauge VALID
        # today (future-dated certificate = usable expired gauge).
        raise ApiError(422, "VALIDATION_ERROR",
                       "Calibration date cannot be in the future",
                       {"fields": {"calibration_date": ["in the future"]}})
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
def expired_gauges(page: int = Query(1, ge=1, le=100000),
                   page_size: int = Query(50, ge=1, le=200),
                   include_inactive: bool = False,
                   user: models.User = Depends(require_permission("gauges:manage")),
                   db: Session = Depends(get_db)):
    """Expired-gauge report (QM/Admin): calibration due date has passed."""
    query = db.query(Gauge).filter(
        Gauge.calibration_due_date.is_not(None),
        Gauge.calibration_due_date < today_ist())
    if not include_inactive:
        query = query.filter(Gauge.is_active.is_(True))
    total = query.count()
    rows = (query.order_by(Gauge.calibration_due_date, Gauge.code)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [gauge_out(g) for g in rows], "total": total,
            "page": page, "page_size": page_size}


@router.get("/gauges/upcoming", response_model=schemas.PageOut)
def upcoming_gauges(within_days: int = Query(..., ge=0, le=3650),
                    page: int = Query(1, ge=1, le=100000),
                    page_size: int = Query(50, ge=1, le=200),
                    user: models.User = Depends(require_permission("gauges:manage")),
                    db: Session = Depends(get_db)):
    """Upcoming-calibration report (QM/Admin): active gauges due within
    the caller-supplied window (inclusive), soonest first. The window is
    a report parameter, not an assumed calibration interval."""
    horizon = today_ist() + timedelta(days=within_days)
    query = db.query(Gauge).filter(
        Gauge.is_active.is_(True),
        Gauge.calibration_due_date.is_not(None),
        Gauge.calibration_due_date >= today_ist(),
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
        try:
            if isinstance(configured, bool):
                raise ValueError("bool is not a day count")
            within = int(configured)
            if within < 0:
                raise ValueError("negative day count")
        except (TypeError, ValueError):
            # Unset (null) or a corrupt/legacy value: treat as
            # unconfigured with the actionable 422, never a 500.
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Reminder window not configured: pass within_days or set "
                "the gauges.reminder_window_days setting",
                {"fields": {"within_days": ["required"]}})
    today = today_ist()
    horizon = today + timedelta(days=within)
    # Column-only load: the reminder loop reads six fields, not the
    # whole gauge row (notes/range/... for thousands of gauges).
    gauges = (db.query(Gauge)
              .options(load_only(Gauge.id, Gauge.code, Gauge.name,
                                 Gauge.is_active,
                                 Gauge.calibration_due_date,
                                 Gauge.certificate_number))
              .filter(Gauge.is_active.is_(True),
                      Gauge.calibration_due_date.is_not(None),
                      Gauge.calibration_due_date <= horizon)
              .order_by(Gauge.calibration_due_date, Gauge.code).all())
    recipients = (db.query(models.User)
                  .options(load_only(models.User.id))
                  .join(models.UserRole, models.UserRole.user_id == models.User.id)
                  .join(models.Role, models.Role.id == models.UserRole.role_id)
                  .filter(models.Role.code.in_(
                      ("QUALITY_MANAGER", "ADMINISTRATOR")),
                      models.User.is_active.is_(True))
                  .distinct().all())

    def dedupe_key(gauge, kind, recipient_id):
        return (f"gauge-expiry:{gauge.id}:"
                f"{gauge.calibration_due_date.isoformat()}:"
                f"{kind}:{recipient_id}")

    # Prefetch already-notified dedupe keys in chunked IN queries
    # (one per 500 gauges) and skip notify() entirely for them:
    # a dedupe rerun previously paid a SELECT per gauge x recipient
    # inside notify (4007 queries @2000 gauges). New notifications
    # still go through notify() (its own dedupe SELECT + INSERT +
    # dispatch device SELECT/UPDATE per recipient remain — that is
    # services.notify internals, outside this router).
    existing_keys = set()
    gauge_ids = [g.id for g in gauges]
    for i in range(0, len(gauge_ids), 500):
        existing_keys.update(
            key for (key,) in db.query(models.Notification.dedupe_key)
            .filter(models.Notification.entity_type == "gauge",
                    models.Notification.entity_id.in_(
                        gauge_ids[i:i + 500]),
                    models.Notification.dedupe_key.isnot(None)).all())
    created = 0
    flagged = []
    for gauge in gauges:
        expired = gauge.calibration_due_date < today
        kind = "GAUGE_CALIBRATION_EXPIRED" if expired else "GAUGE_CALIBRATION_DUE"
        if len(flagged) < REMINDERS_FLAGGED_CAP:
            flagged.append({"gauge_id": str(gauge.id), "code": gauge.code,
                            "calibration_status": calibration_status(gauge),
                            "calibration_due_date":
                                gauge.calibration_due_date.isoformat()})
        pending = [r for r in recipients
                   if dedupe_key(gauge, kind, r.id) not in existing_keys]
        if not pending:
            continue
        title = (f"Gauge {gauge.code} calibration expired" if expired
                 else f"Gauge {gauge.code} calibration due soon")
        body_text = (f"Gauge {gauge.code} ({gauge.name}) calibration "
                     f"{'expired on' if expired else 'is due on'} "
                     f"{gauge.calibration_due_date.isoformat()} "
                     f"(certificate {gauge.certificate_number or '—'}). "
                     + ("It cannot be used for inspections until renewed."
                        if expired else "Plan recalibration."))
        for recipient in pending:
            dedupe = dedupe_key(gauge, kind, recipient.id)
            if notify(db, recipient.id, kind, title, body_text,
                      entity_type="gauge", entity_id=gauge.id,
                      dedupe_key=dedupe) is None:
                continue  # dedupe: already notified for this event
            existing_keys.add(dedupe)
            created += 1
    audit(db, user, "GAUGE_REMINDERS_RUN", "gauge", None,
          after={"within_days": within, "gauges_flagged": len(gauges),
                 "notifications_created": created})
    db.commit()
    return {"within_days": within, "gauges_flagged": flagged,
            "gauges_flagged_count": len(gauges),
            "gauges_flagged_truncated": len(gauges) > len(flagged),
            "notifications_created": created,
            "recipients": len(recipients)}


# ---------------- Master data CRUD ----------------
@router.get("/gauges", response_model=schemas.PageOut)
def list_gauges(page: int = Query(1, ge=1, le=100000),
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
        # SEC-FPA-033: escape LIKE wildcards so %/_ in search text
        # match literally instead of broadening the result set.
        like = f"%{escape_like(q.strip())}%"
        query = query.filter(or_(
            Gauge.code.ilike(like, escape="\\"),
            Gauge.name.ilike(like, escape="\\"),
            Gauge.serial_number.ilike(like, escape="\\"),
            Gauge.gauge_type.ilike(like, escape="\\")))
    if status:
        # SEC-FPA-033: status is pushed into SQL (mirroring
        # gauge_service.calibration_status exactly, plant-local date)
        # so pagination happens in the DB, not by loading every gauge
        # into memory and slicing in Python.
        wanted = status.strip().upper()
        if wanted not in (STATUS_VALID, STATUS_EXPIRED, "INACTIVE",
                          "NO_CALIBRATION"):
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown status: {status}",
                           {"fields": {"status": ["unknown value"]}})
        today = today_ist()
        if wanted == "INACTIVE":
            query = query.filter(Gauge.is_active.is_(False))
        elif wanted == "NO_CALIBRATION":
            query = query.filter(Gauge.is_active.is_(True),
                                 Gauge.calibration_due_date.is_(None))
        elif wanted == STATUS_EXPIRED:
            query = query.filter(Gauge.is_active.is_(True),
                                 Gauge.calibration_due_date.is_not(None),
                                 Gauge.calibration_due_date < today)
        else:  # VALID
            query = query.filter(Gauge.is_active.is_(True),
                                 Gauge.calibration_due_date.is_not(None),
                                 Gauge.calibration_due_date >= today)
    total = query.count()
    page_rows = (query.order_by(Gauge.code)
                 .offset((page - 1) * page_size).limit(page_size).all())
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
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GAUGE_UPSERT", "gauge", gauge.id)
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
    merged = {"code": gauge.code,
              "range_min": updates.get("range_min", gauge.range_min),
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
    if "is_active" in updates and updates["is_active"] is None:
        # Explicit null hit the NOT NULL column as a 500; clearing
        # active state is meaningless (use DELETE to deactivate).
        raise ApiError(422, "VALIDATION_ERROR", "is_active cannot be null",
                       {"fields": {"is_active": ["cannot be null"]}})
    for field, value in updates.items():
        if field in ("name", "gauge_type") and not (value or "").strip():
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be empty",
                           {"fields": {field: ["cannot be empty"]}})
    # SEC-FPA-016: atomic claim on the loaded version — the
    # expected_version comparison above is check-then-act, so two
    # concurrent patches both passed it and the later commit silently
    # overwrote the earlier. Exactly one conditional UPDATE wins.
    loaded_version = gauge.version
    claimed = db.execute(
        update(Gauge)
        .where(Gauge.id == gauge.id, Gauge.version == loaded_version)
        .values(version=loaded_version + 1))
    if claimed.rowcount != 1:
        db.rollback()
        fresh = _get_gauge(db, gauge_id)
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current": gauge_out(fresh)})
    gauge.version = loaded_version + 1
    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip() or None
        setattr(gauge, field, value)
    gauge.updated_by = user.id
    audit(db, user, "GAUGE_UPDATED", "gauge", gauge.id,
          after={k: str(v) for k, v in updates.items()})
    # AI index hook: PATCH can change name/notes/range/is_active —
    # without this the indexed gauge doc stayed stale until reindex.
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GAUGE_UPSERT", "gauge", gauge.id)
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
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GAUGE_DEACTIVATED", "gauge", gauge.id)
    db.commit()
    return {"message": f"Gauge {gauge.code} deactivated"}


# ---------------- Calibration history + certificates ----------------
@router.get("/gauges/{gauge_id}/calibrations", response_model=list[dict])
def list_calibrations(gauge_id: uuid.UUID,
                      user: models.User = Depends(
                          require_permission("gauges:manage")),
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
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GAUGE_CALIBRATION", "gauge", gauge.id)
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
    # SEC-FPA-029: never trust the declared type/filename. PDFs get
    # structural validation (trailer/xref/catalog, no active content,
    # no encryption) instead of the old magic-only check; image
    # certificates decode-verify and are EXIF/GPS-stripped
    # (SEC-FPA-014) before storage.
    try:
        if file.content_type == "application/pdf":
            validate_pdf_bytes(content)
        else:
            content = sanitize_image_bytes(content, file.content_type)
    except InvalidUploadError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc),
                       {"fields": {"file": ["invalid file content"]}})
    digest = hashlib.sha256(content).hexdigest()
    if record.certificate_object_key and \
            record.certificate_sha256 == digest and \
            record.certificate_content_type == file.content_type:
        # Identical re-upload: idempotent, no version bump, no audit
        # noise — the attached certificate already is these bytes.
        return calibration_record_out(record)
    before = {"version": record.certificate_version or 0,
              "sha256": record.certificate_sha256,
              "object_key": record.certificate_object_key,
              "content_type": record.certificate_content_type,
              "size_bytes": record.certificate_size_bytes}
    version = before["version"] + 1
    ext = CERTIFICATE_TYPES[file.content_type]
    object_key = (f"gauges/{gauge_id}/certificates/"
                  f"{record.id}-v{version}-{uuid.uuid4()}.{ext}")
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    record.certificate_object_key = object_key
    record.certificate_file_name = re.sub(
        r"[^A-Za-z0-9._-]", "_",
        os.path.basename(file.filename or f"certificate.{ext}"))[:255]
    record.certificate_content_type = file.content_type
    record.certificate_size_bytes = len(content)
    record.certificate_sha256 = digest
    record.certificate_version = version
    audit(db, user,
          "GAUGE_CERTIFICATE_REPLACED" if before["object_key"]
          else "GAUGE_CERTIFICATE_UPLOADED",
          "gauge", gauge_id, before=before,
          after={"calibration_record_id": str(record.id),
                 "certificate_number": record.certificate_number,
                 "version": version, "sha256": digest,
                 "object_key": object_key,
                 "content_type": file.content_type,
                 "size_bytes": len(content)})
    db.commit()
    # SEC-FPA-029: the previous version's file is RETAINED (its key +
    # sha256 are in the audit entry above) — replacement is versioned
    # and traceable, never a silent swap-and-delete.
    db.refresh(record)
    return calibration_record_out(record)


@router.get("/gauges/{gauge_id}/calibrations/{record_id}/certificate",
            responses={200: {"description": "Calibration certificate file",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def download_certificate(gauge_id: uuid.UUID, record_id: uuid.UUID,
                         user: models.User = Depends(
                             require_permission("gauges:manage")),
                         db: Session = Depends(get_db)):
    record = _get_record(db, gauge_id, record_id)
    if not record.certificate_object_key:
        raise ApiError(404, "NOT_FOUND", "No certificate attached to this record")
    try:
        path = storage_path(record.certificate_object_key)
    except ValueError:
        raise ApiError(404, "NOT_FOUND", "Certificate file missing")
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Certificate file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    # SEC-FPA-029: serve only bytes that still match the recorded
    # sha256; a tampered/corrupted storage file fails closed.
    if record.certificate_sha256 and hashlib.sha256(
            content).hexdigest() != record.certificate_sha256:
        raise ApiError(500, "CERTIFICATE_INTEGRITY_ERROR",
                       "Certificate file does not match its recorded "
                       "sha256; contact Quality")
    return Response(
        content=content, media_type=record.certificate_content_type,
        headers={"Content-Disposition":
                 f'attachment; filename="'
                 f'{safe_download_filename(record.certificate_file_name, "certificate")}"',
                 "X-Content-Type-Options": "nosniff"})


# ---------------- Usage history ----------------
@router.get("/gauges/{gauge_id}/usage", response_model=schemas.PageOut)
def gauge_usage(gauge_id: uuid.UUID,
                page: int = Query(1, ge=1, le=100000),
                page_size: int = Query(50, ge=1, le=200),
                user: models.User = Depends(require_permission("gauges:manage")),
                db: Session = Depends(get_db)):
    gauge = _get_gauge(db, gauge_id)
    query = db.query(GaugeUsage).filter_by(gauge_id=gauge.id)
    total = query.count()
    rows = (query.order_by(GaugeUsage.used_at.desc(), GaugeUsage.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    # Batched column-only lookups (was 2 full-row queries per usage
    # row, up to 400 at page_size=200).
    inspections = {}
    checkpoints = {}
    if rows:
        inspections = {i.id: i for i in db.query(
            models.Inspection.id, models.Inspection.inspection_number,
            models.Inspection.status).filter(
                models.Inspection.id.in_(
                    {r.inspection_id for r in rows})).all()}
        checkpoints = dict(db.query(
            models.Checkpoint.id, models.Checkpoint.code).filter(
                models.Checkpoint.id.in_(
                    {r.checkpoint_id for r in rows})).all())
    data = []
    for row in rows:
        out = usage_out(row)
        insp = inspections.get(row.inspection_id)
        out["inspection_number"] = insp.inspection_number if insp else None
        out["inspection_status"] = insp.status if insp else None
        out["checkpoint_code"] = checkpoints.get(row.checkpoint_id)
        data.append(out)
    return {"data": data, "total": total, "page": page, "page_size": page_size}
